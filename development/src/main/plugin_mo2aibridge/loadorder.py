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
from dataclasses import dataclass
from functools import partial
from graphlib import CycleError

from . import i18n, winapi
from .plugingraph import (cascade_dependents, cascade_native_order, dependent_index,
                          native_peer_changes, new_master_conflicts, plugin_activation,
                          plugin_activation_snapshot, plugin_changes, plugin_masters,
                          projected_active, reverse_conflicts, sampled_active)
from .base import Domain, file_sha256, flag, path_key, safe, stamp


def plugin_state_step_allowed(enabling, masters_ready, dependents_inactive):
    return masters_ready if enabling else dependents_inactive


def plugin_state_inverse_allowed(same_profile, same_postimage, native_round_trip, saved_round_trip):
    return same_profile and same_postimage and native_round_trip and saved_round_trip


def staged_bytes(root, contents, suffix, prefix='.mo2aibridge-'):
    """Return only a complete, flushed file. The caller owns publishing or retaining it."""
    fd, path = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=root)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        safe(lambda: os.remove(path))
        raise
    return path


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


def plugin_state_bytes(original, wanted, decode, *, parsed=None):
    """Change only ASCII activation markers, retaining all other source bytes.

    The host supplies its filename decoder. Even unrelated names which cannot be
    decoded must survive untouched, together with BOM, mixed EOLs and blank lines.
    """
    output, seen, changed = [], set(), set()
    for prefix, line, key in (parsed if parsed is not None else plugin_state_lines(original, decode)):
        if key in wanted and key:
            active = line.startswith(b'*')
            if active != wanted[key]:
                line = line[1:] if active else b'*' + line
                changed.add(key)
            seen.add(key)
        output.append(prefix + line)
    return b'\n'.join(output), changed, sorted(set(wanted) - seen), not changed


def disk_activation(lines, known):
    """Observe markers for known names. Omitted names stay outside this sample."""
    names = {name.lower(): name for name in known}
    states = {}
    for _prefix, line, key in lines:
        name = names.get(key)
        if name is not None:
            if name in states:
                return None
            states[name] = line.startswith(b'*')
    return states


class MarkerFile:
    """One decoded plugins.txt preimage for the preview and the forward edit."""
    def __init__(self, profile, known, decode):
        self.profile, self.root = profile.name(), profile.absolutePath()
        self.path = os.path.join(self.root, 'plugins.txt')
        with open(self.path, 'rb') as stream:
            self.raw = stream.read()
        self.digest = hashlib.sha256(self.raw).hexdigest()
        self.decode = decode
        self.lines = tuple(plugin_state_lines(self.raw, decode))
        self.states = disk_activation(self.lines, known)

    def missing(self, result, markers, cascade):
        if cascade:
            return dict(result, applied=False, reason='pluginFileMissingEntries',
                        file={'written': False, 'notInFile': markers})
        backup = self.path + '.bak'
        return dict(result, applied=False, failed=True, persisted=False, partial=False,
                    memoryApplied=False, reconciliationRequired=False, undo=None,
                    reason='pluginFileMissingEntries', error=i18n.t('err.pluginFileMissingEntries'),
                    file={'path': self.path, 'written': False, 'changed': [], 'unchanged': True,
                          'backup': backup if os.path.isfile(backup) else '',
                          'notInFile': sorted(name.lower() for name in markers)})


@dataclass(frozen=True)
class StateChange:
    """Validated per-request state. Resample activation after every native change."""
    names: dict
    dependencies: dict
    wanted: dict
    before: dict
    plan: list
    memory: set
    disk: set

    def assess(self, sample):
        after, current, states = sample if sample is not None else (dict.fromkeys(self.before), None, {})
        conflicts = (new_master_conflicts(self.names, self.memory, current, self.dependencies)
                     if current is not None else None)
        peers = native_peer_changes(self.memory, states, self.wanted)
        restore = {name: self.before[name] for name, state in after.items()
                   if state is not None and state != self.before[name]}
        changed = True if restore or peers else (None if current is None else False)
        return after, current, conflicts, peers, restore, changed


