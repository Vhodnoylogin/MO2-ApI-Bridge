"""Physical MO2 layer projections. Only explicit evidence requests read file contents."""
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
from heapq import merge
from hashlib import sha256
from itertools import combinations, groupby, islice
from operator import itemgetter
import os
from pathlib import Path
import stat
from zlib import crc32

from mo2_readers.bridge_vfs import _data_path, _part
from mo2_readers.mo2_profile import _installed_mod_dirs

from . import saved_profiles


PLUGINS = ('.esm', '.esl', '.esp')


def is_plugin(identity):
    namespace, key = identity
    return namespace == 'Data' and '/' not in key and key.endswith(PLUGINS)


def _extended(path):
    # scandir appends a wildcard, so a directory can fail before reaching MAX_PATH.
    if os.name == 'nt' and len(path) >= 124 and (len(path) >= 248 or len(path.encode('utf-16-le')) >= 496):
        return '\\\\?\\' + path
    return path


def _redirected(entry):
    return stat.S_ISLNK(entry.st_mode) or getattr(entry, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _capture(path, limit, keep):
    """Pin local input bytes, including optional files outside the layer scan."""
    path = Path(path)
    if not path.is_absolute() or path.drive.startswith('\\\\') and not (
            path.drive.startswith('\\\\?\\') and len(path.drive) == 6 and path.drive.endswith(':')):
        raise ValueError('Expected a local file')
    for parent in reversed(path.parents):
        if _redirected(parent.lstat()):
            raise ValueError('Redirected input: ' + str(parent))
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return None, None, None
    if not stat.S_ISREG(entry.st_mode) or _redirected(entry) or entry.st_size > limit:
        raise ValueError('Unsafe or oversized input: ' + str(path))
    digest, checksum, size = sha256(), 0, 0
    chunks = []
    with path.open('rb') as stream:
        if not os.path.samestat(entry, os.fstat(stream.fileno())):
            raise ValueError('Input replaced: ' + str(path))
        while part := stream.read(256 * 1024):
            size += len(part)
            if size > limit:
                raise ValueError('Input grew: ' + str(path))
            digest.update(part)
            checksum = crc32(part, checksum)
            if keep:
                chunks.append(part)
    if size != entry.st_size:
        raise ValueError('Input changed: ' + str(path))
    return digest.hexdigest(), checksum, b''.join(chunks) if keep else None


def _fingerprint(job):
    path, limit = job
    try:
        digest, crc, _ = _capture(path, limit, False)
        return path, digest, crc, None
    except (ValueError, OSError) as exc:
        return path, None, None, str(exc)


def _fingerprints(limits):
    """Bound in-flight IO. Only the caller commits results, in deterministic input order."""
    jobs = iter(limits.items())
    if len(limits) < 64:
        yield from map(_fingerprint, jobs)
        return
    with ThreadPoolExecutor(max_workers=4) as pool:
        while batch := list(islice(jobs, 128)):
            yield from pool.map(_fingerprint, batch)


def _installed(root, issues):
    installed = _installed_mod_dirs(root)
    # Remember redirected mod roots excluded from the physical inventory.
    with os.scandir(root) as items:
        for item in items:
            if (item.name not in installed['directories']
                    and not item.name.casefold().endswith(('_separator', '.mohidden'))
                    and _redirected(item.stat(follow_symlinks=False))):
                issues.append(dict(path=item.path, reason='redirected', mod=item.name))
    return installed


def _scan(kind, root, issues, view):
    """Return sorted (identity, physical relative path, size, mtime) tuples."""
    files, pending = [], [('', root)]
    while pending:
        prefix, folder = pending.pop()
        try:
            folder = _extended(folder)
            if _redirected(os.lstat(folder)):
                raise ValueError('Redirected directory: ' + folder)
            with os.scandir(folder) as items:
                for item in items:
                    name = item.name.casefold()
                    # The native tree exposes the renamed .mohidden entries,
                    # even though they cannot supply the original game names.
                    if view == 'physical' and (name.endswith('.mohidden')
                                               or (not prefix and kind == 'mod' and name == 'meta.ini')):
                        continue
                    relative = prefix + item.name
                    try:
                        entry = item.stat(follow_symlinks=False)
                    except OSError as exc:
                        issues.append(dict(path=item.path, reason=str(exc)))
                        continue
                    if _redirected(entry):
                        issue = dict(path=item.path, reason='redirected')
                        if kind == 'mod':
                            issue['mod'] = Path(root).name
                        issues.append(issue)
                    elif stat.S_ISDIR(entry.st_mode):
                        if view == 'vfs' and not prefix and name == 'fomod':
                            continue
                        pending.append((relative + '/', root + os.sep + relative.replace('/', os.sep)))
                    elif stat.S_ISREG(entry.st_mode):
                        if view == 'vfs' and not prefix and name in ('readme.txt', 'meta.ini'):
                            continue
                        key = relative.casefold()
                        to_root = view == 'physical' and kind != 'data' and key.startswith('root/')
                        identity = ('Root', key[5:]) if to_root else ('Data', key)
                        files.append((identity, relative, entry.st_size, entry.st_mtime_ns))
                    else:
                        issues.append(dict(path=item.path, reason='not-regular'))
        except OSError as exc:
            issues.append(dict(path=folder, reason=str(exc)))
    files.sort()
    for i in range(1, len(files)):
        if files[i][0] == files[i - 1][0]:
            raise ValueError('Ambiguous path within one layer: ' + root + '/' + files[i][1])
    return files


def _provider(layer, entry):
    _, relative, size, modified = entry
    path = _extended(layer['path'] + os.sep + relative.replace('/', os.sep))
    return dict(layer, path=path, size=size, modifiedNs=modified)


def _ordered(layer, files):
    for entry in files:
        yield entry[0], layer, entry


def _matching(files, selected):
    """Use the existing sorted identities for sparse queries, scan once for large batches."""
    if len(selected) * len(files).bit_length() < len(files):
        for key in selected:
            identity = ('Data', key)
            pos = bisect_left(files, (identity,))
            if pos < len(files) and files[pos][0] == identity:
                yield key, files[pos]
    else:
        for entry in files:
            namespace, key = entry[0]
            if namespace == 'Data' and key in selected:
                yield key, entry


def _native_origins(providers, registered):
    """Predict MO2 2.5.2 getFileOrigins for a freshly sorted loose-file tree."""
    # DLC and Creation Club have logical names even when their files live in Data.
    names = [registered if p['kind'] == 'data' else p['name'] for p in providers]
    # FileEntry::sortOrigins removes the winner from the end of the sorted
    # alternatives. OrganizerCore::getFileOrigins places it at the front.
    return names[:1] + names[:0:-1]


class PinnedInputs:
    """Capture and recheck selected local evidence independently of a full Data scan."""
    def __init__(self):
        self._pins = {}

    def _pin(self, path, digest, limit):
        if self._pins.setdefault(path, (digest, limit))[0] != digest:
            raise ValueError('Input changed between profiles: ' + str(path))

    def read_input(self, path, *, limit=16 * 1024**2, crc_only=False):
        """Pin a single input. The streaming form omits only the returned byte buffer."""
        digest, checksum, raw = _capture(path, limit, not crc_only)
        self._pin(path, digest, limit)
        return digest, checksum, raw

    def checksums(self, paths, *, limit):
        """Stream SHA-256 and CRC32 for known physical files, without retaining their bytes."""
        for path, digest, crc, error in _fingerprints(dict.fromkeys(paths, limit)):
            if error is None:
                self._pin(path, digest, limit)
            yield path, digest, crc, error

    def recheck(self):
        limits = {path: pin[1] for path, pin in self._pins.items()}
        for path, digest, _, error in _fingerprints(limits):
            if error is not None or digest != self._pins[path][0]:
                raise ValueError('Evidence changed: ' + str(path))


class Index(PinnedInputs):
    """One physical inventory shared by every selected profile."""
    def __init__(self, saved, *, view='physical'):
        if saved.get('schema') != saved_profiles.SCHEMA or saved.get('source') != 'saved':
            raise ValueError('Expected a Bridge saved export')
        if view not in ('physical', 'vfs'):
            raise ValueError('Expected physical or vfs view')
        self.view = view
        self.saved = saved
        super().__init__()
        paths = saved['paths']
        if 'game' not in paths:
            raise ValueError('A physical gamePath is required for projection')
        roots = [Path(paths['mods']), Path(paths['overwrite']), Path(paths['game']) / 'Data']
        for first, second in combinations(roots, 2):
            if first.is_relative_to(second) or second.is_relative_to(first):
                raise ValueError('Overlapping physical layers: ' + str(first) + ' and ' + str(second))
        self._scan_issues = []
        self._installed = _installed(paths['mods'], self._scan_issues)
        redirected_roots = {issue['mod'].casefold() for issue in self._scan_issues}
        mods = sorted(self._installed['directories'], key=str.casefold)
        self._mods = {name.casefold(): name for name in mods
                      if not name.casefold().endswith(('_separator', '.mohidden'))}
        self._sources = [('overwrite', 'Overwrite', paths['overwrite'])]
        self._sources.extend(('mod', name, os.path.join(paths['mods'], name)) for name in self._mods.values())
        self._sources.append(('data', 'Data', os.path.join(paths['game'], 'Data')))
        self._files = {root: _scan(kind, root, self._scan_issues, view) for kind, _, root in self._sources}
        self._plugins = {root: [entry for entry in files if is_plugin(entry[0])]
                         for root, files in self._files.items()}
        self._layers, self._states, self._registered = {}, {}, {}
        self._inputs = {}
        for record in saved['profiles']:
            profile = record['profile']
            issues, alternatives = [], []
            for name, doc in record['documents'].items():
                if doc['status'] != 'present':
                    issues.append(dict(profile=profile, document=name, reason=doc['status']))
            states = self._states[profile] = {}
            registered = self._registered[profile] = {}
            active = [self._sources[0]]
            for row in record['documents']['modlist.txt']['rows']:
                if (view == 'vfs' and row.get('marker') == '*' and
                        row['name'].startswith(('DLC: ', 'Creation Club: '))):
                    stem = row['name'].split(': ', 1)[1].casefold()
                    for extension in ('.esm', '.esl', '.esp', '.bsa'):
                        registered[stem + extension] = row['name']
                if row.get('marker') not in ('+', '-') or row['name'].casefold().endswith('_separator'):
                    continue
                key = row['name'].casefold()
                states[key] = row['marker'] == '+'
                if key not in self._mods:
                    if key not in redirected_roots:
                        target = issues if states[key] else alternatives
                        target.append(dict(profile=profile, mod=row['name'], reason='missing-mod'))
                elif states[key]:
                    name = self._mods[key]
                    active.append(('mod', name, os.path.join(paths['mods'], name)))
            active.append(self._sources[-1])
            self._layers[profile] = tuple(dict(kind=k, name=n, path=p, priority=i)
                                          for i, (k, n, p) in enumerate(active))
            self._inputs[profile] = dict(complete=record['complete'], issues=issues,
                                         alternativeIssues=alternatives)
        overall = self.coverage()
        self.complete, self.issues = overall['complete'], overall['issues']
        self.source_count = len(self._sources)
        self.physical_files = sum(map(len, self._files.values()))

    def coverage(self, profile=None):
        """Scope the single physical scan to one profile or the entire selection."""
        profiles = self._states if profile is None else (profile,)
        complete = self.saved['complete'] if profile is None else self._inputs[profile]['complete']
        issues = [i.copy() for p in profiles for i in self._inputs[p]['issues']]
        alternatives = [i.copy() for p in profiles for i in self._inputs[p]['alternativeIssues']]
        for issue in self._scan_issues:
            # Only a '-' proves a skipped link belongs to an inactive mod.
            # A mixed selection can have the same path in both lists.
            disabled = 0
            if issue['reason'] == 'redirected' and 'mod' in issue:
                key = issue['mod'].casefold()
                disabled = sum(self._states[p].get(key) is False for p in profiles)
            if disabled:
                alternatives.append(issue.copy())
            if disabled < len(profiles):
                issues.append(issue.copy())
        return dict(complete=complete and not issues, issues=issues,
                    alternativesComplete=not alternatives, alternativeIssues=alternatives)

    def layers(self, profile):
        """Return immutable ordering, with priority 0 first."""
        return tuple(layer.copy() for layer in self._layers[profile])

    def _active_files(self, profile):
        for layer in self._layers[profile]:
            yield layer, self._files[layer['path']]

    def _file(self, profile, identity, items):
        namespace, key = identity
        providers = []
        for _, layer, entry in items:
            if not providers:
                path = entry[1][5:] if namespace == 'Root' else entry[1]
            providers.append(_provider(layer, entry))
        row = dict(namespace=namespace, path=path, providers=providers)
        if self.view == 'vfs':
            row['expectedOrigins'] = _native_origins(providers, self._registered[profile].get(key, 'data'))
        return row

    def project(self, profile):
        """Merge sorted layers in priority order, retaining every physical provider."""
        streams = [_ordered(layer, files) for layer, files in self._active_files(profile)]
        key = itemgetter(0)
        for identity, items in groupby(merge(*streams, key=key), key=key):
            yield self._file(profile, identity, items)

    def data_files(self, profile, extensions):
        """Materialize only the requested Data formats, keeping deterministic provider order."""
        files, roots = {}, set()
        for layer, entries in self._active_files(profile):
            for entry in entries:
                namespace, key = entry[0]
                if namespace == 'Root':
                    roots.add(key)
                elif key.endswith(extensions):
                    files.setdefault(key, []).append(_provider(layer, entry))
        return {k: files[k] for k in sorted(files)}, len(roots)

    def summary(self, profile, paths, wanted):
        """Count in priority order. Only requested paths need a chain of providers."""
        row = dict(profile=profile, layers=len(self._layers[profile]), data=0, modRoot=0,
                   overwriteRoot=0, contested=0, selected=dict.fromkeys(paths), **self.coverage(profile))
        seen, matches = {}, {}
        for layer, entries in self._active_files(profile):
            for entry in entries:
                identity = entry[0]
                if identity in wanted:
                    matches.setdefault(identity, []).append((identity, layer, entry))
                if identity not in seen:
                    seen[identity] = False
                    if identity[0] == 'Data':
                        row['data'] += 1
                    elif layer['kind'] == 'overwrite':
                        row['overwriteRoot'] += 1
                    else:
                        row['modRoot'] += 1
                elif not seen[identity]:
                    seen[identity] = True
                    row['contested'] += 1
        for identity, items in matches.items():
            detail = self._file(profile, identity, items)
            for alias in wanted[identity]:
                row['selected'][alias] = detail
        row['paths'] = len(seen)
        if self.view == 'vfs':
            del row['modRoot'], row['overwriteRoot']
        return row

    def sources(self, profile):
        """All installed layers. A disabled or unlisted mod has no priority."""
        active = {layer['path']: layer for layer in self._layers[profile]}
        for kind, name, root in self._sources:
            layer = active.get(root) or dict(kind=kind, name=name, path=root, priority=None)
            enabled = self._states[profile].get(name.casefold()) if kind == 'mod' else True
            yield dict(layer, enabled=enabled)

    def plugin_sources(self, profile):
        """Physical plugin candidates, including disabled and unlisted mod directories."""
        for layer in self.sources(profile):
            for entry in self._plugins[layer['path']]:
                yield dict(_provider(layer, entry), plugin=entry[1])

    def file_sources(self, profile, paths):
        """Resolve a batch of Data paths across active, disabled and unlisted sources."""
        if isinstance(paths, (str, bytes)):
            raise ValueError('Expected a collection of Data-relative paths')
        selected = {_data_path(path).casefold(): [] for path in paths}
        if selected:
            for layer in self.ordered_sources(profile):
                for key, entry in _matching(self._files[layer['path']], selected):
                    selected[key].append(_provider(layer, entry))
        return selected

    def ordered_sources(self, profile):
        return sorted(self.sources(profile), key=lambda p: (
            p['priority'] is None, p['priority'] or 0, p['name'].casefold()))

    def file_counts(self, layer):
        root = layer['path']
        return len(self._files[root]), len(self._plugins[root])

    def entries(self, layer):
        """Stream physical keys for one source without resolving order a second time."""
        for entry in self._files[layer['path']]:
            yield entry[0], entry[1]

    def recheck(self):
        """Reject a changed projection. Matching metadata does not prove byte equality."""
        issues = []
        if self._installed != _installed(self.saved['paths']['mods'], issues):
            raise ValueError('Installed directories changed')
        for kind, _, root in self._sources:
            if self._files[root] != _scan(kind, root, issues, self.view):
                raise ValueError('Physical layer changed: ' + root)
        if issues != self._scan_issues:
            raise ValueError('Physical scan errors changed')
        super().recheck()
        saved_profiles.recheck(self.saved)


def build(saved, *, view='physical'):
    return Index(saved, view=view)


def summary(saved, paths, *, view='physical'):
    """Count projected paths and return only the explicitly requested provider chains."""
    wanted = {}
    for path in paths:
        parts = path.replace('\\', '/').split('/')
        if len(parts) < 2 or parts[0] not in ('Data', 'Root') or not all(map(_part, parts)):
            raise ValueError('Use Data/<relative path> or Root/<relative path>')
        if view == 'vfs' and parts[0] != 'Data':
            raise ValueError('The VFS is relative to Data. Use Data/Root/... for the Root directory')
        identity = (parts[0], '/'.join(parts[1:]).casefold())
        wanted.setdefault(identity, []).append(path)
    index = build(saved, view=view)
    profiles = [index.summary(record['profile'], paths, wanted) for record in saved['profiles']]
    index.recheck()
    return dict(schema='mo2-bridge/project/1', source='inferred', view=view, atomic=False,
                archiveMembers='not-inspected', **index.coverage(),
                sources=index.source_count, physicalFiles=index.physical_files, profiles=profiles)
