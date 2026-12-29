# -*- coding: utf-8 -*-
"""Reads of state and of the virtual Data. Changes nothing and always works, even while MO2
is busy with a running program.

Everything here answers the question "what is there right now": a mod's card and analysis,
the lists of mods, profiles and plugins, the files of the virtual Data and who provides
them, and a full VFS export.
"""
import csv
import heapq
import os
from functools import partial, partialmethod
import json
import hashlib
from threading import Lock

import mobase

from . import i18n, operations, peinfo, vfsverify
from .archives import archive_member, relative_files
from .base import Domain, one, parameters, safe
from .loadorder import plugin_activation
from .provenance import decode_provenance, provenance_status


def diagnostic_error(report, phase, path, error, limit):
    """Retain bounded evidence while counting every incomplete diagnostic step."""
    if report is None:
        return
    report['errorCount'] += 1
    if len(report['errors']) < max(0, limit):
        report['errors'].append({'phase': phase, 'path': str(path), 'error': str(error)})


def reported_origins(organizer, path, diagnostics, limit):
    try:
        return vfsverify.providers(organizer, path)
    except Exception as exc:
        diagnostic_error(diagnostics, 'origins', path, exc, limit)
        return None


def subtree(value):
    return '' if value in ('', '.') else archive_member(value).replace('/', os.sep)


def directories(organizer, path):
    # OrganizerCore special-cases "." for findFiles and findFileInfos only.
    return list(organizer.listDirectories('' if path == '.' else path))


def inventory(root, error_limit, folder=''):
    """Walk installed loose files on the worker. MO2 metadata is not a Data file."""
    diagnostics = {'errorCount': 0, 'errors': []}

    def on_error(exc):
        diagnostic_error(diagnostics, 'inventory', getattr(exc, 'filename', root), exc, error_limit)

    files = []
    try:
        if not root or not os.path.isabs(root):
            raise ValueError('Mod directory unavailable')
        root = vfsverify.disk_path(root)
        if folder:
            for part in folder.split(os.sep):
                root = os.path.join(root, part)
                if vfsverify.redirected(os.lstat(root)) or not os.path.isdir(root):
                    raise ValueError('Invalid or redirected mod subdirectory')
            files.extend(os.path.join(folder, path) for path in relative_files(root, on_error))
        else:
            files.extend(relative_files(root, on_error, payload=True))
    except Exception as exc:
        on_error(exc)
    return files, diagnostics


def first_files(files, limit):
    # Preserve the legacy negative slice and avoid sorting a large list for a small sample.
    if 0 <= limit <= len(files) // 64:
        return heapq.nsmallest(limit, files)
    return sorted(files)[:limit]


def installed_file_rows(metadata, limit, *, declared=None, default=None):
    """Read the native array with a bounded count, restoring the caller's QSettings scope."""
    count = metadata.beginReadArray('installedFiles')
    try:
        if declared is not None and count != declared:
            raise ValueError('installed-files-invalid')
        if count > limit:
            raise OverflowError('installed-file-limit')
        rows = []
        for index in range(count):
            metadata.setArrayIndex(index)
            rows.append({'modId': metadata.value('modid', default),
                         'fileId': metadata.value('fileid', default)})
        return rows
    finally:
        metadata.endArray()


def installed_file_metadata(path, limit):
    """Read only the bounded native source-ID array; never inspect payload or downloads."""
    if not path or not os.path.isfile(os.path.join(path, 'meta.ini')):
        return None, 'native-metadata-unavailable'
    try:
        from PyQt6.QtCore import QSettings
        metadata = QSettings(os.path.join(path, 'meta.ini'), QSettings.Format.IniFormat)
        metadata.setFallbacksEnabled(False)
        if metadata.status() != QSettings.Status.NoError:
            return None, 'native-metadata-unreadable'
        if not metadata.contains('installedFiles/size'):
            return None, 'installed-files-unavailable'
        declared = metadata.value('installedFiles/size')
        if isinstance(declared, bool) or not isinstance(declared, (int, str)):
            return None, 'installed-files-invalid'
        declared = int(declared)
        if declared < 0 or declared > max(0, limit):
            return None, 'installed-files-limit'
        try:
            rows = installed_file_rows(metadata, limit, declared=declared)
        except ValueError:
            return None, 'installed-files-invalid'
        if metadata.status() != QSettings.Status.NoError:
            return None, 'native-metadata-unreadable'
        return rows, None
    except Exception:
        return None, 'native-metadata-unavailable'