class OrderRefresh:
    """One host-lifetime native hook for refresh, removal and order verification.

    Directory callbacks precede the final PluginList::refresh in MO2. Completion
    requires a subsequent onRefreshed event, emitted after native constraints and
    active load-order indexes have actually been recomputed.
    """
    def __init__(self):
        self.lock = threading.RLock()
        self.attached = False
        self.on_refresh = None
        self.waits = []

    def attach(self, plugins, notify=None):
        if not self.attached:
            callback = getattr(plugins, 'onRefreshed', None)
            if callback is None or not callback(self._refreshed):
                raise RuntimeError(i18n.t('err.orderCapability'))
            self.attached = True
        if notify is not None:
            self.on_refresh = notify
        return True

    def watch(self, organizer, error):
        self.attach(organizer.pluginList())
        wait = {'event': threading.Event(), 'directory': False, 'complete': False}
        with self.lock:
            self.waits.append(wait)
        try:
            # Directory completion alone can precede a nested Qt loop and a stale list.
            if not organizer.onNextRefresh(lambda: self.directory(wait), False):
                raise RuntimeError(i18n.t(error))
            return wait
        except Exception:
            self.release(wait)
            raise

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
        if self.on_refresh:
            self.on_refresh()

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
        return path_key(self.o.profile().absolutePath())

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

        prepare = partial(self._plan_states, body, normalized, apply_it, cascade)
        if not apply_it:
            return stamp(self.run_main(prepare), 'pluginState', applied=False)
        return self.change('pluginState', prepare)

    def _plan_states(self, body, want, apply_it, cascade):
        needs_disk = apply_it or cascade
        if apply_it:
            self.ctx.expected(body)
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
        if needs_disk and missing:
            return dict(res, applied=False, reason='unknownPlugins')
        if needs_disk:
            try:
                disk = MarkerFile(self.o.profile(), known, partial(self._order_text, system=True))
            except OSError:
                return dict(res, applied=False, failed=True, persisted=False,
                            reason='pluginFileUnconfirmed', error=i18n.t('err.pluginPersistence'))
            disk_before = disk.states
        if not needs_disk and (not plan or missing):
            return res
        def unconfirmed(source):
            return dict(res, applied=False, reason='pluginDependenciesUnconfirmed',
                        dependencyConflicts=None, dependencySource=source)

        snapshot = plugin_activation_snapshot(pl, known, before)
        if snapshot is None:
            return unconfirmed('memory')
        names, states = snapshot
        memory_active = {key for key, active in states.items() if active}
        # Master membership is fixed for this request. Activation is sampled again
        # after native callbacks. Even an initially inactive row can become active.
        candidates = names
        if not needs_disk:
            candidates = (projected_active(memory_active, want) if any(not row['to'] for row in plan)
                          else {row['plugin'].casefold() for row in plan})
        dependencies = plugin_masters(pl, names, candidates)
        if dependencies is None:
            return unconfirmed('memory')
        if needs_disk:
            if disk_before is None:
                return unconfirmed('disk')
            disk_active = {key for key, name in names.items() if disk_before.get(name, states[key])}
        if cascade:
            disabled = {name.casefold() for name, active in want.items() if not active}
            edges = dependent_index(dependencies, memory_active, disk_active)
            closure = cascade_dependents(disabled, edges)
            added = [names[key] for key in sorted(closure - disabled) if names[key] not in want]
            want = {**want, **dict.fromkeys(added, False)}
            before = {name: states[name.casefold()] for name in want}
            plan = plugin_changes(want, before)
            res.update(profile=disk.profile, profilePath=disk.root, pluginsSha256=disk.digest,
                       changes=plan, cascadeDisabled=added, diskChanges=plugin_changes(want, disk_before))
        if apply_it:
            expected_states = body.get('expectedStates', {})
            expected_sha256 = body.get('expectedPluginsSha256')
            if (not isinstance(expected_states, dict)
                    or any(name not in before or type(state) is not bool
                           for name, state in expected_states.items())):
                return dict(res, applied=False, reason='invalidExpectedStates')
            mismatches = [name for name, state in expected_states.items() if before[name] != state]
            if mismatches:
                return dict(res, applied=False, reason='stalePluginStates', stateMismatches=mismatches)
            if expected_sha256 is not None and disk.digest != expected_sha256:
                return dict(res, applied=False, reason='stalePluginFile', pluginsSha256=disk.digest)
        views = [('memory', memory_active)]
        if needs_disk:
            views.append(('disk', disk_active))
        for source, active in views:
            conflicts = new_master_conflicts(names, active, projected_active(active, want), dependencies)
            if conflicts:
                return dict(res, applied=False, reason='pluginDependencyConflict',
                            dependencyConflicts=conflicts, dependencySource=source)
        if needs_disk:
            missing_markers = sorted(want.keys() - disk_before.keys())
            if missing_markers:
                return disk.missing(res, missing_markers, cascade)
            try:
                plan = cascade_native_order(plan, dependencies)
            except CycleError:
                return dict(res, applied=False, reason='pluginCascadeCycle')
            res['changes'] = plan

        if not apply_it:
            return res
        change = StateChange(names, dependencies, want, before, plan, memory_active, disk_active)
        return self._commit_states(body, pl, change, disk, res, cascade)

    def _commit_states(self, body, plugins, change, disk, res, cascade):
        root_id = path_key(disk.root)
        if 'expectedProfilePath' in body and body['expectedProfilePath'] != root_id:
            return dict(res, applied=False, reason='staleProfile')
        wanted = {n.lower(): v for n, v in change.wanted.items()}
        prepared = plugin_state_bytes(disk.raw, wanted, disk.decode, parsed=disk.lines)
        target = prepared[0]
        digest = hashlib.sha256(target).hexdigest()
        if 'expectedResultSha256' in body and digest != body['expectedResultSha256']:
            return dict(res, applied=False, reason='inverseUnrepresentable')
        if safe(self._profile_root) != root_id:
            return dict(res, applied=False, reason='staleProfile')
        recovery = None
        if change.plan or target != disk.raw:
            recovery = self._save_plugin_preimage(disk.root, disk.raw)
            res['recovery'] = recovery
        failure = self._apply_plugin_states(plugins, change, root_id)
        res.update(profile=disk.profile, profilePath=disk.root)
        inverse = dict(expectedProfilePath=root_id, expectedResultSha256=disk.digest,
                       expectedProfile=disk.profile, expectedInstance=self.ctx.instance_id)
        if failure:
            return self._native_failure(res, failure, change, disk, inverse, cascade)
        # A converged native retry can still require a disk edit.
        res['file'] = self.write_plugins_txt(wanted, root=disk.root, expected_sha256=disk.digest,
                                             recovery=recovery, prepared=prepared)
        if not res['file']['written'] or res['file'].get('notInFile'):
            res.update(applied=False, failed=True, partial=True, memoryApplied=bool(change.plan),
                       persisted=False, reason=res['file'].get('reason', 'persistence'),
                       error=i18n.t('err.pluginPersistence'), reconciliationRequired=True)
        else:
            res['persisted'] = True
        sample = self._state_readback(plugins, change.names, change.before, root_id)
        postimage = safe(lambda: file_sha256(disk.path))
        same_target = sample is not None and safe(self._profile_root) == root_id
        _, current, conflicts, peers, _, native_changed = change.assess(sample if same_target else None)
        matched = postimage == digest
        native_matches = conflicts == [] and current == projected_active(change.memory, change.wanted)
        if peers:
            res['nativePeerChanges'] = peers
        if conflicts is None or conflicts:
            res.update(dependencySource='memory', dependencyConflicts=conflicts)
        if not (same_target and matched and native_matches):
            saved_changed = postimage != disk.digest if postimage is not None else None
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
        res['undo'] = None
        plan = change.plan
        if plan:
            restore = {p['plugin']: p['from'] for p in (reversed(plan) if cascade else plan)}
            restored_bytes = plugin_state_bytes(target, {n.lower(): v for n, v in restore.items()}, disk.decode)[0]
            native_exact = native_matches and projected_active(current, restore) == change.memory
            if not plugin_state_inverse_allowed(same_target, matched, native_exact, restored_bytes == disk.raw):
                res['undoUnavailable'] = 'exactPreimageUnconfirmed'
            elif reverse_conflicts(change.names, change.dependencies, restore, current,
                                   projected_active(change.disk, change.wanted)):
                res['undoUnavailable'] = 'pluginDependencyConflict'
            else:
                res['undo'] = {'route': '/plugins/state', 'body': {
                    **inverse, 'set': restore, 'apply': True, 'expectedPluginsSha256': postimage,
                    'expectedStates': {p['plugin']: p['to'] for p in plan}}}
        elif target != disk.raw:
            res['undoUnavailable'] = 'nativeSavedPreimageMismatch'

        return res

    @staticmethod
    def _native_failure(res, failure, change, disk, inverse, cascade):
        """Offer an undo only for a known in-memory change and an intact preimage."""
        undo = failure['undo']
        native_known = all(row['after'] is not None for row in failure['nativeStates'].values())
        disk_after = safe(lambda: file_sha256(disk.path))
        disk_current = disk_after == disk.digest
        if not disk_current:
            failure.update(reconciliationRequired=True,
                           partial=True if disk_after is not None or failure['partial'] else None,
                           file={'path': disk.path, 'written': False,
                                 'sha256Before': disk.digest, 'sha256After': disk_after})
        if undo:
            saved_exact = all(disk.states[name] == change.before[name] for name in undo['body']['set'])
            if not plugin_state_inverse_allowed(failure['profileStillCurrent'], disk_current,
                                               native_known, saved_exact):
                failure.update(undo=None, undoUnavailable='exactPreimageUnconfirmed')
                undo = None
        if not native_known:
            failure['undoUnavailable'] = 'nativeStateUnconfirmed'
        if undo is not None:
            if cascade:
                restore = undo['body']['set']
                reversed_names = [entry['plugin'] for entry in reversed(change.plan)]
                undo['body']['set'] = {name: restore[name]
                                       for name in dict.fromkeys(reversed_names + list(restore))
                                       if name in restore}
            undo['body'].update(inverse, expectedPluginsSha256=disk.digest,
                                expectedStates={name: failure['nativeStates'][name]['after']
                                                for name in undo['body']['set']})
        return dict(res, **failure)

    def _state_readback(self, plugins, names, targets, root):
        """Sample targets then peers on the same profile, before and after persistence."""
        if safe(self._profile_root) != root:
            return None
        after = {name: safe(lambda: plugin_activation(plugins, name)) for name in targets}
        if safe(self._profile_root) != root:
            return None
        current, states = sampled_active(plugins, names, after)
        return (after, current, states) if safe(self._profile_root) == root else None

    def _apply_plugin_states(self, plugins, change, root):
        """Apply on Qt and report observed effects before allowing a file write."""
        names, dependencies = change.names, change.dependencies
        before, wanted = change.before, change.wanted
        import mobase
        dependents = dependent_index(dependencies)
        set_failed = None
        stopped, step_unknown = None, False
        profile_current = True
        for step in change.plan:
            if safe(self._profile_root) != root:
                profile_current = False
                break
            name = step['plugin']
            key = name.casefold()
            enabling = step['to']
            links = map(str.casefold, dependencies[key]) if enabling else dependents[key]
            observed_links = [safe(lambda: plugin_activation(plugins, names[other])) for other in links]
            if not plugin_state_step_allowed(enabling, all(x is True for x in observed_links),
                                             all(x is False for x in observed_links)):
                stopped = stopped or name
                step_unknown = step_unknown or None in observed_links
                continue
            if safe(self._profile_root) != root:
                profile_current = False
                break
            try:
                plugins.setState(name, mobase.PluginState.ACTIVE if enabling
                                 else mobase.PluginState.INACTIVE)
            except Exception:
                set_failed = name
                break
            observed = safe(lambda: plugin_activation(plugins, name))
            if observed != enabling:
                stopped = stopped or name
                step_unknown = step_unknown or observed is None

        sample = self._state_readback(plugins, names, before, root) if profile_current else None
        profile_current = sample is not None
        after, current, conflicts, peers, restore, changed = change.assess(sample)
        unknown = any(state is None for state in after.values())
        mismatches = [name for name, state in after.items() if state is not None and state != wanted[name]]
        unconfirmed = unknown or set_failed is not None or step_unknown or current is None
        if not unconfirmed and not mismatches and stopped is None and not conflicts and not peers:
            return None

        # A throwing setter can still change state. Only observed changes are reversible.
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
        elif result['undo'] and reverse_conflicts(names, dependencies, restore, current, change.disk):
            result.update(undo=None, undoUnavailable='pluginDependencyConflict')
        if stopped is not None:
            result['nativeStoppedAt'] = stopped
        return result

    @staticmethod
    def _save_plugin_preimage(root, contents):
        path = staged_bytes(root, contents, '.recovery', 'plugins.txt.mo2aibridge-')
        return {'path': path, 'sha256': hashlib.sha256(contents).hexdigest(), 'bytes': len(contents)}

    def write_plugins_txt(self, wanted, *, root=None, expected_sha256=None, recovery=None, prepared=None):
        """Persist only activation markers. MO2 refresh reloads these from disk.
        Reuse a prepared edit only after checking the exact source digest.
        """
        root = self.o.profile().absolutePath() if root is None else root
        path = os.path.join(root, 'plugins.txt')
        backup = path + '.bak'
        try:
            # Preserve CRLF and exact recovery bytes, including a possible BOM.
            with open(path, 'rb') as stream:
                original = stream.read()
            before_sha256 = hashlib.sha256(original).hexdigest()
            if expected_sha256 is not None and before_sha256 != expected_sha256:
                return {'written': False, 'path': path, 'reason': 'stalePluginFile',
                        'sha256Before': before_sha256}
            if prepared is None or expected_sha256 is None:
                prepared = plugin_state_bytes(
                    original, wanted, lambda raw: self._order_text(raw, system=True))
            contents, changed, missing, matches = prepared
        except Exception as exc:
            return {'written': False, 'error': str(exc), 'path': path}
        if missing or matches:
            # A converged retry must preserve the reversal bytes of the last actual
            # change. Missing entries are a validation failure, not a reason to save
            # unrelated lines or overwrite that backup.
            return {'written': not missing, 'path': path, 'changed': [],
                    'backup': backup if os.path.isfile(backup) else '',
                    'notInFile': missing, 'unchanged': True,
                    'sha256Before': before_sha256, 'sha256After': before_sha256}
        # Atomic replacement prevents torn writes. Keep a unique preimage even
        # after a subsequent operation replaces the conventional .bak alias.
        draft = None
        owns_recovery = recovery is None
        replaced = False
        try:
            if recovery is None:
                recovery = self._save_plugin_preimage(root, original)
            draft = staged_bytes(root, contents, '.new')
            if file_sha256(path) != before_sha256:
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
            alias = staged_bytes(root, original, '.bak.new')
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
            current, proposed = set(known), set(order)
            missing = sorted(current - proposed)
            extra = sorted(proposed - current)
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
        priorities = {n: pl.priority(n) for n in names}
        return {'order': sorted(names, key=priorities.__getitem__),
                'states': {n: bool(pl.state(n) & mobase.PluginState.ACTIVE) for n in names},
                'priorities': priorities,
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

        def guard_step(op='op.pluginOrder'):
            target()
            if self.guard.refusal(op):
                raise RuntimeError(i18n.t('err.orderPersistence'))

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

        def observe(final=False, diagnostic=False):
            target()
            memory = self._order_memory()
            result.update(after=memory['order'], statesAfter=memory['states'])
            same = memory['order'] == order and memory['states'] == result['statesBefore']
            if diagnostic:
                result['memoryApplied'] = same
            else:
                result['loadOrdersAfter'] = memory['loadOrders']
            disk = self._order_disk(state['root'], order, result['statesBefore'])
            result.update(filesAfter=disk, persisted=disk['verified'])
            if diagnostic:
                return
            memory_ok = same and sorted(memory['priorities'].values()) == list(range(len(order)))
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
            stop = self.busy_refusal('pluginOrder')
            if stop:
                result = stop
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
                recovery = staged_bytes(state['root'], original, '-' + name + '.recovery',
                                        '.mo2aibridge-order-')
                result['filesBefore'][name] = {'path': path, 'recovery': recovery,
                    'sha256': hashlib.sha256(original).hexdigest(), 'bytes': len(original)}
            guard_step()
            state.update(touched=True, phase='set-order')
            self.o.pluginList().setLoadOrder(order)
            current = self._order_memory()
            if current['order'] != order or current['states'] != memory['states']:
                raise RuntimeError(i18n.t('err.orderPersistence'))
            result['memoryApplied'] = True
            state['phase'] = 'native-write'
            guard_step()
            files_replaceable()
            feature.writePluginLists(self.o.pluginList())
            target()
            state['phase'] = 'disk-readback'
            result['filesAfter'] = self._order_disk(state['root'], order, memory['states'])
            result['persisted'] = result['filesAfter']['verified']
            if not result['persisted']:
                raise RuntimeError(i18n.t('err.orderPersistence'))
            state['phase'] = 'native-readback'
            guard_step()
            feature.readPluginLists(self.o.pluginList())
            observe()
            result['nativeRoundtripVerified'] = True
            state['phase'] = 'refresh'
            guard_step('op.refresh')
            wait = self.order_refresh.watch(self.o, 'err.orderCapability')
            guard_step('op.refresh')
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
                    self.run_main(lambda: observe(diagnostic=True))
                except Exception as read_error:
                    result['readbackError'] = str(read_error)
            return result
        finally:
            if wait is not None:
                self.order_refresh.release(wait)
