# -*- coding: utf-8 -*-
"""The mod list: enable, disable, refresh, and the irreversible three - priority, name,
removal.

The irreversible three require the key from the documentation in the request body. Without
it a route does nothing and returns an explanation and the path to API.md. The value can
only be learned by reading the section about the consequences. The busy lock is checked
before the irreversible one.
"""
import io
import base64
import json
import os

import mobase

from . import i18n, nativeui, winapi
from .base import Domain, flag, folder_name, path_key, safe
from .archives import copy_selection, in_downloads, selection_mappings, valid_digest
from .reading import mod_card_fields, mod_receipt, mod_target, read_provenance, require_mod
from .vfsverify import file_stamp, redirected


def _modlist_states(root):
    """Read MO2's explicit active/inactive rows in file order."""
    with io.open(os.path.join(root, 'modlist.txt'), encoding='utf-8-sig') as stream:
        for line in stream:
            if line[:1] in ('+', '-'):
                yield line.rstrip('\r\n')[1:], line[0] == '+'


def _saved_states(root, names):
    """Read the profile once. A duplicate row is ambiguous even if the bits match."""
    result = {}
    for name, active in _modlist_states(root):
        if name in names:
            result[name] = None if name in result else active
    return result


def _read_mod_active(mod_list, name):
    state = mod_list.state(name)
    if state & mobase.ModState.EXISTS and not state & mobase.ModState.ESSENTIAL:
        return bool(state & mobase.ModState.ACTIVE)
    return None


def _archive_identity(path, downloads):
    """A stale or redirected installationFile must not select another file for recycling."""
    if not in_downloads(path, downloads):
        raise ValueError(i18n.t('err.removeArchive'))
    info = os.lstat(path)
    if redirected(info) or not os.path.isfile(path):
        raise ValueError(i18n.t('err.removeArchive'))
    return file_stamp(info)


def receipt_evidence(raw):
    """Detach native receipt values into lossless JSON evidence before removal."""
    if raw is None or isinstance(raw, str):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        native_type = 'bytearray' if isinstance(raw, bytearray) else 'bytes'
    else:
        try:
            from PyQt6.QtCore import QByteArray
        except ImportError:
            QByteArray = None
        if QByteArray is None or not isinstance(raw, QByteArray):
            # Never stringify a foreign native wrapper or silently discard its value.
            raise ValueError(i18n.t('err.receiptEncoding'))
        native_type, raw = 'QByteArray', bytes(raw)
    return {'nativeType': native_type, 'encoding': 'base64',
            'data': base64.b64encode(raw).decode('ascii')}


def removal_reversal(card, archive_kept=True):
    """Describe retained evidence; a historical selection is never a payload backup."""
    evidence = {'complete': False, 'scope': 'historical-installation',
                'archiveOnlyUndoRestoresSelection': False,
                'archiveHashVerified': False, 'payloadHashesVerified': False,
                'diskAtomic': False,
                'nativeReinstall': None, 'reasons': []}
    record = card.get('installProvenance')
    if not archive_kept or not card.get('archivePath'):
        evidence['reasons'].append('archive-unavailable')
    if card.get('installProvenanceStatus', {}).get('state') != 'metadata-match':
        evidence['reasons'].append('historical-metadata-not-current')
    try:
        if (not isinstance(record, dict) or type(record.get('schemaVersion')) is not int
                or record['schemaVersion'] != 1):
            raise ValueError()
        digest = record.get('archiveSha256')
        if not valid_digest(digest):
            raise ValueError()
        rows = record.get('files')
        if not isinstance(rows, list) or not rows:
            raise ValueError()
        files = selection_mappings([{'source': row['source'], 'destination': row['destination']}
                                    for row in rows])
        selection = copy_selection(record.get('selection'))
        fomod = record.get('fomod')
        if not isinstance(fomod, list) or (fomod and not selection):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        evidence['reasons'].append('explicit-selection-inputs-incomplete')
    if not evidence['reasons']:
        evidence['nativeReinstall'] = {
            'route': '/install',
            'body': {'archive': card['archivePath'], 'name': card['mod'], 'native': True,
                     'archiveSha256': digest.lower(), 'files': files, 'selection': selection},
            'scope': 'recorded-selection', 'requiresRevalidation': True,
            'restoresCurrentPayload': False}
    # Reinstallation does not restore later payload edits, profile state or every metadata field.
    return evidence