def read_provenance(raw, current, path, limit, unavailable=False):
    """Keep the existing decoded record while adding an explicitly limited assessment."""
    if unavailable:
        record, record_error = None, 'setting-unavailable'
    elif raw is None:
        record, record_error = None, None
    else:
        try:
            record, record_error = decode_provenance(raw), None
        except Exception:
            record, record_error = None, 'invalid-json'
    installed_files, metadata_error = None, None
    snapshot = record.get('nativeMetadata') if isinstance(record, dict) else None
    if isinstance(snapshot, dict):
        installed_files, metadata_error = installed_file_metadata(path, limit)
    status = provenance_status(record, current, installed_files, metadata_error, limit)
    if record_error:
        status.update(state='unknown' if unavailable else 'malformed', reasons=[record_error])
    return record, status


def _row_digest(rows):
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode('utf-8')).hexdigest()


def _native_bool(owner, method, *args):
    value = safe(lambda: getattr(owner, method)(*args))
    return value if isinstance(value, bool) else None


_TYPE_INPUTS = {
    'isMasterFlagged': {'master', 'mo2MasterFlagged', 'mo2OrderGroup'},
    'isLightFlagged': {'esl', 'mo2LightFlagged', 'mo2LightEligible'},
    'hasMasterExtension': {'master', 'mo2OrderGroup'},
    'hasLightExtension': {'esl', 'mo2OrderGroup', 'mo2LightEligible'},
}


def _plugin_type(plugin_list, name, light_supported, methods):
    # Evaluate only the native predicates needed for the requested columns.
    flags = {method: _native_bool(plugin_list, method, name) for method in methods}
    master_flag, light_flag = flags.get('isMasterFlagged'), flags.get('isLightFlagged')
    master_extension, light_extension = flags.get('hasMasterExtension'), flags.get('hasLightExtension')
    master = bool(master_flag or master_extension)
    esl = bool(light_flag or light_extension)

    order_group = None
    if master or light_extension:
        order_group = 'master'
    elif None not in (master_flag, master_extension, light_extension):
        order_group = 'regular'

    light_eligible = light_supported
    if not esl and light_supported is not False:
        light_eligible = None if None in (light_flag, light_extension) else False

    return {'master': master, 'esl': esl, 'extension': os.path.splitext(name)[1].lower(),
            'mo2MasterFlagged': master_flag, 'mo2LightFlagged': light_flag,
            'mo2OrderGroup': order_group, 'mo2LightEligible': light_eligible}


def _selection(q, kind, allowed, default=None):
    """Both lists accept repeated exact names and one comma-separated field list."""
    names = (q or {}).get('name')
    if names is not None:
        names = set(names if isinstance(names, list) else [names])
        if not names or '' in names:
            raise ValueError(i18n.t('err.needName'))
    fields = allowed if default is None else default
    if 'fields' in (q or {}):
        fields = {key.strip() for key in one(q, 'fields', '').split(',')}
        if not fields <= allowed:
            raise ValueError('Unknown ' + kind + ' field')
    return names, fields


def _visible_names(visible, names, kind):
    if names is None:
        return visible
    missing = names.difference(visible)
    if missing:
        name = min(missing)
        raise ValueError(i18n.t('err.noSuchMod', mod=name) if kind == 'mod'
                         else i18n.t('err.noSuchPlugin', name=name))
    return [name for name in visible if name in names]


def _mod_flags(ml, name):
    state = ml.state(name)
    return bool(state & mobase.ModState.ACTIVE), bool(state & mobase.ModState.ESSENTIAL)


def _mod_entry(ml, name):
    return name, *_mod_flags(ml, name), ml.priority(name)


def mod_target(ml, name, mod):
    """The same native fields back identity, card and removal evidence."""
    _, active, essential, priority = _mod_entry(ml, name)
    return dict(path=safe(mod.absolutePath, ''), active=active, essential=essential,
                priority=priority, installationFile=safe(mod.installationFile),
                version=safe(lambda: mod.version().displayString()),
                nexusId=safe(mod.nexusId), gameName=safe(mod.gameName))


def mod_name(query):
    name = one(query, 'name', '')
    if not name:
        raise ValueError(i18n.t('err.needName'))
    return name


def require_mod(ml, name, *, exact=False):
    mod = ml.getMod(name)
    found = mod is not None
    if exact:
        observed = safe(lambda: mod.name()) if found else None
        readable = isinstance(observed, str)
        matches = readable and observed != '' and observed == name
        found = vfsverify.identity_allowed(int(found), int(matches), int(readable))
    if not found:
        raise ValueError(i18n.t('err.noSuchMod', mod=name))
    return mod


