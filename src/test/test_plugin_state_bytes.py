"""Preserve every unrelated profile byte while changing activation markers."""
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
                    self.assertEqual(result['undo']['body']['set'], {'Beta.esp': False})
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


if __name__ == '__main__':
    unittest.main()
