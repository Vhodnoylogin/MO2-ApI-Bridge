# -*- coding: utf-8 -*-
"""The mod list: enable, disable, refresh, and the irreversible three - priority, name,
removal.

The irreversible three require the key from the documentation in the request body. Without
it a route does nothing and returns an explanation and the path to API.md. The value can
only be learned by reading the section about the consequences. The busy lock is checked
before the irreversible one.
"""
import io
import os

import mobase

from . import i18n, modremoval, nativeui
from .base import Domain, flag, folder_name, path_key, safe
from .reading import require_mod


def _modlist_states(root, *, foreign=False):
    """Read explicit state in file order. A foreign marker can still name a removed mod."""
    markers = ('+', '-', '*') if foreign else ('+', '-')
    with io.open(os.path.join(root, 'modlist.txt'), encoding='utf-8-sig') as stream:
        for line in stream:
            if line[:1] in markers:
                yield line.rstrip('\r\n')[1:], None if line[0] == '*' else line[0] == '+'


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

    def _modlist_persisted(self, setup, *, absent=None):
        ml = self.o.modList()
        expected = [(name, active) for name, active in setup[1]
                    if not ml.getMod(name).isForeign()]
        names = {name for name, _active in expected}
        saved = []
        for name, active in _modlist_states(setup[0], foreign=absent is not None):
            if name == absent:
                return False
            if name in names:
                saved.append((name, active))
        saved.reverse()
        return saved == expected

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
                result.update(card=modremoval.removal_card(self, targets[names[0]], ml),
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
            modremoval.assess_removal_card(result['card'], self.limit())
            result['reversal'] = modremoval.removal_reversal(result['card'], not recycle)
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
            if self.ctx.on_qt_thread():
                raise RuntimeError('Refresh requires a worker thread')
            status = self.refresh_tracker.cycle(self.ctx, prepare, lambda: result.update(refreshRequested=True),
                                                self.timeout('pluginOrderRefresh'))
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
        request = modremoval.ModRemoval(self, body)
        return self.change('remove', request.run, prepare=request.prepare, on_main=False)
