"""Profile-relative loose and archived inputs. Never fall back past a broken winner."""
from collections import Counter, defaultdict
from contextlib import ExitStack
from zlib import crc32

from . import archives, records


def normalized(name):
    path = name.casefold().replace('\\', '/').removeprefix('data/').strip('/')
    if ':' in path or '..' in path.split('/'):
        raise ValueError('unsafe relative asset')
    return path


class Assets(ExitStack):
    def __init__(self, files, cache):
        super().__init__()
        self.files = files
        self.cache = cache
        self.mounts = {}
        self.locations = defaultdict(list)
        self.opened = {}
        self.coverage = Counter()
        self.limits = defaultdict(set)
        self.multiple = Counter()
        self.queries = {}
        self.dlls, self.distributions, self.configs = {}, {}, {}
        self.scripts, self.meshes, self.animations = [], [], []
        for path, providers in files.items():
            self._index(path)
            if path.endswith('.dll') and path.startswith('skse/plugins/') and path.count('/') == 2:
                self.dlls[path] = providers[0]
            elif path.endswith('_distr.ini'):
                self.distributions[path] = providers[0]
            if path.endswith(('.ini', '.json', '.xml')):
                self.configs[path] = providers

    def _index(self, path):
        if path.endswith('.pex') and path.startswith('scripts/') and path.count('/') == 1:
            self.scripts.append(path)
        elif path.endswith('.nif') and path.startswith('meshes/'):
            self.meshes.append(path)
        elif path.endswith('.hkx'):
            self.animations.append(path)

    def __contains__(self, key):
        return key in self.files or key in self.locations

    def add(self, archive, table, origin):
        self.mounts[archive] = origin
        for key, descriptor in table.items():
            # Include each virtual name once, but retain every ordered archive candidate.
            if key not in self:
                self._index(key)
            self.locations[key].append((archive, descriptor))

    def mod_source(self, key):
        """Identify a loose or inferred plugin-archive winner for a known asset."""
        if key in self.files:
            return self.files[key][0]['name'], None
        archive = self.locations[key][-1][0]
        if self.mounts[archive] != 'plugin_stem':
            return None, archive
        return self.files[archive][0]['name'], archive

    def _member(self, archive, descriptor):
        if archive not in self.opened:
            entry = self.files[archive][0]
            self.opened[archive] = self.enter_context(records.mapped(entry))
        return archives.member(self.opened[archive], descriptor)

    def decode(self, kind, row, parse, *, name=None, archive=None, descriptor=None, limit=None):
        """Cache both successes and failures across profiles for this exact input and budget."""
        key = kind, row['path'], row['size'], row['modifiedNs'], name, limit
        if key not in self.cache:
            try:
                if archive is None:
                    if limit is not None and row['size'] > limit:
                        raise ValueError('oversized loose file')
                    with records.mapped(row) as view:
                        value = parse(view if limit is None else view[:])
                else:
                    payload = self._member(archive, descriptor)
                    if len(payload) > limit:
                        raise ValueError('oversized archive payload')
                    value = parse(payload)
                self.cache[key] = value
            except (OSError, ValueError, IndexError, OverflowError) as exc:
                self.cache[key] = exc.with_traceback(None)
        return self.cache[key]

    def extract(self, name, kind, decode, *, only_archive=False, limit=16 << 20, member=None):
        name = normalized(name)
        loose = None if only_archive else self.files.get(name)
        if loose:
            archive, row, desc = None, loose[0], None
        else:
            matches = self.locations.get(name, ())
            if member is not None:
                matches = [m for m in matches if m[0] == member]
            if len(matches) > 1:
                self.multiple[kind] += 1
            # Index insertion order comes from the declared mount model.
            if not matches:
                return None
            archive, desc = matches[-1]
            row = self.files[archive][0]
        val = self.decode(kind, row, decode, name=name, archive=archive, descriptor=desc, limit=limit)
        if isinstance(val, Exception):
            self.limits[(kind, str(val))].add(name)
            return None
        self.coverage[kind + ('Loose' if loose else 'Archive')] += 1
        return val

    def archive_lookup(self, path):
        name = normalized(path)
        found = self.locations.get(name)
        if not found:
            self.queries[name] = dict(status='not_found')
            return None
        winner = found[-1][0]
        value = self.extract(name, 'crc', crc32, only_archive=True, limit=64 << 20)
        row = dict(status='unreadable' if value is None else 'inferred' if len(found) > 1 else 'single',
                   archive=winner, crc32=value)
        if len(found) > 1:
            row['candidates'] = [a for a, _ in found]
            row['candidateCrc32'] = {source: self.extract(name, 'crc', crc32, only_archive=True,
                                                          limit=64 << 20, member=source)
                                      for source, _ in found[:-1]}
        self.queries[name] = row
        if value is None:
            raise ValueError('Cannot read inferred archive member: ' + winner + ' / ' + name)
        return value, winner

    def enrich(self, pg):
        for manifest in pg.get('manifests', ()):
            for row in manifest['differences']:
                name = row['path'].casefold().replace('\\', '/')
                if name not in self.queries:
                    continue
                choice = self.queries[name]
                row['archiveEvidence'] = choice
                if choice['status'] == 'inferred' and row['original'] == 'changed':
                    others = {}
                    for source, other in choice['candidateCrc32'].items():
                        others[source] = dict(crc32=other, matches=other == row['expectedOriginal'] if other is not None else None)
                    row['lowerArchives'] = others
                    choice['matchesAlternative'] = any(x['matches'] for x in others.values())
        pg['archiveStatus'] = dict(Counter(v['status'] for v in self.queries.values()))
        pg['archiveResolution'] = 'inferred from INI, edition and active plugin order'
        pg['multipleArchives'] = {path: info for path, info in self.queries.items() if 'candidates' in info}

    def report(self, emit):
        for (kind, reason), paths in sorted(self.limits.items()):
            emit('review', 'resource_read_limit', kind, reason=reason, count=len(paths),
                 examples=sorted(paths)[:4],
                 providers={name: (self.files[name][0]['name'] if name in self.files
                                   else [a for a, _ in self.locations.get(name, ())])
                            for name in sorted(paths)[:4]})
        return dict(sorted(self.coverage.items()), inferredWinners=dict(self.multiple))
