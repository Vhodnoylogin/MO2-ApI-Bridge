"""Preserve every unrelated profile byte while changing activation markers."""
from hashlib import sha256
from importlib import import_module
from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_mo2
fake_mo2.install()
import common

loadorder = import_module(common.NAME + '.loadorder')
services = import_module(common.NAME + '.services')


class StateBytes(unittest.TestCase):
    def host(self):
        fx = fake_mo2.Fixture()
        self.addCleanup(fx.cleanup)
        svc = services.Services(fx.organizer, lambda fn, timeout=None: fn(), 'README.md')
        svc.guard.refusal = lambda *_: None
        return fx, svc, fx.organizer.pluginList(), Path(fx.plugins_txt())

    def test_prepared_edit_is_reused_only_for_the_original_file(self):
        _, svc, plugins, path = self.host()
        plugins._masters = {}
        plugins.setState('Beta.esp', fake_mo2.PluginState.INACTIVE)
        path.write_bytes(b'Beta.esp\r\n')
        with patch.object(loadorder, 'plugin_state_bytes', wraps=loadorder.plugin_state_bytes) as edits, \
                patch.object(svc.loadorder, '_order_text', wraps=svc.loadorder._order_text) as decode:
            result = svc.plugins_state({'apply': True, 'set': {'Beta.esp': True}})
        self.assertTrue(result['applied'], result)
        self.assertEqual(edits.call_count, 2)
        self.assertEqual([call.args[0] for call in decode.call_args_list],
                         [b'Beta.esp\r\n', b'*Beta.esp\r\n'])
        self.assertEqual(path.read_bytes(), b'*Beta.esp\r\n')
        original = path.read_bytes()
        wanted = {'beta.esp': False}
        prepared = loadorder.plugin_state_bytes(original, wanted, bytes.decode)
        external = original + b'# external change\r\n'
        path.write_bytes(external)
        stale = svc.loadorder.write_plugins_txt(wanted, expected_sha256=sha256(original).hexdigest(),
                                                prepared=prepared)
        self.assertEqual(stale['reason'], 'stalePluginFile')
        self.assertEqual(path.read_bytes(), external)

    def test_failed_flush_leaves_no_truncated_recovery_or_draft(self):
        _, _, _, path = self.host()
        original = path.read_bytes()
        before = set(path.parent.iterdir())
        with patch.object(loadorder.os, 'fsync', side_effect=OSError('flush failed')):
            for suffix in ('.recovery', '.new', '.bak.new', '-plugins.txt.recovery'):
                with self.assertRaises(OSError):
                    loadorder.staged_bytes(path.parent, original, suffix)
                self.assertEqual(set(path.parent.iterdir()), before)
                self.assertEqual(path.read_bytes(), original)

    def test_rejected_master_skips_its_dependent_but_keeps_independent_progress(self):
        fx, svc, plugins, path = self.host()
        plugins.masters = lambda name: ['Alpha.esp'] if name == 'Beta.esp' else []
        import mobase
        set_state = plugins.setState
        calls = []
        def refuse_alpha(name, state):
            calls.append(name)
            if name != 'Alpha.esp':
                set_state(name, state)
        for name in ('Alpha.esp', 'Beta.esp', 'Gamma.esl'):
            set_state(name, mobase.PluginState.INACTIVE)
        path.write_bytes(b'Alpha.esp\r\nBeta.esp\r\nGamma.esl\r\n')
        original = path.read_bytes()
        with patch.object(plugins, 'setState', side_effect=refuse_alpha):
            result = svc.plugins_state({'apply': True, 'set': {
                'Beta.esp': True, 'Gamma.esl': True, 'Alpha.esp': True}})
        self.assertFalse(result['applied'])
        self.assertIn('Alpha.esp', calls)
        self.assertNotIn('Beta.esp', calls)
        self.assertIn('Gamma.esl', calls)
        self.assertEqual(path.read_bytes(), original)

    def test_setter_changing_unrequested_peer_refuses_write_and_inverse(self):
        for action in ('apply', 'refuse', 'raise', 'omitted-master'):
            with self.subTest(action=action):
                _, svc, plugins, path = self.host()
                if action == 'omitted-master':
                    # Disk Beta depends on the sampled Alpha omitted from this file.
                    plugins._masters = {'Beta.esp': ['Alpha.esp']}
                    path.write_bytes(b'*Beta.esp\r\n*Gamma.esl\r\n')
                original = path.read_bytes()
                setter = plugins.setState

                def interfere(name, state):
                    if action != 'refuse':
                        setter(name, state)
                    setter('Alpha.esp', fake_mo2.PluginState.INACTIVE)
                    if action == 'raise':
                        raise RuntimeError('after peer changed')

                with patch.object(plugins, 'setState', side_effect=interfere):
                    result = svc.plugins_state({'set': {'Gamma.esl': False}, 'apply': True})
                self.assertFalse(result['applied'])
                self.assertFalse(result['persisted'])
                self.assertTrue(result['memoryApplied'])
                self.assertTrue(result['partial'])
                self.assertTrue(result['reconciliationRequired'])
                self.assertEqual(result['nativePeerChanges'], {'Alpha.esp': {'before': True, 'after': False}})
                self.assertIsNone(result['undo'])
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(Path(result['recovery']['path']).read_bytes(), original)

    def test_unreadable_peer_cannot_confirm_an_unchanged_native_inventory(self):
        for changed_target in (False, True):
            with self.subTest(changed_target=changed_target):
                _, svc, plugins, path = self.host()
                original = path.read_bytes()
                setter, getter = plugins.setState, plugins.state

                def interfere(name, state):
                    if changed_target:
                        setter(name, state)
                    setter('Beta.esp', fake_mo2.PluginState.ACTIVE)

                def lose_peer(name):
                    if name == 'Beta.esp' and getter(name) == fake_mo2.PluginState.ACTIVE:
                        raise RuntimeError('peer no longer readable')
                    return getter(name)

                with (patch.object(plugins, 'setState', side_effect=interfere),
                      patch.object(plugins, 'state', side_effect=lose_peer)):
                    result = svc.plugins_state({'set': {'Alpha.esp': False}, 'apply': True})
                self.assertFalse(result['applied'])
                self.assertFalse(result['persisted'])
                self.assertEqual(getter('Beta.esp'), fake_mo2.PluginState.ACTIVE)
                self.assertIs(result['memoryApplied'], True if changed_target else None)
                self.assertIs(result['partial'], True if changed_target else None)
                self.assertTrue(result['reconciliationRequired'])
                self.assertIsNone(result['undo'])
                self.assertEqual(path.read_bytes(), original)

    def test_unreadable_peer_does_not_hide_another_observed_peer_change(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        setter, getter = plugins.setState, plugins.state

        def change_other_peer(_name, _state):
            setter('Beta.esp', fake_mo2.PluginState.ACTIVE)

        def lose_gamma(name):
            if name == 'Gamma.esl' and getter('Beta.esp') == fake_mo2.PluginState.ACTIVE:
                raise RuntimeError('peer no longer readable')
            return getter(name)

        with (patch.object(plugins, 'setState', side_effect=change_other_peer),
              patch.object(plugins, 'state', side_effect=lose_gamma)):
            result = svc.plugins_state({'set': {'Alpha.esp': False}, 'apply': True})
        self.assertFalse(result['applied'])
        self.assertFalse(result['persisted'])
        self.assertEqual(result['reason'], 'nativeStateUnconfirmed')
        self.assertEqual(result.get('nativePeerChanges'), {'Beta.esp': {'before': False, 'after': True}})
        self.assertTrue(result['memoryApplied'])
        self.assertTrue(result['partial'])
        self.assertIsNone(result['undo'])
        self.assertEqual(path.read_bytes(), original)

    def test_refusing_native_setter_can_still_change_the_saved_file(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        external = original + b'# native write\r\n'

        def change_file(_name, _state):
            path.write_bytes(external)

        with patch.object(plugins, 'setState', side_effect=change_file):
            result = svc.plugins_state({'set': {'Alpha.esp': False}, 'apply': True})
        self.assertFalse(result['applied'])
        self.assertFalse(result['persisted'])
        self.assertFalse(result['memoryApplied'])
        self.assertTrue(result['partial'])
        self.assertTrue(result['reconciliationRequired'])
        self.assertFalse(result['file']['written'])
        self.assertEqual(result['file']['sha256After'], sha256(external).hexdigest())
        self.assertIsNone(result['undo'])
        self.assertEqual(path.read_bytes(), external)
        self.assertEqual(Path(result['recovery']['path']).read_bytes(), original)

    def test_peer_drift_during_persistence_preserves_disk_evidence(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        write = loadorder.LoadOrder.write_plugins_txt

        def change_peer(order, *args, **kwargs):
            result = write(order, *args, **kwargs)
            plugins.setState('Beta.esp', fake_mo2.PluginState.ACTIVE)
            return result

        with patch.object(loadorder.LoadOrder, 'write_plugins_txt', change_peer):
            result = svc.plugins_state({'set': {'Gamma.esl': False}, 'apply': True})
        self.assertFalse(result['applied'])
        self.assertTrue(result['persisted'])
        self.assertTrue(result['reconciliationRequired'])
        self.assertEqual(result['nativePeerChanges'], {'Beta.esp': {'before': False, 'after': True}})
        self.assertIsNone(result['undo'])
        self.assertEqual(path.read_bytes(), original.replace(b'*Gamma.esl', b'Gamma.esl'))
        self.assertEqual(Path(result['recovery']['path']).read_bytes(), original)

    def test_unreadable_peer_after_persistence_reports_unconfirmed_native_state(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        write = loadorder.LoadOrder.write_plugins_txt
        getter = plugins.state
        file_written = False

        def write_then_lose_peer(order, *args, **kwargs):
            nonlocal file_written
            result = write(order, *args, **kwargs)
            file_written = True
            return result

        def read_state(name):
            if file_written and name == 'Beta.esp':
                raise RuntimeError('peer no longer readable')
            return getter(name)

        with (patch.object(loadorder.LoadOrder, 'write_plugins_txt', write_then_lose_peer),
              patch.object(plugins, 'state', side_effect=read_state)):
            result = svc.plugins_state({'set': {'Gamma.esl': False}, 'apply': True})
        self.assertFalse(result['applied'])
        self.assertTrue(result['persisted'])
        self.assertTrue(result['memoryApplied'])
        self.assertTrue(result['partial'])
        self.assertTrue(result['reconciliationRequired'])
        self.assertEqual(result.get('reason'), 'nativeStateUnconfirmed')
        self.assertIsNone(result['undo'])
        self.assertEqual(path.read_bytes(), original.replace(b'*Gamma.esl', b'Gamma.esl'))
        self.assertEqual(Path(result['recovery']['path']).read_bytes(), original)

    def test_setter_breaking_an_adjacent_edge_cannot_trigger_persistence(self):
        for target, desired, peer, side_effect in (
                ('Beta.esp', True, 'Alpha.esp', fake_mo2.PluginState.INACTIVE),
                ('Alpha.esp', False, 'Beta.esp', fake_mo2.PluginState.ACTIVE)):
            with self.subTest(target=target):
                _, svc, plugins, path = self.host()
                plugins._masters = {'Beta.esp': ['Alpha.esp']}
                original = path.read_bytes()
                setter = plugins.setState

                def interfere(name, state):
                    setter(name, state)
                    setter(peer, side_effect)

                with patch.object(plugins, 'setState', side_effect=interfere):
                    result = svc.plugins_state({'set': {target: desired}, 'apply': True})
                self.assertFalse(result['applied'])
                self.assertTrue(result['reconciliationRequired'])
                self.assertFalse(result['persisted'])
                self.assertEqual(result['dependencyConflicts'][0]['plugin'], 'Beta.esp')
                self.assertEqual(path.read_bytes(), original)
                self.assertIsNone(result['undo'])

    def test_repair_does_not_offer_to_break_the_same_dependency_again(self):
        for plugin, master, change in (
                ('Gamma.esl', 'Beta.esp', {'Beta.esp': True}),
                ('Gamma.esl', 'Missing.esm', {'Gamma.esl': False})):
            for fail in (False, True):
                with self.subTest(master=master, failing_setter=fail):
                    _, svc, plugins, path = self.host()
                    plugins._masters = {plugin: [master]}
                    original = path.read_bytes()
                    setter = plugins.setState

                    def repair(name, state):
                        setter(name, state)
                        if fail:
                            raise RuntimeError('after native repair')

                    with patch.object(plugins, 'setState', side_effect=repair):
                        result = svc.plugins_state({'set': change, 'apply': True})
                    self.assertEqual(result['applied'], not fail)
                    self.assertIsNone(result['undo'])
                    self.assertEqual(result['undoUnavailable'], 'pluginDependencyConflict')
                    self.assertEqual(Path(result['recovery']['path']).read_bytes(), original)

    def test_disk_only_repair_withholds_inverse_even_with_safe_memory(self):
        _, svc, plugins, path = self.host()
        plugins._masters = {'Gamma.esl': ['Beta.esp']}
        plugins.setState('Gamma.esl', fake_mo2.PluginState.INACTIVE)
        result = svc.plugins_state({'set': {'Beta.esp': True}, 'apply': True})
        self.assertTrue(result['persisted'])
        self.assertIsNone(result['undo'])
        self.assertEqual(result['undoUnavailable'], 'pluginDependencyConflict')

    def test_disappearing_peer_stops_write_and_preserves_original_file(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        plugins._masters = {'Beta.esp': ['Alpha.esp']}
        setter = plugins.setState

        def lose_peer(name, state):
            setter(name, state)
            plugins._visible.remove('Alpha.esp')

        with patch.object(plugins, 'setState', side_effect=lose_peer):
            result = svc.plugins_state({'set': {'Beta.esp': True}, 'apply': True})
        self.assertFalse(result['applied'])
        self.assertIsNone(result['dependencyConflicts'])
        self.assertTrue(result['reconciliationRequired'])
        self.assertIsNone(result['undo'])
        self.assertEqual(path.read_bytes(), original)

    def test_recheck_links_after_profile_write(self):
        _, svc, plugins, path = self.host()
        plugins._masters = {'Beta.esp': ['Alpha.esp']}
        write = loadorder.LoadOrder.write_plugins_txt

        def changed_after_save(order, *args, **kwargs):
            result = write(order, *args, **kwargs)
            plugins.setState('Alpha.esp', fake_mo2.PluginState.INACTIVE)
            return result

        with patch.object(loadorder.LoadOrder, 'write_plugins_txt', changed_after_save):
            result = svc.plugins_state({'set': {'Beta.esp': True}, 'apply': True})
        self.assertFalse(result['applied'])
        self.assertTrue(result['persisted'])
        self.assertTrue(result['reconciliationRequired'])
        self.assertIsNone(result['undo'])

    def test_master_inventory_read_once_per_apply(self):
        for cascade in (False, True):
            with self.subTest(cascade=cascade):
                _, svc, plugins, _ = self.host()
                with patch.object(plugins, 'masters', wraps=plugins.masters) as read:
                    result = svc.plugins_state({'set': {'Alpha.esp': False},
                                                'apply': True, 'cascade': cascade})
                self.assertTrue(result['applied'])
                self.assertCountEqual([call.args[0] for call in read.call_args_list], plugins.pluginNames())

    def test_missing_saved_marker_never_invokes_setter(self):
        _, svc, plugins, path = self.host()
        path.write_bytes(b'*Alpha.esp\r\n')
        with patch.object(plugins, 'setState', wraps=plugins.setState) as setter:
            result = svc.plugins_state({'apply': True, 'set': {'Beta.esp': True}})
        self.assertFalse(result['applied'])
        setter.assert_not_called()

    def test_mixed_before_states_withhold_inverse_and_keep_exact_snapshot(self):
        _, svc, plugins, path = self.host()
        with patch.object(plugins, 'masters', return_value=[]):
            for initially_enabled in (False, True):
                import mobase
                plugins.setState('Alpha.esp', mobase.PluginState.ACTIVE if initially_enabled
                                 else mobase.PluginState.INACTIVE)
                marker = b'' if initially_enabled else b'*'
                saved = marker + b'Alpha.esp\r\nBeta.esp\r\nGamma.esl\r\n'
                path.write_bytes(saved)
                result = svc.plugins_state({'apply': True, 'set': {'Alpha.esp': not initially_enabled}})
                self.assertTrue(result['applied'])
                self.assertIsNone(result['undo'])
                self.assertEqual(Path(result['recovery']['path']).read_bytes(), saved)
    def test_refused_native_state_cannot_be_persisted_as_success(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        set_state = plugins.setState

        def refuse_one(name, state):
            if name != 'Alpha.esp':
                set_state(name, state)

        with patch.object(plugins, 'setState', side_effect=refuse_one):
            result = svc.plugins_state({'set': {'Alpha.esp': False, 'Beta.esp': True},
                                        'apply': True})

        self.assertFalse(result['applied'])
        self.assertEqual(result['reason'], 'nativeStateMismatch')
        self.assertTrue(result['partial'])
        self.assertTrue(result['reconciliationRequired'])
        self.assertFalse(result['persisted'])
        self.assertEqual(result['nativeMismatches'], ['Alpha.esp'])
        self.assertEqual(result['undo']['body']['set'], {'Beta.esp': False})
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(Path(str(path) + '.bak').exists())

    def test_apply_refuses_full_batch_if_any_plugin_is_unknown(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        for states in ({'Missing.esp': True}, {'Alpha.esp': False, 'Missing.esp': True}):
            with (self.subTest(states=states),
                  patch.object(plugins, 'setState', wraps=plugins.setState) as native):
                preview = svc.plugins_state({'set': states})
                self.assertEqual(preview['unknown'], ['Missing.esp'])
                result = svc.plugins_state({'set': states, 'apply': True})
                self.assertFalse(result['applied'])
                self.assertEqual(result['reason'], 'unknownPlugins')
                self.assertEqual(result['unknown'], preview['unknown'])
                self.assertEqual(result['changes'], preview['changes'])
                native.assert_not_called()
                self.assertEqual(path.read_bytes(), original)
                self.assertFalse(Path(str(path) + '.bak').exists())

    def test_projected_inactive_master_refuses_before_writes_and_replays(self):
        _, svc, plugins, path = self.host()
        plugins._masters['Gamma.esl'] = ['aLPHa.eSp']
        original = path.read_bytes()
        before_files = sorted(path.parent.iterdir())
        changes = {'Alpha.esp': False, 'Beta.esp': True}
        preview = svc.plugins_state({'set': changes})
        self.assertEqual(preview['reason'], 'pluginDependencyConflict')
        self.assertEqual(preview['dependencyConflicts'], [
            {'plugin': 'Gamma.esl', 'master': 'Alpha.esp', 'reason': 'inactiveMaster'}])

        body = {'set': changes, 'apply': True, 'idempotencyKey': 'blocked-master',
                'expectedServerBootId': svc.ctx.boot_id}
        invoke = svc.ctx.operations.invoke
        with patch.object(plugins, 'setState', wraps=plugins.setState) as native:
            code, result = invoke('/plugins/state', body, svc.plugins_state)
            with patch.object(plugins, 'masters', wraps=plugins.masters) as masters:
                replay_code, replay = invoke('/plugins/state', body, svc.plugins_state)
                masters.assert_not_called()
            native.assert_not_called()
        self.assertEqual((code, replay_code), (200, 200))
        self.assertEqual(result, replay)
        self.assertEqual(result['operation']['state'], 'refused')
        self.assertFalse(result['applied'])
        self.assertEqual(result['dependencyConflicts'], preview['dependencyConflicts'])
        self.assertEqual(result['changes'], preview['changes'])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(sorted(path.parent.iterdir()), before_files)

    def test_activating_plugin_with_missing_master_refuses_full_batch(self):
        _, svc, plugins, path = self.host()
        plugins._masters['Beta.esp'] = ['Missing.esm']
        original = path.read_bytes()
        with patch.object(plugins, 'setState', wraps=plugins.setState) as native:
            result = svc.plugins_state({'set': {'Alpha.esp': False, 'Beta.esp': True},
                                        'apply': True})
            native.assert_not_called()
        self.assertFalse(result['applied'])
        self.assertEqual(result['reason'], 'pluginDependencyConflict')
        self.assertEqual(result['dependencyConflicts'], [
            {'plugin': 'Beta.esp', 'master': 'Missing.esm', 'reason': 'missingMaster'}])
        self.assertEqual(path.read_bytes(), original)

    def test_dependency_validation_allows_repairs_and_whole_batch_transitions(self):
        _, svc, plugins, path = self.host()
        plugins._masters.update({'Alpha.esp': ['Missing.esm'], 'Gamma.esl': ['BeTa.esp']})
        original = path.read_bytes()
        for states in ({'Beta.esp': True},
                       {'Beta.esp': False, 'Gamma.esl': False},
                       {'Gamma.esl': True, 'Beta.esp': True}):
            with self.subTest(states=states):
                result = svc.plugins_state({'set': states, 'apply': True})
                self.assertTrue(result['applied'], result)
                self.assertTrue(result['persisted'], result)
        self.assertEqual(path.read_bytes(), original.replace(b'\r\nBeta.esp', b'\r\n*Beta.esp'))

    def test_unavailable_native_dependency_evidence_refuses_before_writes(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        with (patch.object(plugins, 'masters', side_effect=RuntimeError('native getter failed')),
              patch.object(plugins, 'setState', wraps=plugins.setState) as native):
            result = svc.plugins_state({'set': {'Alpha.esp': False}, 'apply': True})
            native.assert_not_called()
        self.assertFalse(result['applied'])
        self.assertEqual(result['reason'], 'pluginDependenciesUnconfirmed')
        self.assertIsNone(result['dependencyConflicts'])
        self.assertEqual(path.read_bytes(), original)
    def test_setter_exception_keeps_observed_changes_and_keyed_failure(self):
        for failing_setter_changed_state in (False, True):
            with self.subTest(failing_setter_changed_state=failing_setter_changed_state):
                fx, svc, plugins, path = self.host()
                original = path.read_bytes()
                setter = plugins.setState

                def set_state(name, state):
                    if name != 'Beta.esp' or failing_setter_changed_state:
                        setter(name, state)
                    if name == 'Beta.esp':
                        raise RuntimeError('native setter failed')

                body = {'set': {'Alpha.esp': False, 'Beta.esp': True, 'Gamma.esl': False},
                        'apply': True, 'idempotencyKey': 'failed-state',
                        'expectedServerBootId': svc.ctx.boot_id}
                with patch.object(plugins, 'setState', side_effect=set_state) as native:
                    invoke = svc.ctx.operations.invoke
                    code, result = invoke('/plugins/state', body, svc.plugins_state)
                    retry_code, retry = invoke('/plugins/state', body, svc.plugins_state)
                    self.assertEqual([call.args[0] for call in native.call_args_list],
                                     ['Alpha.esp', 'Beta.esp'])

                self.assertEqual((code, retry_code), (500, 500))
                self.assertEqual(retry, result)
                self.assertEqual(result['operation']['state'], 'failed')
                self.assertEqual(result['reason'], 'nativeStateUnconfirmed')
                self.assertEqual(result['nativeSetFailed'], 'Beta.esp')
                self.assertEqual(result['nativeStates']['Beta.esp'],
                                 {'before': False, 'after': failing_setter_changed_state})
                self.assertEqual(result['nativeMismatches'],
                                 ['Gamma.esl'] if failing_setter_changed_state
                                 else ['Beta.esp', 'Gamma.esl'])
                self.assertTrue(result['partial'])
                self.assertTrue(result['memoryApplied'])
                self.assertTrue(result['reconciliationRequired'])
                self.assertFalse(result['applied'])
                self.assertFalse(result['persisted'])
                restore = {'Alpha.esp': True}
                if failing_setter_changed_state:
                    restore['Beta.esp'] = False
                undo = result['undo']['body']
                self.assertEqual(undo['set'], restore)
                self.assertEqual(undo['expectedProfile'], path.parent.name)
                self.assertEqual(undo['expectedInstance'], svc.ctx.instance_id)
                self.assertEqual(result['profile'], path.parent.name)
                self.assertEqual(Path(result['profilePath']), path.parent)
                with patch.object(fx.organizer, '_profile', 'Second'):
                    with self.assertRaises(ValueError):
                        svc.plugins_state(undo)
                self.assertEqual(path.read_bytes(), original)
                self.assertFalse(Path(str(path) + '.bak').exists())

    def test_unknown_native_readback_cannot_confirm_inactive_or_discard_other_evidence(self):
        for missing in (False, True):
            with self.subTest(missing=missing):
                _, svc, plugins, path = self.host()
                original = path.read_bytes()
                getter, setter = plugins.state, plugins.setState
                writing = False

                def set_state(name, state):
                    nonlocal writing
                    writing = True
                    setter(name, state)

                def state(name):
                    if writing and name == 'Alpha.esp':
                        if missing:
                            return fake_mo2.PluginState.MISSING
                        raise RuntimeError('native getter failed')
                    return getter(name)

                with (patch.object(plugins, 'setState', side_effect=set_state),
                      patch.object(plugins, 'state', side_effect=state)):
                    result = svc.plugins_state({'set': {'Alpha.esp': False, 'Beta.esp': not missing},
                                                'apply': True})
                self.assertEqual(result['reason'], 'nativeStateUnconfirmed')
                self.assertIsNone(result['nativeSetFailed'])
                self.assertEqual(result['nativeStates'], {'Alpha.esp': {'before': True, 'after': None},
                                                          'Beta.esp': {'before': False, 'after': not missing}})
                self.assertEqual(result['nativeMismatches'], [])
                self.assertFalse(result['applied'])
                self.assertFalse(result['persisted'])
                self.assertTrue(result['reconciliationRequired'])
                if missing:
                    self.assertIsNone(result['partial'])
                    self.assertIsNone(result['memoryApplied'])
                    self.assertIsNone(result['undo'])
                else:
                    self.assertTrue(result['partial'])
                    self.assertTrue(result['memoryApplied'])
                    self.assertIsNone(result['undo'])
                    self.assertEqual(result['undoUnavailable'], 'nativeStateUnconfirmed')
                    self.assertEqual(Path(result['recovery']['path']).read_bytes(), original)
                self.assertEqual(path.read_bytes(), original)
                self.assertFalse(Path(str(path) + '.bak').exists())

    def test_profile_switch_stops_remaining_setters_and_preserves_both_files(self):
        fx, svc, plugins, path = self.host()
        other = path.parent.parent / 'Second' / path.name
        other.write_bytes(b'# Second profile\r\n' + path.read_bytes())
        untouched = {file: file.read_bytes() for file in (path, other)}
        setter = plugins.setState

        def switch_profile(name, state):
            setter(name, state)
            fx.organizer._profile = 'Second'

        body = {'set': {'Alpha.esp': False, 'Beta.esp': True}, 'apply': True,
                'expectedProfile': path.parent.name}
        with patch.object(plugins, 'setState', side_effect=switch_profile) as native:
            result = svc.plugins_state(body)
        native.assert_called_once_with('Alpha.esp', fake_mo2.PluginState.INACTIVE)
        self.assertEqual(result['reason'], 'nativeStateUnconfirmed')
        self.assertFalse(result['profileStillCurrent'])
        self.assertEqual(result['profile'], path.parent.name)
        self.assertFalse(result['applied'])
        self.assertTrue(result['reconciliationRequired'])
        self.assertEqual(result['nativeStates'], {'Alpha.esp': {'before': True, 'after': None},
                                                  'Beta.esp': {'before': False, 'after': None}})
        self.assertIsNone(result['undo'])
        for file, original in untouched.items():
            self.assertEqual(file.read_bytes(), original)
            self.assertFalse(Path(str(file) + '.bak').exists())

    def test_only_markers_change_with_bom_mixed_endings_and_blank_lines(self):
        original = b'\xef\xbb\xbf*Alpha.esp\r\n# comment\nBeta.esp\r\n\r\n'
        changed, done, missing, matches = loadorder.plugin_state_bytes(
            original, {'alpha.esp': False, 'beta.esp': True}, lambda b: b.decode('utf-8'))
        self.assertEqual(changed, b'\xef\xbb\xbfAlpha.esp\r\n# comment\n*Beta.esp\r\n\r\n')
        self.assertEqual(done, {'alpha.esp', 'beta.esp'})
        self.assertEqual(missing, [])
        self.assertFalse(matches)

    def test_unknown_undecodable_names_and_missing_final_newline_are_preserved(self):
        original = b'*Alpha.esp\r\n' + 'Тест.esp'.encode('cp1251')
        changed, _, _, _ = loadorder.plugin_state_bytes(
            original, {'alpha.esp': False}, lambda b: b.decode('utf-8'))
        self.assertEqual(changed, original[1:])

    def test_host_codec_matches_non_ascii_requested_name(self):
        original = 'Тест.esp\r\n'.encode('cp1251')
        changed, done, missing, matches = loadorder.plugin_state_bytes(
            original, {'тест.esp': True}, lambda b: b.decode('cp1251'))
        self.assertEqual(changed, b'*' + original)
        self.assertEqual(done, {'тест.esp'})
        self.assertEqual(missing, [])
        self.assertFalse(matches)

    def test_utf8_bom_overrides_host_codec_for_all_names(self):
        original = b'\xef\xbb\xbf' + 'Тест.esp\r\nДругой.esp\n'.encode('utf-8')
        changed, done, missing, _ = loadorder.plugin_state_bytes(
            original, {'тест.esp': True, 'другой.esp': True}, lambda b: b.decode('cp1251'))
        self.assertEqual(changed, b'\xef\xbb\xbf' + '*Тест.esp\r\n*Другой.esp\n'.encode('utf-8'))
        self.assertEqual(done, {'тест.esp', 'другой.esp'})
        self.assertEqual(missing, [])

    def test_native_decoder_is_used_once_for_a_whole_valid_file(self):
        decode = unittest.mock.Mock(side_effect=lambda raw: raw.decode('utf-8'))
        original = b'*Alpha.esp\r\nBeta.esp\r\n'
        changed, _, _, _ = loadorder.plugin_state_bytes(original, {'beta.esp': True}, decode)
        self.assertEqual(changed, b'*Alpha.esp\r\n*Beta.esp\r\n')
        self.assertEqual(decode.call_count, 1)

    def test_atomic_writer_keeps_exact_original_in_backup_and_other_names(self):
        fx = fake_mo2.Fixture()
        self.addCleanup(fx.cleanup)
        svc = services.Services(fx.organizer, lambda fn, timeout=None: fn(), 'README.md')
        path = Path(fx.organizer.profile().absolutePath()) / 'plugins.txt'
        original = b'*Alpha.esp\r\n' + 'Тест.esp\r\n'.encode('cp1251') + b'\r\n'
        path.write_bytes(original)
        with patch.object(svc.loadorder, '_order_text', side_effect=lambda raw, system=False:
                          raw.decode('cp1251')):
            result = svc.loadorder.write_plugins_txt({'alpha.esp': False, 'тест.esp': False})
            self.assertTrue(result['written'])
            self.assertEqual(result['changed'], ['alpha.esp'])
            self.assertEqual(path.read_bytes(), original[1:])
            self.assertEqual(Path(result['backup']).read_bytes(), original)
            retry = svc.loadorder.write_plugins_txt({'alpha.esp': False})
            self.assertTrue(retry['unchanged'])
            self.assertEqual(Path(result['backup']).read_bytes(), original)

    def test_successive_writes_keep_recovery_and_allow_guarded_reverse_order(self):
        fx, svc, plugins, path = self.host()
        original = path.read_bytes()
        first = svc.plugins_state({'set': {'Alpha.esp': False}, 'apply': True})
        off = path.read_bytes()
        second = svc.plugins_state({'set': {'Beta.esp': True}, 'apply': True})
        self.assertTrue(first['persisted'] and second['persisted'])
        second_output = path.read_bytes()

        for result, saved in ((first, original), (second, off)):
            receipt = result['file']['recovery']
            self.assertEqual(Path(receipt['path']).read_bytes(), saved)
            self.assertEqual(receipt['sha256'], sha256(saved).hexdigest())
        self.assertNotEqual(first['file']['recovery']['path'], second['file']['recovery']['path'])
        self.assertEqual(path.with_suffix('.txt.bak').read_bytes(), off)
        reverse = first['undo']['body']
        with (patch.object(plugins, 'setState', wraps=plugins.setState) as native,
              patch.object(fx.organizer, '_profile', 'Second')):
            with self.assertRaises(ValueError):
                svc.plugins_state(reverse)
            native.assert_not_called()
        with patch.object(plugins, 'setState', wraps=plugins.setState) as native:
            refused = svc.plugins_state(reverse)
            self.assertFalse(refused['applied'])
            self.assertEqual(refused['reason'], 'stalePluginFile')
            self.assertEqual(path.read_bytes(), second_output)
            native.assert_not_called()

        self.assertTrue(svc.plugins_state(second['undo']['body'])['persisted'])
        self.assertEqual(path.read_bytes(), off)
        self.assertTrue(svc.plugins_state(reverse)['persisted'])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(Path(first['file']['recovery']['path']).read_bytes(), original)

    def test_undo_rejects_new_live_state_even_when_file_fingerprint_matches(self):
        _, svc, plugins, path = self.host()
        first = svc.plugins_state({'set': {'Alpha.esp': False}, 'apply': True})
        on_disk = path.read_bytes()
        plugins.setState('Alpha.esp', fake_mo2.PluginState.ACTIVE)
        with patch.object(plugins, 'setState', wraps=plugins.setState) as native:
            refused = svc.plugins_state(first['undo']['body'])
            native.assert_not_called()
        self.assertFalse(refused['applied'])
        self.assertEqual(refused['reason'], 'stalePluginStates')
        self.assertEqual(refused['stateMismatches'], ['Alpha.esp'])
        self.assertEqual(path.read_bytes(), on_disk)

    def test_guarded_write_detects_disk_edit_after_the_first_snapshot(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        concurrent = original + b'# external edit\r\n'
        setter = plugins.setState

        def external_edit(name, state):
            setter(name, state)
            path.write_bytes(concurrent)

        with patch.object(plugins, 'setState', side_effect=external_edit):
            result = svc.plugins_state({'set': {'Alpha.esp': False}, 'apply': True,
                                        'expectedPluginsSha256': sha256(original).hexdigest()})
        self.assertFalse(result['applied'])
        self.assertTrue(result['partial'])
        self.assertEqual(result['reason'], 'stalePluginFile')
        self.assertEqual(path.read_bytes(), concurrent)
        self.assertIsNone(result['undo'])
        self.assertEqual(result['undoUnavailable'], 'exactPreimageUnconfirmed')
        self.assertEqual(Path(result['recovery']['path']).read_bytes(), original)
        self.assertFalse(path.with_suffix('.txt.bak').exists())

    def test_disk_reconciliation_cannot_break_an_edge_already_broken_in_memory(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        plugins._masters = {'Gamma.esl': ['Alpha.esp']}
        plugins.setState('Alpha.esp', fake_mo2.PluginState.INACTIVE)
        with patch.object(plugins, 'setState', wraps=plugins.setState) as native:
            result = svc.plugins_state({'set': {'Alpha.esp': False}, 'apply': True})
            native.assert_not_called()
        self.assertFalse(result['applied'])
        self.assertEqual(result['changes'], [])
        self.assertEqual(result['dependencySource'], 'disk')
        self.assertEqual(result['dependencyConflicts'], [
            {'plugin': 'Gamma.esl', 'master': 'Alpha.esp', 'reason': 'inactiveMaster'}])
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(path.with_suffix('.txt.bak').exists())

    def test_cascade_preview_keyed_apply_and_undo_include_transitive_dependents(self):
        fx, svc, plugins, path = self.host()
        Path(fx.mod_path('Alpha Mod'), 'Peer.esp').touch()
        original = path.read_bytes().replace(b'\r\nBeta.esp', b'\r\n*Beta.esp') + b'*Peer.esp\r\n'
        path.write_bytes(original)
        plugins._load_file()
        plugins._masters = {'Beta.esp': ['aLPHa.eSp'], 'Gamma.esl': ['Beta.esp']}
        body = {'set': {'Alpha.esp': False}, 'cascade': True}
        order = ['Gamma.esl', 'Beta.esp', 'Alpha.esp']
        apply_body = dict(body, apply=True, idempotencyKey='cascade-off',
                          expectedServerBootId=svc.ctx.boot_id)

        with patch.object(plugins, 'setState', wraps=plugins.setState) as native:
            preview = svc.plugins_state(body)
            self.assertFalse(preview['applied'])
            self.assertCountEqual(preview['cascadeDisabled'], ['Beta.esp', 'Gamma.esl'])
            self.assertEqual([change['plugin'] for change in preview['changes']], order)
            self.assertCountEqual(preview['diskChanges'], preview['changes'])
            self.assertEqual(path.read_bytes(), original)
            native.assert_not_called()

            invoke = svc.ctx.operations.invoke
            code, result = invoke('/plugins/state', apply_body, svc.plugins_state)
            retry_code, replay = invoke('/plugins/state', apply_body, svc.plugins_state)
            self.assertEqual((code, retry_code), (200, 200))
            self.assertEqual(replay, result)
            self.assertTrue(result['applied'])
            self.assertTrue(result['persisted'])
            self.assertEqual(result['changes'], preview['changes'])
            self.assertEqual(result['diskChanges'], preview['diskChanges'])
            self.assertEqual([call.args[0] for call in native.call_args_list], order)

        expected = original
        for name in order:
            self.assertEqual(plugins.state(name), fake_mo2.PluginState.INACTIVE)
            expected = expected.replace(b'*' + name.encode(), name.encode())
        self.assertEqual(plugins.state('Peer.esp'), fake_mo2.PluginState.ACTIVE)
        self.assertEqual(path.read_bytes(), expected)
        self.assertEqual(Path(result['file']['recovery']['path']).read_bytes(), original)
        undo = result['undo']['body']
        self.assertEqual(undo['expectedStates'], dict.fromkeys(order, False))
        self.assertEqual(undo['set'], dict.fromkeys(order, True))
        self.assertTrue(svc.plugins_state(undo)['persisted'])
        self.assertEqual(path.read_bytes(), original)

    def test_cascade_can_reconcile_only_disk_when_live_chain_was_already_disabled(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        plugins._masters = {'Gamma.esl': ['Alpha.esp']}
        for name in ('Alpha.esp', 'Gamma.esl'):
            plugins.setState(name, fake_mo2.PluginState.INACTIVE)
        body = {'set': {'Alpha.esp': False}, 'cascade': True}
        with patch.object(plugins, 'setState', wraps=plugins.setState) as native:
            preview = svc.plugins_state(body)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(preview['changes'], [])
            self.assertEqual(preview['cascadeDisabled'], ['Gamma.esl'])
            self.assertCountEqual(preview['diskChanges'], [
                {'plugin': name, 'from': True, 'to': False} for name in ('Alpha.esp', 'Gamma.esl')])
            result = svc.plugins_state(dict(body, apply=True))
            native.assert_not_called()
        self.assertTrue(result['persisted'])
        self.assertEqual(result['diskChanges'], preview['diskChanges'])
        self.assertEqual(path.read_bytes(), original.replace(b'*Alpha.esp', b'Alpha.esp')
                         .replace(b'*Gamma.esl', b'Gamma.esl'))
        self.assertEqual(Path(result['file']['recovery']['path']).read_bytes(), original)

    def test_cascade_does_not_join_edges_that_were_never_satisfied_in_one_view(self):
        _, svc, plugins, path = self.host()
        original = (path.read_bytes().replace(b'\r\nBeta.esp', b'\r\n*Beta.esp')
                    .replace(b'\r\n*Gamma.esl', b'\r\nGamma.esl'))
        path.write_bytes(original)
        plugins._load_file()
        plugins._masters = {'Beta.esp': ['Alpha.esp'], 'Gamma.esl': ['Beta.esp']}
        plugins.setState('Beta.esp', fake_mo2.PluginState.INACTIVE)
        plugins.setState('Gamma.esl', fake_mo2.PluginState.ACTIVE)

        result = svc.plugins_state({'set': {'Alpha.esp': False}, 'cascade': True, 'apply': True})
        self.assertTrue(result['persisted'])
        self.assertEqual(result['cascadeDisabled'], ['Beta.esp'])
        self.assertEqual(plugins.state('Gamma.esl'), fake_mo2.PluginState.ACTIVE)
        self.assertEqual(path.read_bytes(), original.replace(b'*Alpha.esp', b'Alpha.esp')
                         .replace(b'*Beta.esp', b'Beta.esp'))

    def test_cascade_rejects_explicitly_kept_dependent_before_mutation(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        plugins._masters = {'Gamma.esl': ['Alpha.esp']}
        body = {'set': {'Alpha.esp': False, 'Gamma.esl': True}, 'cascade': True}
        with patch.object(plugins, 'setState', wraps=plugins.setState) as native:
            for apply in (False, True):
                with self.subTest(apply=apply):
                    result = svc.plugins_state(dict(body, apply=apply))
                    self.assertFalse(result['applied'])
                    self.assertEqual(result['reason'], 'pluginDependencyConflict')
            native.assert_not_called()
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(path.with_suffix('.txt.bak').exists())

    def test_cascade_refuses_a_native_cycle_before_mutation(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes()
        plugins._masters = {'Alpha.esp': ['Gamma.esl'], 'Gamma.esl': ['Alpha.esp']}
        with patch.object(plugins, 'setState', wraps=plugins.setState) as native:
            result = svc.plugins_state({'set': {'Alpha.esp': False}, 'cascade': True,
                                        'apply': True})
            native.assert_not_called()
        self.assertFalse(result['applied'])
        self.assertEqual(result['reason'], 'pluginCascadeCycle')
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(path.with_suffix('.txt.bak').exists())

    def test_cascade_stops_before_master_when_a_dependent_silently_refuses(self):
        _, svc, plugins, path = self.host()
        original = path.read_bytes().replace(b'\r\nBeta.esp', b'\r\n*Beta.esp')
        path.write_bytes(original)
        plugins._load_file()
        plugins._masters = {'Beta.esp': ['Alpha.esp'], 'Gamma.esl': ['Beta.esp']}
        setter = plugins.setState

        def refuse_middle(name, state):
            if name != 'Beta.esp':
                setter(name, state)

        with patch.object(plugins, 'setState', side_effect=refuse_middle) as native:
            result = svc.plugins_state({'set': {'Alpha.esp': False}, 'cascade': True,
                                        'apply': True})
        self.assertEqual([call.args[0] for call in native.call_args_list], ['Gamma.esl', 'Beta.esp'])
        self.assertFalse(result['applied'])
        self.assertFalse(result['persisted'])
        self.assertTrue(result['partial'])
        self.assertEqual(plugins.state('Alpha.esp'), fake_mo2.PluginState.ACTIVE)
        self.assertEqual(plugins.state('Beta.esp'), fake_mo2.PluginState.ACTIVE)
        self.assertEqual(plugins.state('Gamma.esl'), fake_mo2.PluginState.INACTIVE)
        self.assertEqual(result['undo']['body']['set'], {'Gamma.esl': True})
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(path.with_suffix('.txt.bak').exists())

if __name__ == '__main__':
    unittest.main()
