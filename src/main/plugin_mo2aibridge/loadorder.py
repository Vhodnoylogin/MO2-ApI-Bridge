# -*- coding: utf-8 -*-
"""Plugin order: states and load order, and writing plugins.txt by hand.

Both routes can preview: without apply they change nothing and work even while MO2 is busy.
With apply they are ordinary writes, behind every lock.
"""
import os
import hashlib
import locale
import tempfile
import threading
from collections import defaultdict
from graphlib import CycleError, TopologicalSorter


from . import i18n, winapi
from .base import Domain, flag, safe, stamp


def plugin_state_step_allowed(enabling, masters_ready, dependents_inactive):
    return masters_ready if enabling else dependents_inactive


def plugin_state_inverse_allowed(same_profile, same_postimage, native_round_trip, saved_round_trip):
    return same_profile and same_postimage and native_round_trip and saved_round_trip


def plugin_activation(plugins, name):
    import mobase
    state = plugins.state(name)
    return None if state == mobase.PluginState.MISSING else bool(state & mobase.PluginState.ACTIVE)


def new_master_conflicts(names, active_before, active_after, masters):
    """Find the observed required-master edges broken by the projected change."""
    conflicts = []
    for dependent, required in masters.items():
        if dependent not in active_after:
            continue
        for master in required:
            key = master.casefold()
            if key not in active_after and (dependent not in active_before or key in active_before):
                conflicts.append({'plugin': names[dependent], 'master': names.get(key, master),
                                  'reason': 'inactiveMaster' if key in names else 'missingMaster'})
    return conflicts


def plugin_activation_snapshot(plugins, known, observed):
    """Read an unambiguous activation sample, reusing already sampled rows."""
    names = {name.casefold(): name for name in known}
    if len(names) != len(known):
        return None
    states = {key: observed[name] if name in observed else safe(lambda: plugin_activation(plugins, name))
              for key, name in names.items()}
    if None in states.values():
        return None
    return names, states


def plugin_masters(plugins, names, candidates):
    masters = {}
    for key in sorted(candidates):
        required = safe(lambda: list(plugins.masters(names[key])))
        if required is None or any(not isinstance(name, str) or not name for name in required):
            return None
        unique = {name.casefold(): name for name in required}
        masters[key] = [unique[master] for master in sorted(unique)]
    return masters


def projected_active(active, wanted):
    result = active.copy()
    for name, enabled in wanted.items():
        if enabled:
            result.add(name.casefold())
        else:
            result.discard(name.casefold())
    return result


def sampled_active(plugins, names, observed):
    """Return a complete active set when possible, and keep confirmed observations."""
    if safe(lambda: set(plugins.pluginNames())) != set(names.values()):
        return None, observed
    states = {name: observed[name] if name in observed else safe(lambda: plugin_activation(plugins, name))
              for name in names.values()}
    active = None if None in states.values() else {key for key, name in names.items() if states[name]}
    return active, states


def native_peer_changes(initial, observed, targets):
    """Report observed collateral changes even if another row could not be read."""
    return {name: {'before': not state, 'after': state}
            for name, state in sorted(observed.items())
            if name not in targets and state is not None and state != (name.casefold() in initial)}


def reverse_conflicts(names, masters, restore, *views):
    return any(new_master_conflicts(names, active, projected_active(active, restore), masters)
               for active in views)


def cascade_dependents(disabled, masters, memory_active, disk_active):
    """Expand only required links that were satisfied in at least one view."""
    dependents = defaultdict(list)
    for dependent, required in masters.items():
        for name in required:
            master = name.casefold()
            if ((dependent in memory_active and master in memory_active)
                    or (dependent in disk_active and master in disk_active)):
                dependents[master].append(dependent)
    closure = set(disabled)
    queue = list(disabled)
    while queue:
        for dependent in dependents.get(queue.pop(), ()):
            if dependent not in closure:
                closure.add(dependent)
                queue.append(dependent)
    return closure


def plugin_changes(wanted, before):
    return [{'plugin': name, 'from': before[name], 'to': active}
            for name, active in wanted.items() if name in before and before[name] != active]


def cascade_native_order(changes, masters):
    """Disable dependents first and enable masters first, rejecting cycles."""
    by_name = {entry['plugin'].casefold(): entry for entry in changes}
    predecessors = {key: set() for key in sorted(by_name)}
    for dependent, entry in by_name.items():
        for name in masters.get(dependent, ()):
            master = name.casefold()
            if master in by_name and by_name[master]['to'] == entry['to']:
                first, second = (master, dependent) if entry['to'] else (dependent, master)
                predecessors[second].add(first)
    ordered = TopologicalSorter({key: sorted(value) for key, value in predecessors.items()})
    return [by_name[key] for key in ordered.static_order()]


def plugin_state_lines(original, decode):
    """Yield the unchanged byte segments and each marker's decoded filename."""
    if original.startswith(b'\xef\xbb\xbf'):
        # QTextStream detects a BOM before applying its configured System codec.
        # Retain that file-wide choice for every line, including the first name.
        decode = lambda raw: raw.decode('utf-8-sig')
    raw_lines = original.split(b'\n')
    try:
        decoded = decode(original).split('\n')
    except UnicodeError:
        decoded = [None] * len(raw_lines)
    for index, line in enumerate(raw_lines):
        prefix = b'\xef\xbb\xbf' if index == 0 and line.startswith(b'\xef\xbb\xbf') else b''
        line = line[len(prefix):]
        try:
            name = decoded[index] if decoded[index] is not None else decode(line)
            key = (name[1:] if name.startswith('*') else name).strip().lower()
        except UnicodeError:
            key = None
        yield prefix, line, key


