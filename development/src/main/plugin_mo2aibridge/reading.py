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
import json
import hashlib
from threading import Lock

import mobase

from . import i18n, operations, vfsverify
from .base import Domain, one, safe
from .provenance import decode_provenance, provenance_status


def diagnostic_error(report, phase, path, error, limit):
    """Retain bounded evidence while counting every incomplete diagnostic step."""
    if report is None:
        return
    report['errorCount'] += 1
    if len(report['errors']) < max(0, limit):
        report['errors'].append({'phase': phase, 'path': str(path), 'error': str(error)})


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
        count = metadata.beginReadArray('installedFiles')
        try:
            if count != declared:
                return None, 'installed-files-invalid'
            rows = []
            for index in range(count):
                metadata.setArrayIndex(index)
                rows.append({'modId': metadata.value('modid'),
                             'fileId': metadata.value('fileid')})
        finally:
            metadata.endArray()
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


def _native_bool(read):
    value = safe(read)
    return value if isinstance(value, bool) else None


def _plugin_type(plugin_list, name, light_supported):
    # These are MO2's cached predicates. The light flag also depends on the managed game.
    master_flag = _native_bool(lambda: plugin_list.isMasterFlagged(name))
    light_flag = _native_bool(lambda: plugin_list.isLightFlagged(name))
    master_extension = _native_bool(lambda: plugin_list.hasMasterExtension(name))
    light_extension = _native_bool(lambda: plugin_list.hasLightExtension(name))
    master = bool(master_flag or master_extension)
    esl = bool(light_flag or light_extension)

    if master or light_extension:
        order_group = 'master'
    elif None in (master_flag, master_extension, light_extension):
        order_group = None
    else:
        order_group = 'regular'

    if light_supported is False:
        light_eligible = False
    elif esl:
        light_eligible = light_supported
    else:
        light_eligible = None if None in (light_flag, light_extension) else False

    return {'master': master, 'esl': esl, 'extension': os.path.splitext(name)[1].lower(),
            'mo2MasterFlagged': master_flag, 'mo2LightFlagged': light_flag,
            'mo2OrderGroup': order_group, 'mo2LightEligible': light_eligible}


def _mod_order_identity(ml):
    order = []
    for name in ml.allModsByProfilePriority():
        state = ml.state(name)
        order.append((name, bool(state & mobase.ModState.ACTIVE),
                      bool(state & mobase.ModState.ESSENTIAL), ml.priority(name)))
    return {'modCount': len(order), 'modOrderSha256': _row_digest(order)}


