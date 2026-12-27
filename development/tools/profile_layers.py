"""In-memory projections of physical MO2 layers. No VFS, deployment or payload reads."""
from heapq import merge
from itertools import combinations, groupby
from operator import itemgetter
import os
from pathlib import Path
import stat

from skyrim_autotest.bridge_vfs import _part
from skyrim_autotest.root_builder import _installed_mod_dirs

import saved_profiles


def _extended(path):
    # scandir appends a wildcard, so a directory can fail before reaching MAX_PATH.
    if os.name == 'nt' and len(path) >= 124 and (len(path) >= 248 or len(path.encode('utf-16-le')) >= 496):
        return '\\\\?\\' + path
    return path


def _redirected(entry):
    return stat.S_ISLNK(entry.st_mode) or getattr(entry, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _installed(root, issues):
    installed = _installed_mod_dirs(root)
    # Autotest only returns ordinary directories. Flag skipped links even when no
    # selected profile mentions them, as plugin_sources covers unlisted mods too.
    with os.scandir(root) as items:
        for item in items:
            if (item.name not in installed['directories']
                    and not item.name.casefold().endswith(('_separator', '.mohidden'))
                    and _redirected(item.stat(follow_symlinks=False))):
                issues.append(dict(path=item.path, reason='redirected'))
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
                        issues.append(dict(path=item.path, reason='redirected'))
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


def _native_origins(providers, registered):
    """Predict MO2 2.5.2 getFileOrigins for a freshly sorted loose-file tree."""
    # DLC and Creation Club have logical names even when their files live in Data.
    names = [registered if p['kind'] == 'data' else p['name'] for p in providers]
    # FileEntry::sortOrigins removes the winner from the end of the sorted
    # alternatives. OrganizerCore::getFileOrigins places it at the front.
    return names[:1] + names[:0:-1]


class Index:
    """One physical inventory shared by every selected profile."""
    def __init__(self, saved, *, view='physical'):
        if saved.get('schema') != saved_profiles.SCHEMA or saved.get('source') != 'saved':
            raise ValueError('Expected a Bridge saved export')
        if view not in ('physical', 'vfs'):
            raise ValueError('Expected physical or vfs view')
        self.view = view
        self.saved = saved
        paths = saved['paths']
        if 'game' not in paths:
            raise ValueError('A physical gamePath is required for projection')
        roots = [Path(paths['mods']), Path(paths['overwrite']), Path(paths['game']) / 'Data']
        for first, second in combinations(roots, 2):
            if first.is_relative_to(second) or second.is_relative_to(first):
                raise ValueError('Overlapping physical layers: ' + str(first) + ' and ' + str(second))
        self.issues = []
        self._installed = _installed(paths['mods'], self.issues)
        mods = sorted(self._installed['directories'], key=str.casefold)
        self._mods = {name.casefold(): name for name in mods
                      if not name.casefold().endswith(('_separator', '.mohidden'))}
        self._sources = [('overwrite', 'Overwrite', paths['overwrite'])]
        self._sources.extend(('mod', name, os.path.join(paths['mods'], name)) for name in self._mods.values())
        self._sources.append(('data', 'Data', os.path.join(paths['game'], 'Data')))
        self._files = {root: _scan(kind, root, self.issues, view) for kind, _, root in self._sources}
        self._plugins = {root: [entry for entry in files
                                if entry[0][0] == 'Data' and '/' not in entry[1]
                                and entry[0][1].endswith(('.esm', '.esp', '.esl'))]
                         for root, files in self._files.items()}
        self._layers, self._states, self._registered = {}, {}, {}
        for record in saved['profiles']:
            profile = record['profile']
            for name, doc in record['documents'].items():
                if doc['status'] != 'present':
                    self.issues.append(dict(profile=profile, document=name, reason=doc['status']))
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
                    self.issues.append(dict(profile=profile, mod=row['name'], reason='missing-mod'))
                elif states[key]:
                    name = self._mods[key]
                    active.append(('mod', name, os.path.join(paths['mods'], name)))
            active.append(self._sources[-1])
            self._layers[profile] = tuple(dict(kind=k, name=n, path=p, priority=i)
                                          for i, (k, n, p) in enumerate(active))
        self.complete = saved['complete'] and not self.issues
        self.source_count = len(self._sources)
        self.physical_files = sum(map(len, self._files.values()))

    def layers(self, profile):
        """Return immutable ordering, with priority 0 first."""
        return tuple(layer.copy() for layer in self._layers[profile])

    def _groups(self, profile):
        """Group equal paths before materializing optional provider details."""
        streams = [_ordered(layer, self._files[layer['path']]) for layer in self._layers[profile]]
        identity = itemgetter(0)
        return groupby(merge(*streams, key=identity), key=identity)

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
        for identity, items in self._groups(profile):
            yield self._file(profile, identity, items)

    def plugin_sources(self, profile):
        """Physical plugin candidates, including disabled and unlisted mod directories."""
        active = {layer['path']: layer for layer in self._layers[profile]}
        for kind, name, root in self._sources:
            layer = active.get(root) or dict(kind=kind, name=name, path=root, priority=None)
            enabled = self._states[profile].get(name.casefold()) if kind == 'mod' else True
            for entry in self._plugins[root]:
                yield dict(_provider(layer, entry), plugin=entry[1], enabled=enabled)

    def recheck(self):
        """Reject a changed projection. Matching metadata does not prove byte equality."""
        issues = []
        if self._installed != _installed(self.saved['paths']['mods'], issues):
            raise ValueError('Installed directories changed')
        for kind, _, root in self._sources:
            if self._files[root] != _scan(kind, root, issues, self.view):
                raise ValueError('Physical layer changed: ' + root)
        if issues != [i for i in self.issues if 'path' in i]:
            raise ValueError('Physical scan errors changed')
        saved_profiles.recheck(self.saved)


def build(saved, *, view='physical'):
    return Index(saved, view=view)


def summary(saved, paths, *, view='physical'):
    """Stream a summary and only the explicitly requested provider chains."""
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
    profiles = []
    for record in saved['profiles']:
        profile = record['profile']
        row = dict(profile=profile, layers=len(index.layers(profile)), data=0, modRoot=0,
                   overwriteRoot=0, contested=0, selected=dict.fromkeys(paths))
        for identity, items in index._groups(profile):
            sources = list(items)
            _, winner, _ = sources[0]
            if identity[0] == 'Data':
                row['data'] += 1
            elif winner['kind'] == 'overwrite':
                row['overwriteRoot'] += 1
            else:
                row['modRoot'] += 1
            row['contested'] += len(sources) > 1
            if identity in wanted:
                item = index._file(profile, identity, sources)
                for name in wanted[identity]:
                    row['selected'][name] = item
        row['paths'] = row['data'] + row['modRoot'] + row['overwriteRoot']
        if view == 'vfs':
            del row['modRoot'], row['overwriteRoot']
        profiles.append(row)
    index.recheck()
    return dict(schema='mo2-bridge/project/1', source='inferred', view=view, atomic=False,
                archiveMembers='not-inspected', complete=index.complete, issues=index.issues,
                sources=index.source_count, physicalFiles=index.physical_files, profiles=profiles)