def plugin_state_bytes(original, wanted, decode):
    """Change only ASCII activation markers, retaining all other source bytes.

    The host supplies its filename decoder. Even unrelated names which cannot be
    decoded must survive untouched, together with BOM, mixed EOLs and blank lines.
    """
    output, seen, changed = [], set(), set()
    for prefix, line, key in plugin_state_lines(original, decode):
        if key in wanted and key:
            active = line.startswith(b'*')
            if active != wanted[key]:
                line = line[1:] if active else b'*' + line
                changed.add(key)
            seen.add(key)
        output.append(prefix + line)
    return b'\n'.join(output), changed, sorted(set(wanted) - seen), not changed


def disk_activation(original, known, decode):
    """Observe markers for known names. Omitted names stay outside this sample."""
    names = {name.lower(): name for name in known}
    states = {}
    for _prefix, line, key in plugin_state_lines(original, decode):
        name = names.get(key)
        if name is not None:
            if name in states:
                return None
            states[name] = line.startswith(b'*')
    return states

class OrderRefresh:
    """One host-lifetime native hook, routing only live order verification waits.

    Directory callbacks precede the final PluginList::refresh in MO2. Completion
    requires a subsequent onRefreshed event, emitted after native constraints and
    active load-order indexes have actually been recomputed.
    """
    def __init__(self):
        self.lock = threading.RLock()
        self.attached = False
        self.waits = []

    def attach(self, plugins):
        if not self.attached:
            callback = getattr(plugins, 'onRefreshed', None)
            if callback is None or not callback(self._refreshed):
                raise RuntimeError(i18n.t('err.orderCapability'))
            self.attached = True

    def arm(self):
        wait = {'event': threading.Event(), 'directory': False, 'complete': False}
        with self.lock:
            self.waits.append(wait)
        return wait

    def directory(self, wait):
        with self.lock:
            if any(item is wait for item in self.waits):
                wait['directory'] = True

    def _refreshed(self):
        with self.lock:
            for wait in self.waits:
                if wait['directory']:
                    wait['complete'] = True
                    wait['event'].set()

    def release(self, wait):
        with self.lock:
            self.waits[:] = [item for item in self.waits if item is not wait]

    def cancel(self):
        with self.lock:
            for wait in self.waits:
                wait['event'].set()
            self.waits.clear()