class ModOps(Domain):

    def __init__(self, ctx, guard, refresh, plugin_snapshot):
        super().__init__(ctx, guard)
        self.remove_native = nativeui.remove
        self.refresh_tracker = refresh
        self.plugin_snapshot = plugin_snapshot

    def _setup(self):
        ml = self.o.modList()
        return (os.path.realpath(self.o.profile().absolutePath()),
                [(name, bool(ml.state(name) & mobase.ModState.ACTIVE))
                 for name in ml.allModsByProfilePriority()])

    def _modlist_persisted(self, setup):
        ml = self.o.modList()
        expected = [(name, active) for name, active in setup[1]
                    if not ml.getMod(name).isForeign()]
        names = {name for name, _active in expected}
        saved = [(name, active) for name, active in _modlist_states(setup[0]) if name in names]
        return list(reversed(saved)) == expected

    def _profile_identity(self):
        profile = self.o.profile()
        return profile.name(), path_key(profile.absolutePath())

    def _toggle_inputs(self, body):
        batch = 'mods' in body
        names = body.get('mods') if batch else [body.get('mod')]
        expected = body.get('expectedStates')

        if (not isinstance(names, list) or not names or (batch and len(names) > self.limit())
                or any(not isinstance(n, str) or not n.strip() for n in names)
                or body.get('active') is None):
            raise ValueError(i18n.t('err.needMod'))
        if (batch and 'mod' in body) or len({n.casefold() for n in names}) != len(names):
            raise ValueError('Use mod or a list of distinct mods')
        if 'expectedStates' in body and (not isinstance(expected, dict)
                or expected.keys() != set(names) or any(type(v) is not bool for v in expected.values())):
            raise ValueError('Expected a boolean state for each target mod')
        want = flag(body, 'active')

        return names, want, expected

    def preview(self, body, reader):
        from .inspection import affected_plugins, plugin_index, plugin_sample

        remove = body.get('action') == 'remove'
        if remove:
            if 'active' in body or 'mods' in body or 'expectedStates' in body:
                raise ValueError('Removal requires one mod and no active state')
            recycle = flag(body, 'withArchive')
            names, want, expected = [folder_name(body.get('mod'))], False, None
        elif body.get('action', 'toggle') == 'toggle' and 'withArchive' not in body:
            names, want, expected = self._toggle_inputs(body)
        else:
            raise ValueError('Expected toggle or remove')
        batch = reader._batch(body) if 'paths' in body else None

        def sample():
            ml = self.o.modList()
            targets = {n: require_mod(ml, n, exact=True) for n in names}
            states = {n: ml.state(n) for n in names}
            before = {n: bool(v & mobase.ModState.ACTIVE) for n, v in states.items()}
            result = dict(before=before, requestedActive=want, applied=False,
                          essential=[n for n, v in states.items() if v & mobase.ModState.ESSENTIAL],
                          changedTargets=[n for n in names if remove or before[n] != want],
                          blocked=self.guard.refusal('op.remove' if remove else 'op.toggle'))
            if expected is not None and expected != before:
                result['reason'] = 'modStateChanged'
            if remove:
                result.update(card=self.removal_card(targets[names[0]], ml),
                              pluginsSaved=self.plugin_snapshot()['persisted'],
                              modlistSaved=self._modlist_persisted(self._setup()))
            disabled = {n for n in names if before[n] and not want}
            files = batch.origins(self.o) if batch else None
            impact = plugin_sample(reader, disabled, files) if disabled else None
            return result, disabled, impact, files

        profile, (result, disabled, impact, files) = self.ctx.observe(body, sample)
        if impact:
            plugins, providers = impact
            result['impact'] = affected_plugins(plugin_index(plugins), disabled, providers)
        if batch:
            for row in files.values():
                origins = row['origins']
                row['remainingOrigins'] = (None if origins is None or want else
                                           [n for n in origins if n not in disabled])
            result.update(batch.result(files))
        if remove:
            self.assess_removal_card(result['card'])
            result['reversal'] = removal_reversal(result['card'], not recycle)
        return dict(result, profile=profile, activationUncertain=want and bool(result['changedTargets']))

    def toggle(self, body):
        batch = 'mods' in body
        names = want = expected = None

        def prepare():
            nonlocal names, want, expected
            names, want, expected = self._toggle_inputs(body)

        def work():
            self.ctx.expected(body)
            profile = self._profile_identity()
            profile_name, root = profile
            ml = self.o.modList()
            initial, canonical = {}, {}
            for name in names:
                target = ml.getMod(name)
                canonical[name] = target.name() if target is not None else None
                if canonical[name] is None or (batch and canonical[name] != name):
                    raise ValueError(i18n.t('err.noSuchMod', mod=name))
                state = ml.state(name)
                if not state & mobase.ModState.EXISTS:
                    raise ValueError(i18n.t('err.noSuchMod', mod=name))
                if state & mobase.ModState.ESSENTIAL:
                    return dict(applied=False, mod=name, requestedActive=want, active=None,
                                was=None, changed=False, nativeAccepted=None, persisted=None,
                                persistedActive=None, profileStillCurrent=True, profile=profile_name,
                                undo=None, reason='modNotToggleable',
                                error=i18n.t('err.modNotToggleable', mod=name))
                initial[name] = bool(state & mobase.ModState.ACTIVE)
            if expected is not None and expected != initial:
                return dict(applied=False, reason='modStateChanged', before=initial, profile=profile_name)
            changes = [n for n in names if initial[n] != want]
            accepted = native_error = count = None
            before = safe(self.plugin_snapshot) if batch and changes else None
            if changes:
                if self._profile_identity() != profile:
                    raise ValueError('Profile changed before toggle')
                try:
                    answer = ml.setActive(changes if batch else changes[0], want)
                    if batch and type(answer) is int:
                        count = answer
                        accepted = count == len(changes)
                    elif not batch and type(answer) is bool:
                        accepted = answer
                except Exception as exc:
                    native_error = str(exc)
            current = safe(self._profile_identity) == profile
            states, after = initial, None
            if changes and current:
                states = {n: safe(lambda: _read_mod_active(ml, n)) for n in names}
                if batch and before is not None:
                    after = safe(self.plugin_snapshot)
                current = safe(self._profile_identity) == profile
            saved = safe(lambda: _saved_states(root, set(canonical.values())), {}) if current else {}
            rows, changed = [], []
            for name, was in initial.items():
                active = states[name] if current else None
                persisted = saved.get(canonical[name])
                if active is not None and active != was:
                    changed.append(name)
                rows.append(dict(mod=name, active=active, was=was,
                                 changed=None if active is None else active != was,
                                 persisted=None if persisted is None else persisted == want,
                                 persistedActive=persisted))

            observed = all(row['active'] is not None for row in rows)
            applied = (not changes or accepted is True) and all(r['active'] == want for r in rows)
            undo = None
            if changed or (not batch and applied):
                inverse = (dict(mods=changed, active=not want, expectedStates=dict.fromkeys(changed, want))
                           if batch else dict(mod=names[0], active=initial[names[0]]))
                if changed:
                    inverse.update(expectedProfile=profile_name, expectedInstance=self.ctx.instance_id)
                undo = dict(route='/toggle', body=inverse)
            result = dict(applied=applied, requestedActive=want, nativeAccepted=accepted,
                          profileStillCurrent=current, profile=profile_name, undo=undo)
            if batch:
                result.update(mods=rows, nativeCount=count, atomic=False,
                              changed=changed, pluginEffects=None)
                if current and after is not None:
                    result['pluginEffects'] = self._plugin_effects(before, after)
            else:
                result.update(rows[0])
            if not applied:
                reason = ('nativeToggleRefused' if accepted is False else
                          'nativeToggleMismatch' if accepted is True and observed else
                          'nativeToggleUnconfirmed')
                result.update(failed=True, reason=reason, partial=bool(changed) if observed else None,
                              error=i18n.t('err.modActivationUnconfirmed', mod=', '.join(names)),
                              reconciliationRequired=bool(changed) or not observed
                              or any(r['persistedActive'] != r['was'] for r in rows))
                if native_error is not None:
                    result['nativeError'] = native_error
            return result
        return self.change('toggle', work, prepare=prepare)

    @staticmethod
    def _plugin_effects(before, after):
        a, b = before['states'], after['states']
        return dict(changes=[dict(plugin=n, before=a.get(n), after=b.get(n))
                             for n in sorted(a.keys() | b.keys()) if a.get(n) != b.get(n)],
                    orderChanged=before['order'] != after['order'],
                    filesBefore=before['files'], filesAfter=after['files'],
                    persistedBefore=before['persisted'], persistedAfter=after['persisted'])

    def _refresh_cycle(self, prepare, state, marker, error, timeout):
        """Arm on Qt before refreshing, wait off Qt and always detach the observer."""
        wait = None

        def begin():
            nonlocal wait
            stop = prepare()
            if stop:
                return stop
            wait = self.refresh_tracker.watch(self.o, error)
            if marker:
                state[marker] = True
            self.o.refresh(True)

        try:
            stop = self.run_main(begin)
            if stop:
                return stop
            if not wait['event'].wait(self.timeout(timeout)):
                return 'timeout'
            return 'observed' if wait['complete'] else 'cancelled'
        finally:
            if wait is not None:
                self.refresh_tracker.release(wait)

    def refresh(self, body=None):
        result = dict(refreshRequested=False, refreshed=False, applied=False)

        def prepare():
            stop = self.busy_refusal('refresh')
            if stop:
                return stop
            self.ctx.expected(body or {})
            result['profile'], result['profilePath'] = self._profile_identity()
            # With immediateIfPossible, MO2 calls back synchronously only when
            # idle. A deferred callback belongs to another refresh. Do not join it.
            idle = []
            callback = getattr(self.o, 'onNextRefresh', None)
            if not callable(callback):
                return dict(result, refreshCompletion='unavailable', reason='refreshUnavailable')
            callback(lambda: idle.append(True), True)
            if not idle:
                return dict(result, refreshCompletion='in-progress', reason='refreshInProgress')

        def work():
            runner = self.ctx.runner
            if callable(getattr(runner, 'thread', None)):
                from PyQt6.QtCore import QThread
                if QThread.currentThread() == runner.thread():
                    raise RuntimeError('Refresh requires a worker thread')
            status = self._refresh_cycle(prepare, result, 'refreshRequested',
                                         'err.orderCapability', 'pluginOrderRefresh')
            if isinstance(status, dict):
                return status
            if status == 'observed':
                if self.run_main(self._profile_identity) == (result['profile'], result['profilePath']):
                    return dict(result, applied=True, refreshed=True, refreshCompletion=status)
                status = 'profile-changed'
            return dict(result, failed=True, refreshCompletion=status, reconciliationRequired=True)
        return self.change('refresh', work, on_main=False)

    # ================================================== irreversible
    def mods_priority(self, body):
        def prepare():
            if not isinstance(mod, str) or not mod or prio is None:
                raise ValueError(i18n.t('err.needMod'))
            if type(prio) not in (str, int):
                raise ValueError('Expected an integer priority')

        mod, prio = body.get('mod'), body.get('priority')

        def f():
            self.ctx.expected(body)
            ml = self.o.modList()
            require_mod(ml, mod)
            was = ml.priority(mod)
            if 'expectedOrder' in body and body['expectedOrder'] != list(ml.allModsByProfilePriority()):
                raise ValueError('Mod order changed')
            stop = self.danger(body, 'priority')
            if stop:
                stop.update({'mod': mod, 'from': was, 'to': int(prio)})
                return stop
            requested = int(prio)
            profile = self._profile_identity()
            # ModList::setPriority can report true for fixed or clamped priorities.
            ok = was == requested or ml.setPriority(mod, requested)
            if self._profile_identity() == profile and ml.priority(mod) != was:
                self.o.refresh(True)
            same = self._profile_identity() == profile
            now = ml.priority(mod) if same else None
            result = {'applied': bool(ok) and same and now == requested, 'mod': mod,
                      'from': was, 'to': now, 'requestedPriority': requested}
            if not result['applied']:
                result.update(reason='priorityMismatch' if same else 'profileChanged',
                              reconciliationRequired=not same or now != was)
            if same and now != was:
                result['undo'] = {'route': '/mods/priority', 'body': {
                    'mod': mod, 'priority': was, 'expectedOrder': list(ml.allModsByProfilePriority()),
                    'expectedProfile': self.o.profile().name(), 'expectedInstance': self.ctx.instance_id}}
            return result
        return self.change('priority', f, prepare=prepare)

    def mods_rename(self, body):
        mod, new = body.get('mod'), body.get('newName')

        def prepare():
            if not isinstance(mod, str) or not mod or not new:
                raise ValueError(i18n.t('err.needMod'))
            folder_name(new)

        def f():
            self.ctx.expected(body)
            ml = self.o.modList()
            m = require_mod(ml, mod)
            was_path = safe(m.absolutePath, '')
            nid = safe(m.nexusId, 0)
            # First "does the mod exist", then "is the key there" - as with priority and
            # removal: a mod that does not exist cannot be renamed, and a "no key" refusal
            # on it would be misleading. The refusal carries what would have been done:
            # from where, and which mod.
            stop = self.danger(body, 'rename')
            if stop:
                stop.update({'mod': mod, 'newName': new, 'fromPath': was_path, 'nexusId': nid})
                return stop
            res = ml.renameMod(m, new)
            self.o.refresh(True)
            got = ml.getMod(new)
            # The folder name is how a mod is identified from outside, so nexusId goes back
            # along with the paths: by it the mod is recognisable even once the name is gone.
            applied = bool(res) and got is not None and safe(got.name) == new
            return {'applied': applied, 'mod': mod, 'newName': new,
                    'fromPath': was_path,
                    'toPath': safe(got.absolutePath, '') if got else '',
                    'nexusId': nid,
                    'undo': {'route': '/mods/rename',
                             'body': {'mod': new, 'newName': mod}} if applied else None}
        return self.change('rename', f, prepare=prepare)

    def mods_remove(self, body):
        mod = body.get('mod')

        def prepare():
            if not isinstance(mod, str) or not mod:
                raise ValueError(i18n.t('err.needMod'))
            state['withArchive'] = flag(body, 'withArchive')

        def inspect():
            self.ctx.expected(body)
            stop = self.busy_refusal('remove')
            if stop:
                return stop
            ml = self.o.modList()
            m = require_mod(ml, mod)
            # The card is taken BEFORE the removal and returned whole: afterwards there is
            # nobody left to ask, and bringing the mod back needs everything - which archive
            # it was built from, which version, where it stood and whether it was enabled.
            card = self.removal_card(m, ml)
            stop = self.danger(body, 'remove')
            if stop:
                stop.update({'mod': mod, 'card': card, 'withArchive': state['withArchive']})
                return stop
            if state['withArchive'] and card.get('archivePath'):
                state['archive'] = _archive_identity(card['archivePath'], self.o.downloadsPath())
            plugins = self.plugin_snapshot()
            state.update(card=card, setup=self._setup(),
                         plugins={'order': plugins['order'], 'states': plugins['states']},
                         origins={name: self.o.pluginList().origin(name) for name in plugins['order']})
            return None

        state = {'touched': False, 'preservationStarted': False, 'phase': 'inspect'}

        def check(*, own_confirmation=False):
            self.ctx.expected(body)
            if self._setup() != state['setup']:
                raise RuntimeError(i18n.t('err.removeState'))
            plugins = self.plugin_snapshot()
            if {'order': plugins['order'], 'states': plugins['states']} != state['plugins']:
                raise RuntimeError(i18n.t('err.removeState'))
            if not plugins['persisted'] or not self._modlist_persisted(state['setup']):
                raise RuntimeError(i18n.t('err.removePending'))
            stop = self.guard.refusal('op.remove')
            if stop:
                running = stop.get('running') or {}
                # Only nativeui's already validated exact confirmation may account
                # for this window lock. Launch callbacks/process evidence still holds.
                window_only = (running.get('windowLocked') is True
                    and running.get('app', False) is None
                    and running.get('pids') == [] and running.get('mo2Run') == []
                    and running.get('viaMO2') is False and running.get('isGame') is False
                    and running.get('heldByUnknown') is True)
                if not own_confirmation or not window_only:
                    raise RuntimeError(i18n.t('err.removeState'))

        def refresh(before):
            def preflight():
                if before:
                    check()
                    winapi.check_file_replaceable(os.path.join(state['setup'][0], 'modlist.txt'))
                else:
                    self.ctx.expected(body)
                    if (os.path.realpath(self.o.profile().absolutePath()) != state['setup'][0]
                            or self.guard.refusal('op.refresh')):
                        raise RuntimeError(i18n.t('err.removeState'))

            marker = 'preservationStarted' if before else None
            if self._refresh_cycle(preflight, state, marker, 'err.removeRefresh', 'modRemoveRefresh') != 'observed':
                raise RuntimeError(i18n.t('err.removeRefresh'))

        def work():
            if self.ctx.runner is not None:
                from PyQt6.QtCore import QThread
                if QThread.currentThread() == self.ctx.runner.thread():
                    raise RuntimeError(i18n.t('err.removeThread'))
            stop = self.run_main(inspect)
            card = stop.get('card') if stop else state['card']
            if card is not None:
                self.assess_removal_card(card)
            if stop:
                if card is not None:
                    stop['reversal'] = removal_reversal(card)
                return stop
            out = {'applied': False, 'mod': mod, 'path': card['path'], 'card': card,
                   'archiveKept': True, 'archiveRecycled': False,
                   'setupBefore': {'profile': state['setup'][0], 'mods': state['setup'][1]},
                   'pluginsBefore': state['plugins'],
                   'removalComplete': False, 'undo': None,
                   'reversal': removal_reversal(card)}
            expected = [(name, active) for name, active in state['setup'][1] if name != mod]
            try:
                state['phase'] = 'preserve'
                # Native removeRows cancels the pending writer and reloads modlist.txt.
                # Save unrelated owner edits while indexes are still valid, then revalidate.
                refresh(before=True)
                state['phase'] = 'native-remove'
                def remove():
                    check()
                    receipt = self.remove_native(self.o, mod, card['path'],
                        timeout=self.timeout('modRemoveConfirm'),
                        poll_ms=int(self.cfg.get('modRemovalPollMs')),
                        before_confirm=lambda: check(own_confirmation=True))
                    state['touched'] = bool(receipt.get('invoked'))
                    return receipt
                out['nativeRemoval'] = self.run_main(remove)
                state['phase'] = 'refresh'
                refresh(before=False)
                state['phase'] = 'readback'
                def verify():
                    self.ctx.expected(body)
                    profile, mods = self._setup()
                    plugins = self.plugin_snapshot()
                    others = [name for name in state['plugins']['order'] if state['origins'][name] != mod]
                    retained = set(others)
                    plugins_preserved = ([name for name in plugins['order'] if name in retained] == others
                        and all(plugins['states'].get(name) == state['plugins']['states'][name]
                                for name in others)
                        and set(plugins['order']) <= set(state['plugins']['order']))
                    with io.open(os.path.join(profile, 'modlist.txt'), encoding='utf-8-sig') as stream:
                        saved = [line.rstrip('\r\n')[1:] for line in stream if line[:1] in ('+', '-', '*')]
                    out.update(modelRemoved=self.o.modList().getMod(mod) is None,
                               filesystemRemoved=not os.path.lexists(card['path']),
                               profilePersisted=mod not in saved,
                               otherModsPreserved=profile == state['setup'][0] and mods == expected,
                               otherPluginsPreserved=plugins_preserved)
                    return (out['nativeRemoval'].get('removed') is True and
                            all(out[key] for key in ('modelRemoved', 'filesystemRemoved',
                                                   'profilePersisted', 'otherModsPreserved',
                                                   'otherPluginsPreserved')))
                if not self.run_main(verify):
                    raise RuntimeError(i18n.t('err.removeFailed', mod=mod))
                out.update(applied=True, removalComplete=True)
            except Exception as exc:
                receipt = getattr(exc, 'receipt', None)
                if receipt is not None:
                    out['nativeRemoval'] = receipt
                    state['touched'] = state['touched'] or bool(receipt.get('invoked'))
                error = (i18n.t('err.nativeRemove', reason=exc.code)
                         if isinstance(exc, nativeui.NativeRemovalError) else str(exc))
                out.update(failed=True, partial=state['touched'] or state['preservationStarted'],
                           preservationStarted=state['preservationStarted'], reason='removal',
                           phase=state['phase'], error=error, reconciliationRequired=True)
                return out
            if state['withArchive'] and card.get('archivePath'):
                # The archive is the one thing the bridge deletes itself, so only to the
                # Recycle Bin.
                def recycle_archive():
                    self.ctx.expected(body)
                    profile, mods = self._setup()
                    if (profile != state['setup'][0] or mods != expected
                            or self.guard.refusal('op.remove')):
                        raise RuntimeError(i18n.t('err.removeState'))
                    path = card['archivePath']
                    if _archive_identity(path, self.o.downloadsPath()) != state['archive']:
                        raise RuntimeError(i18n.t('err.removeArchive'))
                    if not winapi.recycle(path):
                        raise RuntimeError(i18n.t('err.removeArchive'))
                    return True
                try:
                    out['archiveRecycled'] = self.run_main(recycle_archive)
                except Exception as exc:
                    out.update(applied=False, failed=True, partial=True, reason='removal',
                               phase='archive', error=str(exc), reconciliationRequired=True)
                out['archiveKept'] = not out['archiveRecycled']
            out['reversal'] = removal_reversal(card, out['archiveKept'])
            out['undo'] = out['reversal']['nativeReinstall']
            return out
        return self.change('remove', work, prepare=prepare, on_main=False)

    def removal_card(self, m, ml):
        """Snapshot native reversal evidence before removal, on the main thread."""
        name = m.name()
        card = mod_card_fields(name, m, mod_target(ml, name, m), self.nexus_url)
        arc = card['installationFile']
        arc_path = ''
        if arc:
            cand = os.path.join(safe(self.o.downloadsPath, '') or '', arc)
            arc_path = cand if os.path.isfile(cand) else ''
        raw, available = mod_receipt(m)
        # Removal historically reports MO2 comments as notes. Keep that contract.
        return dict(card, notes=safe(m.comments, '') or '', archivePath=arc_path,
                    archiveOnDisk=bool(arc_path), installProvenanceRaw=receipt_evidence(raw),
                    installProvenanceSettingAvailable=available)

    def assess_removal_card(self, card):
        """Decode receipts and read bounded disk evidence off Qt, before deleting anything."""
        card['files'] = safe(lambda: sum(len(fs) for _, _, fs in os.walk(card['path'])), -1)
        current = {key: card[key] for key in ('nexusId', 'gameName', 'version', 'installationFile')}
        raw = card['installProvenanceRaw']
        if isinstance(raw, dict):
            raw = base64.b64decode(raw['data'])
        card['installProvenance'], card['installProvenanceStatus'] = read_provenance(
            raw, current, card['path'], self.limit(),
            unavailable=not card['installProvenanceSettingAvailable'])
        # Prove the complete pre-delete evidence survives the actual wire encoding.
        # In particular, a foreign native value must never leave deletion successful
        # but its operation result impossible to return or poll.
        try:
            json.dumps(card, ensure_ascii=False, allow_nan=False).encode('utf-8')
        except (TypeError, ValueError, OverflowError):
            raise ValueError(i18n.t('err.receiptEncoding')) from None