class Reader(Domain):

    def __init__(self, ctx, guard):
        super().__init__(ctx, guard)
        self._vfs_verification = Lock()

    def native_identity(self, name, include_order=False):
        """Observe native identity/order on Qt; this is not an external-writer revision."""
        profile, ml = self.o.profile(), self.o.modList()
        mod = ml.getMod(name)
        state = ml.state(name) if mod is not None else 0
        target = ({'path': safe(mod.absolutePath, ''),
                   'active': bool(state & mobase.ModState.ACTIVE),
                   'essential': bool(state & mobase.ModState.ESSENTIAL), 'priority': ml.priority(name),
                   'installationFile': safe(mod.installationFile),
                   'version': safe(lambda: mod.version().displayString()),
                   'nexusId': safe(mod.nexusId), 'gameName': safe(mod.gameName)}
                  if mod is not None else None)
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

    def mods(self, _=None):
        def f():
            ml = self.o.modList()
            out = []
            for name in ml.allModsByProfilePriority():
                st = ml.state(name)
                out.append({'mod': name,
                            'active': bool(st & mobase.ModState.ACTIVE),
                            'essential': bool(st & mobase.ModState.ESSENTIAL),
                            'priority': ml.priority(name)})
            return {'count': len(out), 'mods': out}
        return self.run_main(f)

    def profiles(self, _=None):
        def f():
            root = os.path.dirname(self.o.profile().absolutePath())
            names = sorted(x for x in os.listdir(root) if os.path.isdir(os.path.join(root, x)))
            return {'current': self.o.profile().name(), 'profiles': names, 'path': root}
        return self.run_main(f)

    def plugins(self, _=None):
        """Report MO2's live plugin list, activation, order and classification."""
        def f():
            pl = self.o.pluginList()
            game_plugins = safe(lambda: self.o.gameFeatures().gameFeature(mobase.GamePlugins))
            light_supported = _native_bool(lambda: game_plugins.lightPluginsAreSupported())
            out = []
            for n in pl.pluginNames():
                st = pl.state(n)
                out.append({'plugin': n,
                            'active': bool(st & mobase.PluginState.ACTIVE),
                            'priority': pl.priority(n),
                            'loadOrder': pl.loadOrder(n),
                            'origin': pl.origin(n),
                            'empty': pl.hasNoRecords(n),
                            'masters': list(pl.masters(n)),
                            **_plugin_type(pl, n, light_supported)})
            out.sort(key=lambda x: x['loadOrder'] if x['loadOrder'] >= 0 else 10 ** 6)
            return {'count': len(out), 'plugins': out}
        return self.run_main(f)

    # ================================================== card and analysis
    def mod(self, q, *, snapshot_order=False):
        """Everything MO2 knows about a mod. Three of these fields are not in meta.ini at all:
        isSeparator (otherwise deduced from a name suffix, that is, from a convention),
        categories (MO2 keeps its own categories separately) and ignoredVersion with endorsed
        (which updates the user has already dismissed).
        """
        name = one(q, 'name', '')
        if not name:
            raise ValueError(i18n.t('err.needName'))

        def f():
            before = self.native_identity(name)
            ml = self.o.modList()
            m = ml.getMod(name)
            if m is None:
                raise ValueError(i18n.t('err.noSuchMod', mod=name))
            st = ml.state(name)
            current = {'nexusId': safe(lambda: m.nexusId()),
                       'gameName': safe(lambda: m.gameName()),
                       'version': safe(lambda: m.version().displayString()),
                       'installationFile': safe(lambda: m.installationFile())}
            nid = current['nexusId'] if current['nexusId'] is not None else 0
            game = current['gameName'] or ''
            own_url = safe(m.url, '') or ''
            url = self.nexus_url(game, nid) or own_url
            try:
                raw, unavailable = m.pluginSetting('mo2aibridge', 'installProvenance', 'null'), False
            except Exception:
                raw, unavailable = None, True
            card = {'mod': name,
                    'displayName': safe(lambda: ml.displayName(name), name),
                    'path': safe(m.absolutePath, ''),
                    'active': bool(st & mobase.ModState.ACTIVE),
                    'essential': bool(st & mobase.ModState.ESSENTIAL),
                    'priority': ml.priority(name),
                    'isSeparator': safe(m.isSeparator, False),
                    'isForeign': safe(m.isForeign, False),
                    'isBackup': safe(m.isBackup, False),
                    'isOverwrite': safe(m.isOverwrite, False),
                    'nexusId': nid, 'url': url, 'urlFromMO2': own_url, 'gameName': game,
                    'version': current['version'] or '',
                    'newestVersion': safe(lambda: m.newestVersion().displayString(), ''),
                    'ignoredVersion': safe(lambda: m.ignoredVersion().displayString(), ''),
                    'installationFile': current['installationFile'] or '',
                    'categories': list(safe(m.categories, []) or []),
                    'primaryCategory': safe(m.primaryCategory, 0),
                    'notes': safe(m.notes, ''), 'comments': safe(m.comments, ''),
                    'endorsed': str(safe(m.endorsedState, '')),
                    'tracked': str(safe(m.trackedState, ''))}
            card['snapshot'] = self.snapshot_evidence(
                {'before': before, 'after': self.native_identity(name, snapshot_order)})
            return card, raw, current, unavailable
        card, raw, current, unavailable = self.run_main(f)
        # The Qt job only snapshots native getters. JSON parsing and bounded INI
        # evidence stay outside it, and neither can certify the archive or payload.
        card['installProvenance'], card['installProvenanceStatus'] = read_provenance(
            raw, current, card['path'], self.limit(), unavailable)
        return card

    def analyze(self, q):
        """A mod analysed in one call: the card, the files, the plugins and who contests what.

        Unlike a calculation over the mod list this is the real order of the active profile.
        conflicts=0 switches off the most expensive part - checking every file.
        """
        name = one(q, 'name', '')
        if not name:
            raise ValueError(i18n.t('err.needName'))
        want_conf = one(q, 'conflicts', '1') != '0'
        limit = int(one(q, 'limit', str(self.limit('analyzeLimit'))))
        diagnostics = {'errorCount': 0, 'errors': []}
        error_limit = self.limit()

        def f():
            before = self.native_identity(name, include_order=True)
            m = self.o.modList().getMod(name)
            if m is None:
                raise ValueError(i18n.t('err.noSuchMod', mod=name))
            root = m.absolutePath()
            files = []
            def inventory_error(exc):
                diagnostic_error(diagnostics, 'inventory', getattr(exc, 'filename', root),
                                 exc, error_limit)
            try:
                for dp, _dn, fs in os.walk(root, onerror=inventory_error):
                    rel_dir = os.path.relpath(dp, root)
                    if rel_dir == '.':
                        files.extend(x for x in fs if x.lower() != 'meta.ini')
                    else:
                        # os.walk yields basenames, so join the directory only once.
                        prefix = os.path.join(rel_dir, '')
                        files.extend(prefix + x for x in fs)
            except Exception as exc:
                inventory_error(exc)
            inventory_complete = diagnostics['errorCount'] == 0
            wins, loses = [], []
            won = contested = succeeded = 0
            if want_conf:
                for rel in files:
                    try:
                        org = list(self.o.getFileOrigins(rel))
                    except Exception as exc:
                        diagnostic_error(diagnostics, 'origins', rel, exc, error_limit)
                        continue
                    succeeded += 1
                    if len(org) < 2:
                        continue
                    contested += 1
                    winner = org[0] == name
                    won += winner
                    bucket = wins if winner else loses
                    if limit < 0 or len(bucket) < limit:
                        bucket.append({'file': rel, 'providers': org})
            # Negative limits retain Python slice semantics for all three lists.
            if limit < 0:
                wins, loses = wins[:limit], loses[:limit]
            after = self.native_identity(name, include_order=True)
            # Sorting wins on small lists and large samples.
            sample = (heapq.nsmallest(limit, files) if 0 <= limit <= len(files) // 64
                      else sorted(files)[:limit])
            return {'mod': name, 'path': root, 'files': len(files),
                    'snapshot': self.snapshot_evidence(
                        {'collectionBefore': before, 'collectionAfter': after}),
                    'plugins': [x for x in files if x.lower().endswith(('.esp', '.esm', '.esl'))],
                    'sample': sample,
                    'complete': diagnostics['errorCount'] == 0,
                    'partial': diagnostics['errorCount'] != 0,
                    'inventoryComplete': inventory_complete,
                    'errorCount': diagnostics['errorCount'], 'errors': diagnostics['errors'],
                    'conflicts': {'checked': want_conf, 'contested': contested,
                                  'complete': want_conf and diagnostics['errorCount'] == 0,
                                  'attempted': len(files) if want_conf else 0,
                                  'succeeded': succeeded,
                                  'failed': len(files) - succeeded if want_conf else 0,
                                  'winsCount': won, 'losesCount': contested - won,
                                  'wins': wins, 'loses': loses}}
        res = self.run_main(f, timeout=self.timeout('analyze'))
        # Keep card failures isolated, and assess provenance disk evidence off Qt. The
        # runner supports same-thread calls; separate jobs need identity comparison,
        # because neither their native observations nor the disk reads are a transaction.
        try:
            res['card'] = self.mod({'name': [name]}, snapshot_order=True)
        except Exception as exc:
            res['card'] = {'error': str(exc)}
            diagnostic_error(diagnostics, 'card', name, exc, error_limit)
            res.update(complete=False, partial=True, errorCount=diagnostics['errorCount'])
        observations = res['snapshot']['observations']
        card_observations = res['card'].get('snapshot', {}).get('observations', {})
        observations.update(cardBefore=card_observations.get('before'),
                            cardAfter=card_observations.get('after'))
        res['snapshot'] = self.snapshot_evidence(observations)
        return res

    # ================================================== the virtual Data
    def vfs(self, q):
        path = one(q, 'path', '.')
        filt = one(q, 'filter', '*')

        def f():
            return {'path': path, 'filter': filt,
                    'files': list(self.o.findFiles(path, filt))}
        return self.run_main(f)

    def origins(self, q):
        rel = one(q, 'path', '')
        # Preserve native priority, winner first.
        return self.run_main(lambda: {'path': rel, 'origins': list(self.o.getFileOrigins(rel))})

    def dirs(self, q):
        path = one(q, 'path', '.')
        return self.run_main(lambda: {'path': path, 'dirs': list(self.o.listDirectories(path))})

    def resolve(self, q):
        p = one(q, 'path', '')
        if not p:
            raise ValueError(i18n.t('err.needPath'))

        return self.run_main(lambda: {'path': p, 'real': self.o.resolvePath(p)})

    def _exact_target(self, name):
        mod = self.o.modList().getMod(name)
        observed = safe(lambda: mod.name()) if mod is not None else None
        exact = 1 if isinstance(observed, str) and observed != '' and observed == name else 0
        found = 1 if mod is not None else 0
        readable = 1 if isinstance(observed, str) else 0
        if not vfsverify.identity_allowed(found, exact, readable):
            raise ValueError(i18n.t('err.noSuchMod', mod=name))

    def analyze_paths(self, body):
        paths = vfsverify.requested_paths(body, self.limit('vfsVerifyPathLimit'))
        name = body.get('name')
        if not isinstance(name, str) or not name.strip():
            raise ValueError(i18n.t('err.needName'))
        distinct = tuple(dict.fromkeys(paths))
        epoch = self.ctx.mutations.observation()

        def collect():
            self.ctx.expected(body)
            self._exact_target(name)
            before = dict(self.native_identity(name, include_order=True), bridgeMutation=epoch)
            if before['target'] is None:
                raise ValueError(i18n.t('err.noSuchMod', mod=name))
            if epoch['active']:
                return before, {}
            return before, {p: safe(lambda: list(self.o.getFileOrigins(p))) for p in distinct}

        before = after = reason = None
        origins, members = {}, {}
        try:
            before, origins = self.run_main(collect)
            if epoch['active']:
                reason = 'bridge-mutation-active'
            else:
                root = before['target']['path']
                members = {path: vfsverify.loose_member(root, path) for path in distinct}
                after = self.run_main(lambda: self.native_identity(name, include_order=True))
                after['bridgeMutation'] = self.ctx.mutations.observation()
                if before != after:
                    reason = 'snapshot-diverged'
        except operations.JobPending:
            reason = 'native-sampling-timeout'
        snapshot = self.snapshot_evidence({'before': before, 'after': after})
        rows = {path: vfsverify.path_observation(path, name, origins.get(path), members.get(path), reason)
                for path in distinct}
        return {'mod': name, 'count': len(paths), 'snapshot': snapshot,
                'complete': all(row['status'] == 'ok' for row in rows.values()),
                'files': [rows[path] for path in paths]}

    def _vfs_profile_state(self):
        profile, pl = self.o.profile(), self.o.pluginList()
        plugins = [(name, bool(pl.state(name) & mobase.PluginState.ACTIVE),
                    pl.priority(name), pl.loadOrder(name))
                   for name in sorted(pl.pluginNames())]
        return {'serverBootId': self.ctx.boot_id, 'instanceId': self.ctx.instance_id,
                'profile': profile.name(), 'profilePath': os.path.normpath(profile.absolutePath()),
                **_mod_order_identity(self.o.modList()), 'pluginCount': len(plugins),
                'pluginOrderSha256': _row_digest(plugins)}

    def vfs_verify(self, body):
        paths = vfsverify.requested_paths(body, self.limit('vfsVerifyPathLimit'))
        if not self._vfs_verification.acquire(blocking=False):
            return self._vfs_unavailable(paths, 'verification-in-progress')
        try:
            return self._vfs_verify_owned(body, paths)
        except operations.JobPending:
            # A started Qt job contains only one native sample. Polling its job
            # would never complete the full batch or run the remaining checks.
            return self._vfs_unavailable(paths, 'native-sampling-timeout')
        finally:
            self._vfs_verification.release()

    def _vfs_unavailable(self, paths, reason):
        snapshot = self.snapshot_evidence({'before': None, 'after': None})
        snapshot.update(reason=reason, mappingRechecked=False)
        return {'profile': None, 'count': len(paths), 'complete': False, 'snapshot': snapshot,
                'files': [vfsverify.file_row(path, 'not-run') for path in paths]}

    def _vfs_verify_owned(self, body, paths):
        distinct = dict.fromkeys(paths)

        def collect():
            # Native profile state and all paths are read in one Qt turn.
            return self._vfs_profile_state(), vfsverify.native_rows(self.o, distinct)

        def collect_initial():
            self.ctx.expected(body)
            return collect()

        mutation_before = self.ctx.mutations.observation()
        if mutation_before['active']:
            return self._vfs_unavailable(paths, 'bridge-mutation-active')
        before, native = self.run_main(collect_initial)
        rows, stamps = vfsverify.hash_rows(native, self.limit('vfsVerifyByteLimit'),
                                          self.limit('vfsVerifyTimeoutSec'))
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
        return {'profile': before['profile'], 'count': len(paths), 'complete': complete,
                'snapshot': snapshot, 'files': [rows[path] for path in paths]}

    def vfsexport(self, body):
        """Export the whole virtual Data together with every provider of every file.

        The tree comes from MO2 itself (virtualFileTree). The breadth-first walk is kept as a
        fallback and is selected by legacyWalk: it only ever existed because
        listDirectories('') returns nothing and the root looked unreachable.
        """
        out_dir = body.get('outDir') or os.path.join(self.o.basePath(), 'vfs-export')
        timeout = float(body.get('timeout') or self.timeout('vfsExport'))
        how = 'walk' if body.get('legacyWalk') else 'virtualFileTree'
        diagnostics = {'errorCount': 0, 'errors': []}
        error_limit = self.limit()

        def by_tree():
            rows = []

            def visit(path, entry):
                if not entry.isDir():
                    rel = (path or '') + entry.name()
                    try:
                        org = list(self.o.getFileOrigins(rel))
                    except Exception as exc:
                        diagnostic_error(diagnostics, 'origins', rel, exc, error_limit)
                        org = []
                    rows.append((rel, org[0] if org else '', '', '|'.join(org)))
                return mobase.IFileTree.WalkReturn.CONTINUE

            self.o.virtualFileTree().walk(visit, chr(92))
            return self.o.profile().name(), rows

        walk = walk_factory(self.o, self.cfg.get('walkRoots') or [], diagnostics, error_limit)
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

        if not os.path.isdir(out_dir):
            os.makedirs(out_dir)
        path = os.path.join(out_dir, 'vfs-%s.csv' % profile)
        with open(path, 'w', encoding='utf-8', newline='') as fh:
            writer = csv.writer(fh, delimiter=';', lineterminator='\n')
            writer.writerow(('rel', 'winner', 'archive', 'providers'))
            writer.writerows(rows)
        return {'profile': profile, 'files': len(rows), 'how': how,
                'fromArchive': sum(1 for r in rows if r[2]),
                'contested': sum(1 for r in rows if '|' in r[3]),
                'complete': diagnostics['errorCount'] == 0,
                'partial': diagnostics['errorCount'] != 0,
                'errorCount': diagnostics['errorCount'], 'errors': diagnostics['errors'],
                'csv': path}


def walk_factory(o, roots, diagnostics=None, error_limit=200):
    """The fallback breadth-first walk: the root is assembled from the mods' own trees."""
    def walk():
        ml = o.modList()
        seen_roots = set(x.lower() for x in roots)
        for name in ml.allModsByProfilePriority():
            if not (ml.state(name) & mobase.ModState.ACTIVE):
                continue
            try:
                for entry in ml.getMod(name).fileTree():
                    if entry.isDir():
                        seen_roots.add(entry.name().lower())
            except Exception as exc:
                diagnostic_error(diagnostics, 'modTree', name, exc, error_limit)
        rows, queue, seen = [], ['.'] + sorted(seen_roots), set()
        while queue:
            d = queue.pop()
            if d.lower() in seen:
                continue
            seen.add(d.lower())
            at_root = (d == '.')
            try:
                for sub in o.listDirectories(d):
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
                rows.append((rel, org[0] if org else '', fi.archive or '', '|'.join(org)))
        return o.profile().name(), rows
    return walk