class LoadOrder(Domain):
    def __init__(self, ctx, guard, refresh=None):
        super().__init__(ctx, guard)
        self.order_refresh = refresh if refresh is not None else OrderRefresh()

    def _profile_root(self):
        return os.path.normcase(os.path.realpath(self.o.profile().absolutePath()))

    def plugins_state(self, body):
        want = body.get('set') or {}
        apply_it = flag(body, 'apply')
        cascade = flag(body, 'cascade')
        if not isinstance(want, dict) or not want:
            raise ValueError(i18n.t('err.needSet'))
        # Normalize the whole batch before changing memory or touching the profile.
        normalized = {}
        for name, value in want.items():
            if value is None:
                raise ValueError(i18n.t('err.badFlag', key=name, value=value))
            normalized[name] = flag({name: value}, name)
        expected_states = body.get('expectedStates', {})
        expected_sha256 = body.get('expectedPluginsSha256')

        def f():
            want = normalized
            if apply_it:
                self.ctx.expected(body)
            if apply_it or cascade:
                profile = self.o.profile()
                profile_name, root = profile.name(), profile.absolutePath()
            pl = self.o.pluginList()
            known = set(pl.pluginNames())
            before, missing = {}, []
            for name in want:
                now = plugin_activation(pl, name) if name in known else None
                if now is None:
                    missing.append(name)
                else:
                    before[name] = now
            plan = plugin_changes(want, before)
            res = {'applied': apply_it, 'changes': plan, 'unknown': missing}
            if (apply_it or cascade) and missing:
                res.update(applied=False, reason='unknownPlugins')
                return res
            if apply_it or cascade:
                try:
                    with open(os.path.join(root, 'plugins.txt'), 'rb') as stream:
                        original = stream.read()
                except OSError:
                    return dict(res, applied=False, failed=True, persisted=False,
                                reason='pluginFileUnconfirmed', error=i18n.t('err.pluginPersistence'))
                disk_sha256 = hashlib.sha256(original).hexdigest()
                disk_before = disk_activation(original, known,
                                              lambda raw: self._order_text(raw, system=True))
            if not (apply_it or cascade) and (not plan or missing):
                return res
            snapshot = plugin_activation_snapshot(pl, known, before)
            if snapshot is None:
                return dict(res, applied=False, reason='pluginDependenciesUnconfirmed',
                            dependencyConflicts=None, dependencySource='memory')
            names, states = snapshot
            memory_active = {key for key, active in states.items() if active}
            # Master membership is fixed for this request. Activation is sampled again
            # after native callbacks. Even an initially inactive row can become active.
            candidates = names
            if not apply_it and not cascade:
                candidates = (projected_active(memory_active, want) if any(not row['to'] for row in plan)
                              else {row['plugin'].casefold() for row in plan})
            dependencies = plugin_masters(pl, names, candidates)
            if dependencies is None:
                return dict(res, applied=False, reason='pluginDependenciesUnconfirmed',
                            dependencyConflicts=None, dependencySource='memory')
            if apply_it or cascade:
                if disk_before is None:
                    return dict(res, applied=False, reason='pluginDependenciesUnconfirmed',
                                dependencyConflicts=None, dependencySource='disk')
                disk_active = {key for key, name in names.items() if disk_before.get(name, states[key])}
            if cascade:
                disabled = {name.casefold() for name, active in want.items() if not active}
                closure = cascade_dependents(disabled, dependencies, memory_active, disk_active)
                added = [names[key] for key in sorted(closure - disabled) if names[key] not in want]
                want = {**want, **dict.fromkeys(added, False)}
                before = {name: states[name.casefold()] for name in want}
                plan = plugin_changes(want, before)
                res.update(profile=profile_name, profilePath=root, pluginsSha256=disk_sha256,
                           changes=plan, cascadeDisabled=added, diskChanges=plugin_changes(want, disk_before))
            if apply_it:
                if (not isinstance(expected_states, dict)
                        or any(name not in before or type(state) is not bool
                               for name, state in expected_states.items())):
                    res.update(applied=False, reason='invalidExpectedStates')
                    return res
                mismatches = [name for name, state in expected_states.items() if before[name] != state]
                if mismatches:
                    res.update(applied=False, reason='stalePluginStates', stateMismatches=mismatches)
                    return res
                if expected_sha256 is not None and disk_sha256 != expected_sha256:
                    res.update(applied=False, reason='stalePluginFile', pluginsSha256=disk_sha256)
                    return res
            views = [('memory', memory_active)]
            if apply_it or cascade:
                views.append(('disk', disk_active))
            for source, active in views:
                conflicts = new_master_conflicts(names, active, projected_active(active, want), dependencies)
                if conflicts:
                    return dict(res, applied=False, reason='pluginDependencyConflict',
                                dependencyConflicts=conflicts, dependencySource=source)
            if apply_it or cascade:
                missing_markers = sorted(want.keys() - disk_before.keys())
                if missing_markers and cascade:
                    return dict(res, applied=False, reason='pluginFileMissingEntries',
                                file={'written': False, 'notInFile': missing_markers})
                if missing_markers:
                    path = os.path.join(root, 'plugins.txt')
                    backup = path + '.bak'
                    return dict(res, applied=False, failed=True, persisted=False, partial=False,
                                memoryApplied=False, reconciliationRequired=False, undo=None,
                                reason='pluginFileMissingEntries', error=i18n.t('err.pluginFileMissingEntries'),
                                file={'path': path, 'written': False, 'changed': [], 'unchanged': True,
                                      'backup': backup if os.path.isfile(backup) else '',
                                      'notInFile': sorted(name.lower() for name in missing_markers)})
                try:
                    plan = cascade_native_order(plan, dependencies)
                except CycleError:
                    return dict(res, applied=False, reason='pluginCascadeCycle')
                res['changes'] = plan
            if apply_it:
                root_id = os.path.normcase(os.path.realpath(root))
                if 'expectedProfilePath' in body and body['expectedProfilePath'] != root_id:
                    return dict(res, applied=False, reason='staleProfile')
                decode = lambda raw: self._order_text(raw, system=True)
                target_bytes = plugin_state_bytes(original, {n.lower(): v for n, v in want.items()}, decode)[0]
                if 'expectedResultSha256' in body and hashlib.sha256(target_bytes).hexdigest() != body['expectedResultSha256']:
                    return dict(res, applied=False, reason='inverseUnrepresentable')
                if safe(self._profile_root) != root_id:
                    return dict(res, applied=False, reason='staleProfile')
                recovery = None
                if plan or target_bytes != original:
                    recovery = self._save_plugin_preimage(root, original)
                    res['recovery'] = recovery
                failure = self._apply_plugin_states(pl, want, before, plan, root, dependencies, names,
                                                    memory_active, disk_active)
                if failure:
                    undo = failure['undo']
                    native_known = all(row['after'] is not None for row in failure['nativeStates'].values())
                    disk_after = safe(lambda: self._plugin_file_digest(root))
                    disk_current = disk_after == disk_sha256
                    if not disk_current:
                        failure.update(reconciliationRequired=True,
                                       partial=True if disk_after is not None or failure['partial'] else None,
                                       file={'path': os.path.join(root, 'plugins.txt'), 'written': False,
                                             'sha256Before': disk_sha256, 'sha256After': disk_after})
                    if undo:
                        saved_exact = all(disk_before[name] == before[name] for name in undo['body']['set'])
                        if not plugin_state_inverse_allowed(failure['profileStillCurrent'], disk_current,
                                                           native_known, saved_exact):
                            failure.update(undo=None, undoUnavailable='exactPreimageUnconfirmed')
                            undo = None
                    if not native_known:
                        failure['undoUnavailable'] = 'nativeStateUnconfirmed'
                    if undo is not None:
                        if cascade:
                            restore = undo['body']['set']
                            reversed_names = [entry['plugin'] for entry in reversed(plan)]
                            undo['body']['set'] = {name: restore[name]
                                                   for name in dict.fromkeys(reversed_names + list(restore))
                                                   if name in restore}
                        undo['body'].update(expectedProfilePath=root_id, expectedPluginsSha256=disk_sha256,
                                            expectedResultSha256=disk_sha256, expectedProfile=profile_name,
                                            expectedInstance=self.ctx.instance_id,
                                            expectedStates={name: failure['nativeStates'][name]['after']
                                                            for name in undo['body']['set']})
                    res.update(failure, profile=profile_name, profilePath=root)
                    return res
                # Retry must reconcile disk even when a previous failed persistence
                # attempt already changed memory and the new plan is empty.
                res.update(profile=profile_name, profilePath=root)
                wanted = {name.lower(): want[name] for name in before}
                res['file'] = self.write_plugins_txt(wanted, root=root, expected_sha256=disk_sha256, recovery=recovery)
                reversal = list(reversed(plan)) if cascade else plan
                undo = {'route': '/plugins/state', 'body': {
                    'set': {p['plugin']: p['from'] for p in reversal}, 'apply': True,
                    'expectedProfile': profile_name, 'expectedInstance': self.ctx.instance_id,
                    'expectedStates': {p['plugin']: p['to'] for p in plan}}} if plan else None
                if not res['file']['written'] or res['file'].get('notInFile'):
                    res.update(applied=False, failed=True, partial=True,
                               memoryApplied=bool(plan), persisted=False,
                               reason=res['file'].get('reason', 'persistence'),
                               error=i18n.t('err.pluginPersistence'),
                               reconciliationRequired=True)
                else:
                    res['persisted'] = True
                    if undo is not None:
                        undo['body']['expectedPluginsSha256'] = res['file']['sha256After']
                same_target = safe(self._profile_root) == root_id
                after_states = {name: safe(lambda: plugin_activation(pl, name)) for name in before} if same_target else {}
                current, observed_states = sampled_active(pl, names, after_states) if same_target else (None, {})
                postimage = safe(lambda: self._plugin_file_digest(root))
                matched = postimage == hashlib.sha256(target_bytes).hexdigest()
                same_target = same_target and safe(self._profile_root) == root_id
                if not same_target:
                    current = None
                    after_states = {}
                    observed_states = {}
                conflicts = (new_master_conflicts(names, memory_active, current, dependencies)
                             if current is not None else None)
                peers = native_peer_changes(memory_active, observed_states, want)
                native_matches = conflicts == [] and current == projected_active(memory_active, want)
                if peers:
                    res['nativePeerChanges'] = peers
                if conflicts is None or conflicts:
                    res.update(dependencySource='memory', dependencyConflicts=conflicts)
                if not (same_target and matched and native_matches):
                    if current is not None:
                        native_changed = current != memory_active
                    elif peers or any(state is not None and state != before[name]
                                      for name, state in after_states.items()):
                        native_changed = True
                    else:
                        native_changed = None
                    saved_changed = postimage != disk_sha256 if postimage is not None else None
                    partial = True if native_changed or saved_changed else (
                        None if native_changed is None or saved_changed is None else False)
                    if not same_target:
                        reason = 'staleProfile'
                    elif current is None:
                        reason = 'nativeStateUnconfirmed'
                    elif not native_matches:
                        reason = 'nativeStateMismatch'
                    else:
                        reason = 'stalePluginFile' if postimage is not None else 'pluginFileUnconfirmed'
                    res.update(applied=False, failed=True, persisted=matched, reconciliationRequired=True,
                               partial=partial, memoryApplied=native_changed)
                    res.setdefault('reason', reason)
                    res.setdefault('error', i18n.t('err.pluginPeerChanged' if peers else 'err.pluginFinalState'))
                if undo:
                    restore = undo['body']['set']
                    restored_bytes = plugin_state_bytes(target_bytes, {n.lower(): v for n, v in restore.items()}, decode)[0]
                    native_exact = native_matches and projected_active(current, restore) == memory_active
                    if not plugin_state_inverse_allowed(same_target, matched, native_exact, restored_bytes == original):
                        undo = None
                        res['undoUnavailable'] = 'exactPreimageUnconfirmed'
                    elif reverse_conflicts(names, dependencies, restore, current, projected_active(disk_active, want)):
                        undo = None
                        res['undoUnavailable'] = 'pluginDependencyConflict'
                    else:
                        undo['body'].update(expectedProfilePath=root_id, expectedPluginsSha256=postimage,
                                            expectedResultSha256=disk_sha256)
                elif target_bytes != original:
                    res['undoUnavailable'] = 'nativeSavedPreimageMismatch'
                res['undo'] = undo
            return res
        # A preview is always available: it changes nothing.
        if not apply_it:
            return stamp(self.run_main(f), 'pluginState', applied=False)
        return self.change('pluginState', f)

    @staticmethod
    def _plugin_file_digest(root):
        with open(os.path.join(root, 'plugins.txt'), 'rb') as stream:
            return hashlib.sha256(stream.read()).hexdigest()

    def _apply_plugin_states(self, plugins, wanted, before, plan, root, dependencies, names,
                             memory_active, disk_active):
        """Apply on Qt and report observed effects before allowing a file write."""
        root = os.path.normcase(os.path.realpath(root))
        import mobase
        dependents = defaultdict(list)
        for child, masters in dependencies.items():
            for master in masters:
                dependents[master.casefold()].append(names[child])
        set_failed = None
        stopped, step_unknown = None, False
        profile_current = True
        for change in plan:
            if safe(self._profile_root) != root:
                profile_current = False
                break
            name = change['plugin']
            key = name.casefold()
            enabling = change['to']
            required_names = dependencies[key] if enabling else dependents[key]
            observed_links = [safe(lambda: plugin_activation(plugins, names[other.casefold()])) for other in required_names]
            if not plugin_state_step_allowed(enabling, all(x is True for x in observed_links),
                                             all(x is False for x in observed_links)):
                stopped = stopped or name
                step_unknown = step_unknown or None in observed_links
                continue
            if safe(self._profile_root) != root:
                profile_current = False
                break
            try:
                plugins.setState(name, mobase.PluginState.ACTIVE if change['to']
                                 else mobase.PluginState.INACTIVE)
            except Exception:
                set_failed = name
                break
            observed = safe(lambda: plugin_activation(plugins, name))
            if observed != enabling:
                stopped = stopped or name
                step_unknown = step_unknown or observed is None

        after = None
        if profile_current and safe(self._profile_root) == root:
            after = {name: safe(lambda: plugin_activation(plugins, name)) for name in before}
            profile_current = safe(self._profile_root) == root
        else:
            profile_current = False
        current, observed_states = sampled_active(plugins, names, after) if profile_current else (None, {})
        profile_current = profile_current and safe(self._profile_root) == root
        if not profile_current:
            after = dict.fromkeys(before)
            current = None
            observed_states = {}
        conflicts = (new_master_conflicts(names, memory_active, current, dependencies)
                     if current is not None else None)
        unknown = any(state is None for state in after.values())
        mismatches = [name for name, state in after.items() if state is not None and state != wanted[name]]
        unconfirmed = unknown or set_failed is not None or step_unknown or current is None
        peers = native_peer_changes(memory_active, observed_states, wanted)
        if not unconfirmed and not mismatches and stopped is None and not conflicts and not peers:
            return None

        # A throwing setter can still change state. Use only observed changes for undo.
        restore = {name: before[name] for name, state in after.items()
                   if state is not None and state != before[name]}
        # An unreadable peer also prevents confirming that nothing changed.
        changed = True if restore or peers else (None if current is None else False)
        result = {'applied': False, 'failed': True, 'partial': changed,
                'memoryApplied': changed, 'persisted': False,
                'reason': 'nativeStateUnconfirmed' if unconfirmed else 'nativeStateMismatch',
                'error': i18n.t('err.pluginStateUnconfirmed' if unconfirmed else 'err.pluginNativeState'),
                'nativeSetFailed': set_failed, 'nativeMismatches': mismatches,
                'nativeStates': {name: {'before': state, 'after': after[name]}
                                 for name, state in before.items()},
                'profileStillCurrent': profile_current,
                'reconciliationRequired': unknown or bool(restore),
                'undo': {'route': '/plugins/state', 'body': {'set': restore, 'apply': True}}
                if restore else None}
        if peers:
            result.update(nativePeerChanges=peers, reconciliationRequired=True, undo=None,
                          undoUnavailable='exactPreimageUnconfirmed')
            if not unconfirmed:
                result['error'] = i18n.t('err.pluginPeerChanged')
        if current is None or conflicts:
            result.update(undo=None, reconciliationRequired=True, dependencyConflicts=conflicts,
                          dependencySource='memory', undoUnavailable='nativeStateUnconfirmed')
        elif result['undo'] and reverse_conflicts(names, dependencies, restore, current, disk_active):
            result.update(undo=None, undoUnavailable='pluginDependencyConflict')
        if stopped is not None:
            result['nativeStoppedAt'] = stopped
        return result

    @staticmethod
    def _save_plugin_preimage(root, contents):
        fd, path = tempfile.mkstemp(prefix='plugins.txt.mo2aibridge-', suffix='.recovery', dir=root)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(contents)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            safe(lambda: os.remove(path))
            raise
        return {'path': path, 'sha256': hashlib.sha256(contents).hexdigest(), 'bytes': len(contents)}

    def write_plugins_txt(self, wanted, *, root=None, expected_sha256=None, recovery=None):
        """Set the asterisks in the profile's plugins.txt. Called FROM the main thread.

        setState changes a list in MO2's memory, and MO2 rewrites the file at moments of its
        own choosing - usually on exit. The game starts from the file, and any /refresh
        between the edit and the exit reads the file back, silently undoing the edit. This
        cost three ruined test runs: the bridge answered applied: true while the plugin
        stayed disabled in the game.

        We write by moving the asterisk in existing lines and nothing else. The set of lines
        and their order are not touched at all - that is MO2's business, and rewriting the
        file whole would mean taking on the load order, the esl flag and everything else it
        puts there.
        """
        path = os.path.join(self.o.profile().absolutePath() if root is None else root, 'plugins.txt')
        try:
            # Preserve CRLF and exact recovery bytes, including a possible BOM.
            with open(path, 'rb') as stream:
                original = stream.read()
            before_sha256 = hashlib.sha256(original).hexdigest()
            if expected_sha256 is not None and before_sha256 != expected_sha256:
                return {'written': False, 'path': path, 'reason': 'stalePluginFile',
                        'sha256Before': before_sha256}
            contents, changed, missing, matches = plugin_state_bytes(
                original, wanted, lambda raw: self._order_text(raw, system=True))
        except Exception as exc:
            return {'written': False, 'error': str(exc), 'path': path}
        if missing or matches:
            # A converged retry must preserve the reversal bytes of the last actual
            # change. Missing entries are a validation failure, not a reason to save
            # unrelated lines or overwrite that backup.
            return {'written': not missing, 'path': path, 'changed': [],
                    'backup': path + '.bak' if os.path.isfile(path + '.bak') else '',
                    'notInFile': missing, 'unchanged': True,
                    'sha256Before': before_sha256, 'sha256After': before_sha256}
        # We write through a draft and a swap, not over the original. plugins.txt is the one
        # user file the bridge edits with its own hands, and writing over it meant that any
        # failure during the write (disk full, an antivirus holding the file, the thread cut
        # short as MO2 closes) would leave it truncated or empty. An empty plugins.txt is a
        # profile with every plugin disabled, and a person has nowhere to restore it from.
        #
        # The os.replace swap rules out a torn write by itself, so the copy beside it is not
        # for that but for OUR OWN mistake: if the bridge wrote the wrong states, .bak holds
        # what was there a moment earlier. Retain the operation's own copy so
        # another successful call can update the .bak alias without replacing it.
        backup = path + '.bak'
        draft = None
        owns_recovery = recovery is None
        replaced = False
        try:
            if recovery is None:
                recovery = self._save_plugin_preimage(os.path.dirname(path), original)
            fd, draft = tempfile.mkstemp(prefix='.mo2aibridge-', suffix='.new',
                                         dir=os.path.dirname(path))
            with os.fdopen(fd, 'wb') as stream:
                stream.write(contents)
                stream.flush()
                os.fsync(stream.fileno())
            if self._plugin_file_digest(os.path.dirname(path)) != before_sha256:
                return {'written': False, 'path': path, 'reason': 'stalePluginFile',
                        'recovery': None if owns_recovery else recovery}
            os.replace(draft, path)
            replaced = True
        except Exception as exc:
            return {'written': False, 'error': str(exc), 'path': path,
                    'backup': backup if os.path.isfile(backup) else ''}
        finally:
            if draft and os.path.isfile(draft):
                safe(lambda: os.remove(draft))
            if owns_recovery and not replaced and recovery is not None:
                safe(lambda: os.remove(recovery['path']))
        result = {'written': True, 'path': path, 'changed': sorted(changed),
                  'backup': backup, 'notInFile': [], 'sha256Before': before_sha256,
                  'sha256After': hashlib.sha256(contents).hexdigest(),
                  'recovery': recovery}
        alias = None
        try:
            fd, alias = tempfile.mkstemp(prefix='.mo2aibridge-', suffix='.bak.new',
                                         dir=os.path.dirname(path))
            with os.fdopen(fd, 'wb') as stream:
                stream.write(original)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(alias, backup)
            result['backupPublished'] = True
        except Exception as exc:
            # Main persistence succeeded; keep exact reversal bytes under the unique
            # path if publishing the conventional alias fails.
            result.update(backup=recovery['path'], backupPublished=False, backupError=str(exc))
        finally:
            if alias and os.path.isfile(alias):
                safe(lambda: os.remove(alias))
        return result

    def plugins_order(self, body):
        """The full load order, as the list LOOT produced.

        A partial list would send the unmentioned plugins somewhere unpredictable, so an
        incomplete set is rejected outright.
        """
        order = body.get('order') or []
        apply_it = flag(body, 'apply')
        if (not isinstance(order, list) or not order or
                any(not isinstance(n, str) or not n.strip() for n in order)):
            raise ValueError(i18n.t('err.needOrder'))
        if len(set(n.lower() for n in order)) != len(order):
            raise ValueError(i18n.t('err.orderDuplicates'))
        report = self.limit('orderReportLimit')

        def f():
            if apply_it:
                self.ctx.expected(body)
            pl = self.o.pluginList()
            known = list(pl.pluginNames())
            missing = sorted(set(known) - set(order))
            extra = sorted(set(order) - set(known))
            res = {'applied': False, 'count': len(order),
                   'notListed': missing[:report], 'unknown': extra[:report]}
            if missing or extra:
                res['error'] = i18n.t('err.orderIncomplete',
                                      missing=len(missing), extra=len(extra))
                return res
            before = sorted(known, key=pl.priority)
            # The previous order is returned IN FULL and always: there is no shorter way to
            # describe it, and without it the operation is irreversible - there are a hundred
            # or so plugins, and nothing else records where each one stood.
            res['before'] = before
            res['undo'] = {'route': '/plugins/order',
                           'body': {'order': before, 'apply': True}}
            return res
        if not apply_it:
            return stamp(self.run_main(f), 'pluginOrder', applied=False)
        return self.change('pluginOrder', lambda: self._apply_order(body, order, f), on_main=False)

    def _order_memory(self):
        import mobase
        pl = self.o.pluginList()
        names = list(pl.pluginNames())
        return {'order': sorted(names, key=pl.priority),
                'states': {n: bool(pl.state(n) & mobase.PluginState.ACTIVE) for n in names},
                'priorities': {n: pl.priority(n) for n in names},
                'loadOrders': {n: pl.loadOrder(n) for n in names}}

    def preservation_snapshot(self):
        """Read current plugin choices and their durable native representation only.

        A refresh can discard pending UI edits. Callers must refuse before that
        boundary if the native writer has not persisted these choices yet.
        """
        memory = self._order_memory()
        disk = (self._order_disk(self.o.profile().absolutePath(), memory['order'], memory['states'])
                if memory['order'] else {'verified': True, 'files': {}})
        return {'order': memory['order'], 'states': memory['states'],
                'persisted': disk['verified'], 'files': disk['files']}

    @staticmethod
    def _order_text(raw, system=False):
        if not system:
            return raw.decode('utf-8-sig')
        try:
            from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QStringConverter, QTextStream
        except ImportError:
            # Standalone test doubles have no Qt. MO2 itself always supplies Qt.
            return raw.decode('utf-8-sig' if raw.startswith(b'\xef\xbb\xbf')
                              else locale.getpreferredencoding(False))
        buffer = QBuffer()
        buffer.setData(QByteArray(raw))
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        stream = QTextStream(buffer)
        stream.setEncoding(QStringConverter.Encoding.System)
        text = stream.readAll()
        buffer.close()
        return text

    def _order_disk(self, root, order, states):
        result = {'verified': False, 'files': {}}
        try:
            lines = {}
            for name in ('loadorder.txt', 'plugins.txt'):
                path = os.path.join(root, name)
                with open(path, 'rb') as stream:
                    raw = stream.read()
                result['files'][name] = {'path': path, 'bytes': len(raw),
                                         'sha256': hashlib.sha256(raw).hexdigest()}
                lines[name] = [line.strip() for line in self._order_text(
                    raw, system=name == 'plugins.txt').splitlines()
                    if line.strip() and not line.lstrip().startswith('#')]
            names = {n.lower(): n for n in order}
            disk_order = [names[n.lower()] for n in lines['loadorder.txt']]
            primary = {n.lower() for n in self.o.managedGame().primaryPlugins()}
            rows = [(names[n.lstrip('*').lower()], n.startswith('*'))
                    for n in lines['plugins.txt']]
            listed = [name for name, _active in rows]
            listed_set = set(listed)
            non_primary = [n for n in order if n.lower() not in primary]
            active_non_primary = [n for n in non_primary if states[n]]
            has_markers = any(active for _name, active in rows)
            if has_markers:
                states_match = all(states[name] == active for name, active in rows)
                members_match = set(non_primary) <= listed_set
                style = 'starred'
            else:
                # Gamebryo uses active-only plain names; Creation also retains inactive
                # names, but then every non-primary state must be inactive to omit '*'.
                style = 'plain'
                members_match = ((listed_set - {n for n in order if n.lower() in primary})
                                 == set(active_non_primary))
                states_match = all(states[n] for n in listed)
                if set(non_primary) <= listed_set and not any(states[n] for n in non_primary):
                    members_match = True
                    states_match = all(not states[n] for n in listed if n.lower() not in primary)
                    style = 'starred-inactive'
            result.update(order=disk_order, plugins=listed, format=style,
                          statesVerified=states_match)
            result['verified'] = (disk_order == order and len(listed) == len(listed_set)
                and listed == [n for n in order if n in listed_set]
                and members_match and states_match)
        except Exception as exc:
            result['error'] = str(exc)
        return result

    def _apply_order(self, body, order, prepare):
        """Persist through GamePlugins, then wait OFF Qt for final native refresh.

        setLoadOrder changes priorities only. Neither it nor refresh(True) saves
        those priorities; native writers also return void on some silent failures.
        Exact disk and post-refresh evidence decide the operation's terminal state.
        """
        runner = self.ctx.runner
        if runner is not None and callable(getattr(runner, 'thread', None)):
            from PyQt6.QtCore import QThread
            if QThread.currentThread() is runner.thread():
                raise ValueError(i18n.t('err.orderWorker'))
        state = {'touched': False, 'phase': 'prepare'}
        result = None
        wait = None

        def target():
            self.ctx.expected(body)
            if self._profile_root() != state['root']:
                raise RuntimeError(i18n.t('err.orderTarget'))

        def files_replaceable():
            # Fail before native SafeWriteFile opens an interactive Shell retry
            # dialog for an already locked/read-only list. This does not reserve
            # the files against a later external lock.
            for name in ('loadorder.txt', 'plugins.txt'):
                path = os.path.join(state['root'], name)
                try:
                    winapi.check_file_replaceable(path)
                except OSError as exc:
                    raise RuntimeError(i18n.t('err.orderFileUnavailable',
                                             path=path, reason=str(exc))) from exc

        def observe(final=False):
            target()
            memory = self._order_memory()
            result.update(after=memory['order'], statesAfter=memory['states'],
                          loadOrdersAfter=memory['loadOrders'])
            disk = self._order_disk(state['root'], order, result['statesBefore'])
            result['filesAfter'] = disk
            result['persisted'] = disk['verified']
            memory_ok = (memory['order'] == order and memory['states'] == result['statesBefore']
                         and sorted(memory['priorities'].values()) == list(range(len(order))))
            result['memoryApplied'] = memory_ok
            if final:
                active_indexes = {name: index for index, name in enumerate(
                    n for n in order if result['statesBefore'][n])}
                memory_ok = memory_ok and all(memory['loadOrders'][n] ==
                    active_indexes.get(n, -1) for n in order)
            if not memory_ok or not disk['verified']:
                raise RuntimeError(i18n.t('err.orderPersistence'))

        def begin():
            nonlocal result, wait
            result = prepare()
            if 'before' not in result:
                return False
            stop = self.guard.refusal('op.pluginOrder')
            if stop:
                result = self._refusal(stop, 'pluginOrder', 'busy')
                return False
            self.ctx.expected(body)
            state['root'] = self._profile_root()
            memory = self._order_memory()
            result.update(statesBefore=memory['states'], persisted=False, memoryApplied=False,
                          nativeRoundtripVerified=False, refreshRequested=False, refreshed=False,
                          undoState={'route': '/plugins/state', 'body': {
                              'set': memory['states'], 'apply': True}}, filesBefore={})
            import mobase
            feature = self.o.gameFeatures().gameFeature(mobase.GamePlugins)
            if (feature is None or not callable(getattr(feature, 'writePluginLists', None))
                    or not callable(getattr(feature, 'readPluginLists', None))
                    or not callable(getattr(self.o, 'onNextRefresh', None))):
                raise RuntimeError(i18n.t('err.orderCapability'))
            state['phase'] = 'file-preflight'
            files_replaceable()
            self.order_refresh.attach(self.o.pluginList())
            # Save exact reversal bytes before either native file can be changed.
            state['phase'] = 'snapshot'
            for name in ('loadorder.txt', 'plugins.txt'):
                path = os.path.join(state['root'], name)
                with open(path, 'rb') as stream:
                    original = stream.read()
                fd, recovery = tempfile.mkstemp(prefix='.mo2aibridge-order-',
                    suffix='-' + name + '.recovery', dir=state['root'])
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(original)
                    stream.flush()
                    os.fsync(stream.fileno())
                result['filesBefore'][name] = {'path': path, 'recovery': recovery,
                    'sha256': hashlib.sha256(original).hexdigest(), 'bytes': len(original)}
            target()
            if self.guard.refusal('op.pluginOrder'):
                raise RuntimeError(i18n.t('err.orderPersistence'))
            state.update(touched=True, phase='set-order')
            self.o.pluginList().setLoadOrder(order)
            current = self._order_memory()
            if current['order'] != order or current['states'] != memory['states']:
                raise RuntimeError(i18n.t('err.orderPersistence'))
            result['memoryApplied'] = True
            state['phase'] = 'native-write'
            target()
            if self.guard.refusal('op.pluginOrder'):
                raise RuntimeError(i18n.t('err.orderPersistence'))
            files_replaceable()
            feature.writePluginLists(self.o.pluginList())
            target()
            state['phase'] = 'disk-readback'
            result['filesAfter'] = self._order_disk(state['root'], order, memory['states'])
            result['persisted'] = result['filesAfter']['verified']
            if not result['persisted']:
                raise RuntimeError(i18n.t('err.orderPersistence'))
            state['phase'] = 'native-readback'
            target()
            if self.guard.refusal('op.pluginOrder'):
                raise RuntimeError(i18n.t('err.orderPersistence'))
            feature.readPluginLists(self.o.pluginList())
            observe()
            result['nativeRoundtripVerified'] = True
            state['phase'] = 'refresh'
            target()
            if self.guard.refusal('op.refresh'):
                raise RuntimeError(i18n.t('err.orderPersistence'))
            wait = self.order_refresh.arm()
            refresh, token = self.order_refresh, wait
            def completed():
                # Do not complete here: another external callback may enter a
                # nested Qt loop before CORE applies its final native constraints.
                refresh.directory(token)
            if not self.o.onNextRefresh(completed, False):
                raise RuntimeError(i18n.t('err.orderCapability'))
            target()
            if self.guard.refusal('op.refresh'):
                raise RuntimeError(i18n.t('err.orderPersistence'))
            result['refreshRequested'] = True
            self.o.refresh(True)
            return True

        try:
            if not self.run_main(begin):
                return result
            state['phase'] = 'refresh-wait'
            if not wait['event'].wait(self.timeout('pluginOrderRefresh')):
                raise RuntimeError(i18n.t('err.orderRefreshTimeout'))
            if not wait['complete']:
                raise RuntimeError(i18n.t('err.orderPersistence'))
            state['phase'] = 'refresh-readback'
            def final():
                result['refreshed'] = True
                observe(final=True)
            self.run_main(final)
            result['applied'] = True
            return result
        except Exception as exc:
            if result is None or ('before' not in result):
                raise
            result.update(applied=False, failed=True, partial=state['touched'],
                          reconciliationRequired=True, phase=state['phase'], error=str(exc))
            # Capture actual state without any repair/rollback or an additional native write.
            # A profile switch must not turn this into a read or mutation of its replacement.
            if state['touched'] and 'root' in state and state['phase'] != 'refresh-wait':
                try:
                    def actual():
                        target()
                        memory = self._order_memory()
                        result.update(after=memory['order'], statesAfter=memory['states'])
                        result['memoryApplied'] = (memory['order'] == order and
                                                  memory['states'] == result['statesBefore'])
                        result['filesAfter'] = self._order_disk(state['root'], order, result['statesBefore'])
                        result['persisted'] = result['filesAfter']['verified']
                    self.run_main(actual)
                except Exception as read_error:
                    result['readbackError'] = str(read_error)
            return result
        finally:
            if wait is not None:
                self.order_refresh.release(wait)
