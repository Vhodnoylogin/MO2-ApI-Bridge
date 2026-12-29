"""Read-only observations. No inferred compatibility or writes to profiles."""
from collections import deque
import os
import stat
from threading import Lock

from .base import one, parameters, safe
from .loadorder import cascade_dependents, dependent_index, plugin_names
from .reading import require_mod
from .vfsverify import disk_path, origin_row, redirected


def indexed(snapshot, section, key):
    rows = snapshot.get(section)
    if not isinstance(rows, list) or any(not isinstance(r, dict) or
            not isinstance(r.get(key), str) or not r[key] for r in rows):
        raise ValueError('Invalid snapshot rows')
    by_name = {r[key]: r for r in rows}
    if len(by_name) != len(rows):
        raise ValueError('Duplicate snapshot rows')
    return by_name


def differences(before, after):
    for sample in (before, after):
        if (not isinstance(sample, dict) or type(sample.get('schema')) is not int
                or sample['schema'] != 1 or any(not isinstance(sample.get(k), str)
                or not sample[k] for k in ('profile', 'instanceId'))):
            raise ValueError('Supply both snapshots from /snapshot')
    result = {}
    for section, key in [('mods', 'mod'), ('plugins', 'plugin')]:
        a, b = (indexed(s, section, key) for s in (before, after))
        result[section] = [{'before': a.get(k), 'after': b.get(k)}
                           for k in sorted(a.keys() | b.keys()) if a.get(k) != b.get(k)]
    return dict(result, beforeProfile=before['profile'], afterProfile=after['profile'],
                sameInstance=before['instanceId'] == after['instanceId'])


def master_links(rows, *, active_only=False):
    for row in rows.values():
        if active_only and not row['active']:
            continue
        for name in row['masters']:
            yield row, name, rows.get(name.casefold())


def master_issues(rows):
    for row, name, parent in master_links(rows, active_only=True):
        reason = ('missingMaster' if not parent else
                  'inactiveMaster' if not parent['active'] else
                  'lateMaster' if parent['loadOrder'] > row['loadOrder'] >= 0 else None)
        if reason:
            yield dict(type=reason, plugin=row['plugin'], master=name, mod=row['origin'])


def plugin_sample(reader, mods, files=None, *, ordered=False):
    """Share a native lookup within this sample, never across a write or another request."""
    fields = {'active', 'masters', 'origin'}
    if ordered:
        fields.add('loadOrder')
    plugins = reader.plugin_rows(fields=fields)
    providers = []
    for row in plugins:
        if row['origin'] in mods:
            path = row['plugin']
            # affected_plugins adds alternatives. Do not leak them into the files response.
            providers.append(dict(files[path]) if files and path in files else origin_row(reader.o, path))
    return plugins, providers


def plugin_index(plugins):
    rows = {row['plugin'].casefold(): row for row in plugins}
    if len(rows) != len(plugins):
        raise ValueError('Ambiguous plugin identities')
    return rows


def affected_plugins(rows, mods, providers):
    active = {k for k, row in rows.items() if row['active']}
    edges = dependent_index({k: rows[k]['masters'] for k in active}, active)
    roots = {k for k, row in rows.items() if row['origin'] in mods}
    disabled = roots & active
    closure = cascade_dependents(disabled, edges)
    uncertain = set()
    for row in providers:
        origins = row['origins']
        valid = row['winner'] in mods
        row['alternatives'] = [n for n in origins[1:] if n not in mods] if valid else None
        if not valid or row['alternatives']:
            uncertain.add(row['path'].casefold())
    # A dependent also losing a definite master is not conditional.
    conditional = (closure - cascade_dependents(disabled - uncertain, edges)
                   if uncertain & active else set())
    return dict(sourcePlugins=sorted(rows[k]['plugin'] for k in roots),
                providerEvidence=sorted(providers, key=lambda row: row['path']),
                conditional=sorted(rows[k]['plugin'] for k in conditional),
                affected=sorted(rows[k]['plugin'] for k in closure),
                remainingActive=sorted(rows[k]['plugin'] for k in active - closure),
                assumption='Current origin plugins disappear without replacement. Active master links only.')


class Events:
    """Bounded invalidations. Native callbacks never retain a Qt object or call HTTP."""
    def __init__(self):
        self.lock = Lock()
        self.records = deque(maxlen=256)
        self.sequence = self.profile_cursor = 0
        self.hooks = {}

    def start(self, organizer, tracker):
        with self.lock:
            self.records.clear()
            self.sequence = self.profile_cursor = 0
        # Native proxies retain slots across HTTP restarts. Attempt each registration
        # once, even if an implementation throws after retaining a callback.
        if self.hooks:
            return
        def bind(owner, hook, callback):
            try:
                self.hooks[hook] = getattr(owner, hook)(callback) is True
            except Exception:
                self.hooks[hook] = False

        mods, plugins = safe(lambda: organizer.modList()), safe(lambda: organizer.pluginList())
        # A one-argument callback selects the map overload, not deprecated pairs.
        bind(mods, 'onModStateChanged', lambda states: self.add('mods.state', states))
        bind(mods, 'onModMoved', lambda name, old, new: self.add('mods.moved', [name]))
        bind(mods, 'onModInstalled', lambda mod: self.add('mods.installed'))
        bind(mods, 'onModRemoved', lambda name: self.add('mods.removed', [name]))
        bind(plugins, 'onPluginStateChanged', lambda states: self.add('plugins.state', states))
        bind(plugins, 'onPluginMoved', lambda name, old, new: self.add('plugins.moved', [name]))
        self.hooks['onRefreshed'] = safe(
            lambda: tracker.attach(plugins, lambda: self.add('plugins.refreshed')), False)
        bind(organizer, 'onProfileChanged', lambda old, new: self.add('profiles.changed'))
        bind(organizer, 'onProfileCreated', lambda profile: self.add('profiles.created'))
        bind(organizer, 'onProfileRemoved', lambda name: self.add('profiles.removed', [name]))
        bind(organizer, 'onProfileRenamed',
             lambda profile, old, new: self.add('profiles.renamed', [old, new]))

    def add(self, kind, names=(), *, download=None):
        # Large state maps already exist in Python. Avoid copying them on the UI thread.
        with self.lock:
            self.sequence += 1
            record = dict(sequence=self.sequence, type=kind)
            if download is not None:
                record['downloadActivity'] = dict(download)
            else:
                self.profile_cursor = self.sequence
            if names:
                record['count'] = len(names)
                if len(names) <= 32:
                    record['names'] = list(names)
            self.records.append(record)

    def read(self, q, ctx):
        boot = ctx.boot_id
        after = one(q, 'after', None)
        if after is not None:
            after = int(after)
            if after < 0:
                raise ValueError('Expected after >= 0')
        with self.lock:
            cursor, profile_cursor = self.sequence, self.profile_cursor
            if after is None:
                after = cursor
            lost = (one(q, 'serverBootId', boot) != boot
                    or not cursor - len(self.records) <= after <= cursor)
            events = ([] if lost or after == cursor else
                      [r for r in self.records if r['sequence'] > after])
        return dict(serverBootId=boot, cursor=cursor, profileCursor=profile_cursor, lost=lost, events=events,
                    hooks=dict(self.hooks), mutation=ctx.mutations.observation())