def mod_card_fields(name, mod, target, nexus_url):
    """Fields shared by the user-facing card and the pre-removal receipt."""
    nid = target['nexusId'] if target['nexusId'] is not None else 0
    game = target['gameName'] or ''
    return dict(mod=name, path=target['path'], priority=target['priority'], active=target['active'],
                version=target['version'] or '', installationFile=target['installationFile'] or '',
                nexusId=nid, gameName=game, url=nexus_url(game, nid),
                categories=list(safe(mod.categories, []) or []))


def mod_receipt(mod):
    try:
        return mod.pluginSetting('mo2aibridge', 'installProvenance', 'null'), True
    except Exception:
        return None, False


def _mod_order_identity(ml):
    order = [_mod_entry(ml, name) for name in ml.allModsByProfilePriority()]
    return {'modCount': len(order), 'modOrderSha256': _row_digest(order)}


class Reader(Domain):

    def __init__(self, ctx, guard):
        super().__init__(ctx, guard)
        self._vfs_verification = Lock()

    def native_identity(self, name, include_order=False, *, exact=False):
        """Observe native identity/order on Qt; this is not an external-writer revision."""
        ml = self.o.modList()
        mod = require_mod(ml, name, exact=True) if exact else ml.getMod(name)
        return self._identity(name, ml, mod, include_order)

    def _identity(self, name, ml, mod, include_order=False):
        profile = self.o.profile()
        target = mod_target(ml, name, mod) if mod is not None else None
        identity = {'serverBootId': self.ctx.boot_id, 'instanceId': self.ctx.instance_id,
                    'profile': profile.name(), 'profilePath': os.path.realpath(profile.absolutePath()),
                    'modsPath': os.path.realpath(self.o.modsPath()), 'mod': name, 'target': target}
        if include_order:
            identity.update(_mod_order_identity(ml))
        return identity

    @staticmethod
    def snapshot_evidence(observations):
        """Report observed divergence separately from existing collection-completeness flags."""
        # Order is sampled only at analysis boundaries. Compare each field with
        # its first sample, keeping known divergence even if a card is missing.
        first = {}
        state = 'no-observed-divergence' if observations else 'unknown'
        for row in observations.values():
            if row is None:
                state = 'unknown'
            elif any(key in first and value != first[key] for key, value in row.items()):
                state = 'diverged'
                break
            else:
                first.update(row)
        return {'state': state, 'observations': observations,
                'nativeAtomic': False, 'diskAtomic': False, 'externalWritersTracked': False,
                'unobservedIntermediateChangesPossible': True}

    # ================================================== state
    def ping(self, _=None):
        def f():
            # A cold cache is warmed inside this one main-thread job, never by
            # a separate ten-second wait in the HTTP thread's busy check.
            if self.guard.game_exe is None:
                self.guard.prime()
            return {'ok': True,
                    'profile': self.o.profile().name(),
                    'game': self.o.managedGame().gameShortName(),
                    'mo2Version': self.o.appVersion().displayString(),
                    'modsPath': self.o.modsPath(),
                    'overwrite': self.o.overwritePath(),
                    'downloads': self.o.downloadsPath()}
        # Busy is determined first and without the main thread: this is the very call needed
        # when MO2 is not responding, and it has to answer quickly.
        res = {'busy': self.guard.busy(refresh_game=False)}
        try:
            res.update(self.run_main(f, timeout=self.timeout('ping')))
            # The first successful native read may have discovered the game name.
            res['busy'] = self.guard.busy(refresh_game=False)
            res['mainThread'] = 'ok'
        except Exception as exc:
            # An unresponsive main thread is an answer, not an error: it means MO2 is busy
            # with something.
            res['ok'] = False
            res['mainThread'] = str(exc)
        busy = res['busy']
        res['busyKnown'] = bool(self.guard.game_exe) and (busy is None or busy['processScanComplete'])
        # Process/run occupancy and live download activity have separate lifetimes.
        if hasattr(self.ctx, 'downloads'):
            res['downloadActivity'] = self.ctx.downloads.snapshot()
        return res

    def api(self, _=None):
        """What this MO2 build can actually do - without guessing from the documentation."""
        def f():
            out = {}
            for label, obj in (('IOrganizer', self.o), ('IModList', self.o.modList()),
                               ('IPluginList', self.o.pluginList()),
                               ('IProfile', self.o.profile())):
                try:
                    out[label] = sorted(x for x in dir(obj) if not x.startswith('_'))
                except Exception as exc:
                    out[label] = ['error: %s' % exc]
            return out
        return self.run_main(f)

    _mod_basic = frozenset(('mod', 'active', 'essential', 'priority'))
    MOD_FIELDS = _mod_basic | {'version'}

    def mod_rows(self, *, names=None, fields=_mod_basic):
        ml = self.o.modList()
        visible = _visible_names(ml.allModsByProfilePriority(), names, 'mod')
        flags = 'active' in fields or 'essential' in fields
        rows = []
        for name in visible:
            row = {'mod': name}
            if flags:
                active, essential = _mod_flags(ml, name)
                if 'active' in fields:
                    row['active'] = active
                if 'essential' in fields:
                    row['essential'] = essential
            if 'priority' in fields:
                row['priority'] = ml.priority(name)
            if 'version' in fields:
                row['version'] = safe(lambda: ml.getMod(name).version().displayString())
            rows.append(row)
        return rows

    def mods(self, q=None):
        if q and q.keys() & {'name', 'fields', 'expectedProfile', 'expectedInstance', 'expectedServerBootId'}:
            names, fields = _selection(q, 'mod', self.MOD_FIELDS, self._mod_basic)
            _, rows = self.ctx.observe(parameters(q), lambda: self.mod_rows(names=names, fields=fields))
        else:
            rows = self.run_main(self.mod_rows)
        return {'count': len(rows), 'mods': rows}

    _types = {'extension'}.union(*_TYPE_INPUTS.values())
    _getters = {'loadOrder': 'loadOrder', 'origin': 'origin', 'masters': 'masters',
                'priority': 'priority', 'empty': 'hasNoRecords'}
    _fields = _types.union(_getters, {'plugin', 'active'})

    def plugin_rows(self, *, names=None, fields=None):
        pl = self.o.pluginList()
        visible = _visible_names(pl.pluginNames(), names, 'plugin')
        if fields is None:
            fields = self._fields
        getters = [(key, method) for key, method in self._getters.items() if key in fields]
        types = sorted(fields & self._types)
        methods = [method for method, needed in _TYPE_INPUTS.items() if not fields.isdisjoint(needed)]
        supported = None
        if 'mo2LightEligible' in fields:
            game = safe(lambda: self.o.gameFeatures().gameFeature(mobase.GamePlugins))
            supported = _native_bool(game, 'lightPluginsAreSupported')
        rows = []
        for n in visible:
            row = {'plugin': n}
            if 'active' in fields:
                row['active'] = plugin_activation(pl, n, mobase.PluginState)
                if row['active'] is None:
                    raise ValueError(i18n.t('err.noSuchPlugin', name=n))
            for key, method in getters:
                value = getattr(pl, method)(n)
                row[key] = list(value) if key == 'masters' else value
            if types:
                flags = _plugin_type(pl, n, supported, methods)
                row.update((key, flags[key]) for key in types)
            rows.append(row)
        return rows

    @staticmethod
    def sort_plugins(rows):
        rows.sort(key=lambda row: row['loadOrder'] if row['loadOrder'] >= 0 else 10 ** 6)
        return rows

    def plugins(self, q=None):
        names, fields = _selection(q, 'plugin', self._fields)
        _, rows = self.ctx.observe(parameters(q), lambda: self.plugin_rows(names=names, fields=fields))
        if 'loadOrder' in fields:
            self.sort_plugins(rows)
        return {'count': len(rows), 'plugins': rows}

    # ================================================== card and analysis
    def mod(self, q, *, snapshot_order=False):
        """Everything MO2 knows about a mod. Three of these fields are not in meta.ini at all:
        isSeparator (otherwise deduced from a name suffix, that is, from a convention),
        categories (MO2 keeps its own categories separately) and ignoredVersion with endorsed
        (which updates the user has already dismissed).
        """
        name = mod_name(q)

        def f():
            ml = self.o.modList()
            m = require_mod(ml, name)
            before = self._identity(name, ml, m)
            current = before['target']
            fields = mod_card_fields(name, m, current, self.nexus_url)
            own_url = safe(m.url, '') or ''
            raw, available = mod_receipt(m)
            card = {**fields, 'essential': current['essential'],
                    'displayName': safe(lambda: ml.displayName(name), name),
                    'isSeparator': safe(m.isSeparator, False),
                    'isForeign': safe(m.isForeign, False),
                    'isBackup': safe(m.isBackup, False),
                    'isOverwrite': safe(m.isOverwrite, False),
                    'url': fields['url'] or own_url, 'urlFromMO2': own_url,
                    'newestVersion': safe(lambda: m.newestVersion().displayString(), ''),
                    'ignoredVersion': safe(lambda: m.ignoredVersion().displayString(), ''),
                    'primaryCategory': safe(m.primaryCategory, 0),
                    'notes': safe(m.notes, ''), 'comments': safe(m.comments, ''),
                    'endorsed': str(safe(m.endorsedState, '')),
                    'tracked': str(safe(m.trackedState, ''))}
            card['snapshot'] = self.snapshot_evidence(
                {'before': before, 'after': self.native_identity(name, snapshot_order)})
            return card, raw, current, not available
        card, raw, current, unavailable = self.run_main(f)
        # The Qt job only snapshots native getters. JSON parsing and bounded INI
        # evidence stay outside it, and neither can certify the archive or payload.
        card['installProvenance'], card['installProvenanceStatus'] = read_provenance(
            raw, current, card['path'], self.limit(), unavailable)
        return card

    def mod_files(self, q):
        """A page of installed files without a card or a virtual Data lookup."""
        args = parameters(q)
        name = mod_name(args)
        offset, limit = int(args.get('offset', 0)), int(args.get('limit', self.limit()))
        if offset < 0 or limit < 1:
            raise ValueError('Expected offset >= 0 and limit >= 1')

        def target():
            boundary = self.ctx.read_boundary(args)
            return boundary, require_mod(self.o.modList(), name, exact=True).absolutePath()

        folder = subtree(args.get('path', ''))
        before, root = self.run_main(target)
        files, diagnostics = inventory(root, self.limit(), folder)
        if (before, root) != self.run_main(target):
            raise ValueError('Profile or mod changed')
        page = first_files(files, offset + limit)[offset:]
        return dict(mod=name, profile=before[0], offset=offset, total=len(files),
                    files=[path.replace(os.sep, '/') for path in page],
                    more=offset + len(page) < len(files), atomic=False,
                    complete=not diagnostics['errorCount'], **diagnostics)

    def _conflicts(self, files, enabled, limit, diagnostics, observations, epoch):
        """Yield to the UI between bounded batches of native origin lookups."""
        before = observations['collectionBefore']
        name = before['mod']
        wins, loses = [], []
        attempted = won = contested = succeeded = 0
        error_limit = self.limit()

        def collect(batch):
            nonlocal won, contested, succeeded
            profile = self.o.profile().name()
            current = self.ctx.mutations.observation()
            if profile != before['profile'] or current != epoch or current['active']:
                return {'profile': profile, 'bridgeMutation': current}
            for rel in batch:
                origins = reported_origins(self.o, rel, diagnostics, error_limit)
                if origins is None:
                    continue
                succeeded += 1
                # An inactive mod can contain the same path as two *other*
                # providers. It has no part in that live VFS conflict.
                if len(origins) < 2 or name not in origins:
                    continue
                contested += 1
                winner = origins[0] == name
                won += winner
                bucket = wins if winner else loses
                if limit < 0 or len(bucket) < limit:
                    bucket.append({'file': rel, 'providers': origins})

        batch_size = 256
        for start in range(0, len(files) if enabled else 0, batch_size):
            batch = files[start:start + batch_size]
            interruption = self.run_main(lambda: collect(batch), timeout=self.timeout('analyze'))
            if interruption:
                before['bridgeMutation'] = epoch
                observations['collectionInterrupted'] = interruption
                diagnostic_error(diagnostics, 'origins', batch[0], 'Profile or Bridge state changed',
                                 error_limit)
                break
            attempted += len(batch)
        if limit < 0:
            wins, loses = wins[:limit], loses[:limit]
        return dict(checked=enabled, contested=contested,
                    complete=enabled and not diagnostics['errorCount'],
                    attempted=attempted, succeeded=succeeded, failed=attempted - succeeded,
                    winsCount=won, losesCount=contested - won, wins=wins, loses=loses)

    def _analysis(self, q, *, conflicts_only):
        name = mod_name(q)
        want_conf = conflicts_only or one(q, 'conflicts', '1') != '0'
        limit = int(one(q, 'limit', str(self.limit('analyzeLimit'))))
        error_limit = self.limit()

        args = parameters(q)
        folder = subtree(args.get('path', '')) if conflicts_only else ''
        if conflicts_only and limit < 0:
            raise ValueError('Expected limit >= 0')

        def identity():
            if conflicts_only:
                self.ctx.read_boundary(args)
            return self.native_identity(name, include_order=True, exact=conflicts_only)

        epoch = self.ctx.mutations.observation()
        before = self.run_main(identity, timeout=self.timeout('analyze'))
        if before['target'] is None:
            raise ValueError(i18n.t('err.noSuchMod', mod=name))
        root = before['target']['path']
        files, diagnostics = inventory(root, error_limit, folder)
        inventory_complete = not diagnostics['errorCount']
        observations = {'collectionBefore': before}
        conflicts = self._conflicts(files, want_conf, limit, diagnostics, observations, epoch)
        observations['collectionAfter'] = self.run_main(identity, timeout=self.timeout('analyze'))
        res = dict(mod=name, files=len(files), inventoryComplete=inventory_complete, conflicts=conflicts)
        if conflicts_only:
            before['bridgeMutation'] = epoch
            observations['collectionAfter']['bridgeMutation'] = self.ctx.mutations.observation()
            snapshot = self.snapshot_evidence(observations)
            complete = conflicts['complete'] and snapshot['state'] == 'no-observed-divergence'
            return dict(res, profile=before['profile'], snapshot=snapshot,
                        complete=complete, partial=not complete, **diagnostics)
        res.update(path=root, sample=first_files(files, limit),
                   plugins=[x for x in files if x.lower().endswith(('.esp', '.esm', '.esl'))])
        # Keep card failures isolated, and assess provenance disk evidence off Qt. The
        # runner supports same-thread calls; separate jobs need identity comparison,
        # because neither their native observations nor the disk reads are a transaction.
        try:
            res['card'] = self.mod({'name': name}, snapshot_order=True)
        except Exception as exc:
            res['card'] = {'error': str(exc)}
            diagnostic_error(diagnostics, 'card', name, exc, error_limit)
        res.update(complete=not diagnostics['errorCount'], partial=bool(diagnostics['errorCount']), **diagnostics)
        card_observations = res['card'].get('snapshot', {}).get('observations', {})
        observations.update(cardBefore=card_observations.get('before'),
                            cardAfter=card_observations.get('after'))
        latest = self.ctx.mutations.observation()
        if latest != epoch:
            before['bridgeMutation'] = epoch
            observations['finalBoundary'] = {'bridgeMutation': latest}
        res['snapshot'] = self.snapshot_evidence(observations)
        return res

    # ================================================== the virtual Data

    mod_conflicts = partialmethod(_analysis, conflicts_only=True)
    analyze = partialmethod(_analysis, conflicts_only=False)

    def vfs(self, q):
        path = one(q, 'path', '.')
        kind = one(q, 'kind', 'files')
        if kind not in ('files', 'dirs', 'both'):
            raise ValueError('Expected files, dirs or both')

        def sample():
            result = {'path': path}
            if kind != 'dirs':
                mask = one(q, 'filter', '*')
                result.update(filter=mask, files=list(self.o.findFiles(path, mask)))
            if kind != 'files':
                result['dirs'] = directories(self.o, path)
            return result
        return self.ctx.observe(parameters(q), sample)[1]

    def origins(self, q):
        rel = one(q, 'path', '')
        # Preserve native priority, winner first.
        return self.run_main(lambda: {'path': rel, 'origins': vfsverify.providers(self.o, rel)})

    def resolve(self, q):
        p = one(q, 'path', '')
        if not p:
            raise ValueError(i18n.t('err.needPath'))

        return self.run_main(lambda: {'path': p, 'real': self.o.resolvePath(p)})

    def _batch(self, body):
        return vfsverify.PathBatch(body, self.cfg.vfs_path_limit())

    def analyze_paths(self, body):
        batch = self._batch(body)
        name = body.get('name')
        if not isinstance(name, str) or not name.strip():
            raise ValueError(i18n.t('err.needName'))
        epoch = self.ctx.mutations.observation()

        def collect():
            self.ctx.expected(body)
            before = dict(self.native_identity(name, include_order=True, exact=True), bridgeMutation=epoch)
            if epoch['active']:
                return before, {}
            return before, batch.origins(self.o)

        before = after = reason = None
        origins, members = {}, {}
        try:
            before, origins = self.run_main(collect)
            if epoch['active']:
                reason = 'bridge-mutation-active'
            else:
                root = before['target']['path']
                members = {path: vfsverify.loose_member(root, path) for path in batch.distinct}
                after = self.run_main(lambda: self.native_identity(name, include_order=True))
                after['bridgeMutation'] = self.ctx.mutations.observation()
                if before != after:
                    reason = 'snapshot-diverged'
        except operations.JobPending:
            reason = 'native-sampling-timeout'
        snapshot = self.snapshot_evidence({'before': before, 'after': after})
        rows = {path: vfsverify.path_observation(path, name, origins.get(path, {}).get('origins'), members.get(path), reason)
                for path in batch.distinct}
        return batch.result(rows, mod=name, snapshot=snapshot,
                            complete=all(row['status'] == 'ok' for row in rows.values()))

    def _vfs_profile_state(self):
        profile, pl = self.o.profile(), self.o.pluginList()
        plugins = [(name, plugin_activation(pl, name, mobase.PluginState), pl.priority(name), pl.loadOrder(name))
                   for name in sorted(pl.pluginNames())]
        return {'serverBootId': self.ctx.boot_id, 'instanceId': self.ctx.instance_id,
                'profile': profile.name(), 'profilePath': os.path.normpath(profile.absolutePath()),
                **_mod_order_identity(self.o.modList()), 'pluginCount': len(plugins),
                'pluginOrderSha256': _row_digest(plugins)}

    def vfs_lookup(self, body):
        """One native sample, without stat, hashing or a second resolver pass."""
        batch = self._batch(body)
        if 'fields' in body and body['fields'] != ['origins']:
            raise ValueError('Only fields=["origins"] or the full default are supported')
        sample = batch.origins if 'fields' in body else batch.lookup
        profile, rows = self.ctx.observe(body, lambda: sample(self.o))
        return batch.result(rows, profile=profile, mappingRechecked=False,
                            complete=all(row['status'] != 'native-unavailable' for row in rows.values()))

    def dll(self, q):
        body = parameters(q)
        path = archive_member(body.get('path'))
        if not path.lower().startswith('skse/plugins/') or not path.lower().endswith('.dll'):
            raise ValueError('Expected SKSE/Plugins/*.dll')
        data = bytearray()
        result = self.vfs_verify(dict(body, paths=[path]), capture=data, byte_limit=peinfo.MAX_BYTES)
        row = result['files'][0]
        if row['status'] == 'verified':
            try:
                row['pe'] = peinfo.headers(data)
            except ValueError as exc:
                row['peError'] = str(exc)
                result['complete'] = False
        return result

    def vfs_verify(self, body, *, capture=None, byte_limit=None):
        batch = self._batch(body)
        if not self._vfs_verification.acquire(blocking=False):
            return self._vfs_unavailable(batch, 'verification-in-progress')
        try:
            budget = self.limit('vfsVerifyByteLimit')
            if byte_limit is not None:
                budget = min(budget, byte_limit)
            return self._vfs_verify_owned(body, batch, budget, capture)
        except operations.JobPending:
            # A started Qt job contains only one native sample. Polling its job
            # would never complete the full batch or run the remaining checks.
            return self._vfs_unavailable(batch, 'native-sampling-timeout')
        finally:
            self._vfs_verification.release()

    def _vfs_unavailable(self, batch, reason):
        snapshot = self.snapshot_evidence({'before': None, 'after': None})
        snapshot.update(reason=reason, mappingRechecked=False)
        rows = {path: vfsverify.file_row(path, 'not-run') for path in batch.distinct}
        return batch.result(rows, profile=None, complete=False, snapshot=snapshot)

    def _vfs_verify_owned(self, body, batch, budget, capture):
        def collect(initial=False):
            # Native profile state and all paths are read in one Qt turn.
            if initial:
                self.ctx.expected(body)
            return self._vfs_profile_state(), batch.lookup(self.o)

        mutation_before = self.ctx.mutations.observation()
        if mutation_before['active']:
            return self._vfs_unavailable(batch, 'bridge-mutation-active')
        before, native = self.run_main(lambda: collect(initial=True))
        rows, stamps = vfsverify.hash_rows(native, budget, self.limit('vfsVerifyTimeoutSec'), capture)
        after, final = self.run_main(collect)
        vfsverify.recheck_files(rows, stamps)
        mutation_after = self.ctx.mutations.observation()
        snapshot = self.snapshot_evidence(
            {'before': dict(before, bridgeMutation=mutation_before),
             'after': dict(after, bridgeMutation=mutation_after)})
        snapshot['mappingRechecked'] = True
        if native != final:
            snapshot.update(state='diverged', reason='native-mapping-changed')
        if snapshot['state'] == 'diverged':
            for row in rows.values():
                row.update(status='snapshot-diverged', sha256=None)
        complete = all(row['status'] in ('verified', 'not-found') for row in rows.values())
        return batch.result(rows, profile=before['profile'], complete=complete, snapshot=snapshot)

    def vfsexport(self, body):
        folder = subtree(body.get('path', ''))
        out_dir = body.get('outDir') or os.path.join(self.run_main(lambda: self.o.basePath()), 'vfs-export')
        timeout = float(body.get('timeout') or self.timeout('vfsExport'))
        how = 'walk' if folder or body.get('legacyWalk') else 'virtualFileTree'
        diagnostics = {'errorCount': 0, 'errors': []}
        error_limit = self.limit()

        def by_tree():
            rows = []

            def visit(path, entry):
                if not entry.isDir():
                    rel = (path or '') + entry.name()
                    org = reported_origins(self.o, rel, diagnostics, error_limit) or []
                    # None and '' both serialize to the legacy empty CSV cell.
                    # Only FileInfo can distinguish unknown from a loose file.
                    rows.append((rel, org[0] if org else '', None, '|'.join(org)))
                return mobase.IFileTree.WalkReturn.CONTINUE

            self.o.virtualFileTree().walk(visit, chr(92))
            return self.o.profile().name(), rows

        walk = partial(walk_files, self.o, folder, diagnostics, error_limit)
        if how == 'walk':
            profile, rows = self.run_main(walk, timeout=timeout)
        else:
            try:
                profile, rows = self.run_main(by_tree, timeout=timeout)
            except Exception as exc:
                diagnostic_error(diagnostics, 'virtualFileTree', '.', exc, error_limit)
                how = 'walk (fallback)'
                self.note(i18n.t('vfs.fallback', error=exc))
                profile, rows = self.run_main(walk, timeout=timeout)

        os.makedirs(out_dir, exist_ok=True)
        suffix = '-' + hashlib.sha256(folder.encode('utf-8')).hexdigest()[:16] if folder else ''
        path = os.path.join(out_dir, 'vfs-%s%s.csv' % (profile, suffix))
        with open(path, 'w', encoding='utf-8', newline='') as fh:
            writer = csv.writer(fh, delimiter=';', lineterminator='\n')
            writer.writerow(('rel', 'winner', 'archive', 'providers'))
            writer.writerows(rows)
        if how == 'virtualFileTree':
            unknown, archived, coverage = len(rows), 0, 'unknown'
        else:
            unknown = sum(row[2] is None for row in rows)
            archived = sum(1 for row in rows if row[2])
            coverage = 'reported' if not unknown else 'unknown' if unknown == len(rows) else 'partial'
        return {'profile': profile, 'files': len(rows), 'how': how, 'path': folder or '.',
                'source': 'observed', 'archiveOriginCoverage': coverage,
                'archiveOriginsUnknown': unknown, 'archiveInventoryComplete': None,
                'fromArchive': archived,
                'contested': sum(1 for r in rows if '|' in r[3]),
                'complete': diagnostics['errorCount'] == 0,
                'partial': diagnostics['errorCount'] != 0,
                **diagnostics,
                'csv': path}


def walk_files(o, folder, diagnostics, error_limit):
    """Enumerate a subtree directly from MO2, including unmanaged and Overwrite files."""
    rows, queue, seen = [], [folder or '.'], set()
    while queue:
        d = queue.pop()
        if d.lower() in seen:
            continue
        seen.add(d.lower())
        at_root = (d == '.')
        try:
            for sub in directories(o, d):
                queue.append(sub if at_root else d + chr(92) + sub)
        except Exception as exc:
            diagnostic_error(diagnostics, 'directories', d, exc, error_limit)
        try:
            infos = o.findFileInfos(d, lambda fi: True)
        except Exception as exc:
            diagnostic_error(diagnostics, 'fileInfos', d, exc, error_limit)
            continue
        for fi in infos:
            org = list(fi.origins) if fi.origins else []
            base = os.path.basename(fi.filePath)
            rel = base if at_root else d + chr(92) + base
            archive = safe(lambda: fi.archive)
            rows.append((rel, org[0] if org else '', archive if isinstance(archive, str) else None,
                         '|'.join(org)))
    return o.profile().name(), rows