class Inspection:
    def __init__(self, reader):
        self.reader = reader

    def snapshot(self, q=None):
        reader = self.reader

        def sample():
            return reader.mod_rows(fields=reader.MOD_FIELDS), reader.plugin_rows()

        profile, (mods, plugins) = reader.ctx.observe(parameters(q), sample)
        return dict(schema=1, instanceId=reader.ctx.instance_id, profile=profile, atomic=False,
                    mods=mods, plugins=reader.sort_plugins(plugins))

    def diff(self, body):
        return differences(body.get('before'), body.get('after'))

    def _direct_masters(self, plugin):
        # Only the selected row needs a masters read. Missing names remain edges.
        pl = self.reader.o.pluginList()
        names = plugin_names(pl.pluginNames())
        if names is None:
            raise ValueError('Ambiguous plugin identities')
        name = names.get(plugin.casefold())
        if not name:
            raise ValueError('Unknown plugin')
        row = dict(plugin=name, origin=pl.origin(name), masters=list(pl.masters(name)))
        rows = {name.casefold(): row}
        for master in row['masters']:
            key = master.casefold()
            if key in names and key not in rows:
                rows[key] = dict(origin=pl.origin(names[key]), masters=[])
        return rows

    def _links(self, q, mod=None):
        def sample():
            if mod is not None:
                require_mod(self.reader.o.modList(), mod, exact=True)
            return plugin_sample(self.reader, {mod} if mod is not None else set(), ordered=True)

        profile, (plugins, origins) = self.reader.ctx.observe(parameters(q), sample)
        return profile, plugin_index(self.reader.sort_plugins(plugins)), origins

    def graph(self, q):
        mod, plugin = one(q, 'mod', None), one(q, 'plugin', None)
        direction = one(q, 'direction', 'both')
        if (direction not in ('masters', 'dependents', 'both')
                or ('direction' in (q or {}) and not plugin) or (mod is not None and plugin is not None)):
            raise ValueError('Select mod or plugin. Direction requires a plugin')
        if direction == 'masters':
            profile, rows = self.reader.ctx.observe(parameters(q), lambda: self._direct_masters(plugin))
        else:
            profile, rows, origins = self._links(q, mod)
        links = master_links(rows)
        if plugin is not None and direction != 'masters':
            key = plugin.casefold()
            if key not in rows:
                raise ValueError('Unknown plugin')
            links = ((row, name, parent) for row, name, parent in links
                     if (direction != 'dependents' and row is rows[key])
                     or parent is rows[key])
        edges = [{'plugin': row['plugin'], 'mod': row['origin'], 'master': name,
                  'masterMod': parent['origin'] if parent else None}
                 for row, name, parent in links]
        result = dict(profile=profile, edges=edges)
        if mod is not None:
            result.update(affected_plugins(rows, {mod}, origins))
        return result

    def diagnostics(self, q):
        profile, rows, _ = self._links(q)
        return dict(profile=profile, issues=list(master_issues(rows)),
                    plugins=len(rows), scope='active plugin masters and load order')

    def overwrite(self, q):
        root = self.reader.run_main(lambda: self.reader.o.overwritePath())
        if not root or not os.path.isabs(root):
            raise ValueError('Overwrite directory unavailable')
        root = disk_path(root)
        rows, skipped, pending = [], [], [root]
        entries = 0
        while pending:
            path = pending.pop()
            relative = os.path.relpath(path, root).replace(os.sep, '/')
            try:
                info = os.lstat(path)
                if redirected(info):
                    skipped.append(relative)
                elif stat.S_ISDIR(info.st_mode):
                    with os.scandir(path) as items:
                        for child in items:
                            entries += 1
                            if entries > 10000:
                                raise ValueError('Overwrite inventory too large')
                            pending.append(child.path)
                elif stat.S_ISREG(info.st_mode) and path != root:
                    rows.append(dict(path=relative, bytes=info.st_size, modifiedNs=info.st_mtime_ns))
                else:
                    skipped.append(relative)
            except OSError:
                skipped.append(relative)
        rows.sort(key=lambda row: row['path'])
        return dict(files=rows, skipped=sorted(skipped), complete=not skipped, atomic=False)
