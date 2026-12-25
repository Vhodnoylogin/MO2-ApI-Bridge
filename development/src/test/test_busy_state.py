"""Threaded bookkeeping regressions with mocked process enumeration; no live MO2."""
from concurrent.futures import ThreadPoolExecutor
import ctypes
from importlib import import_module
import os
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common

busy = import_module(common.NAME + '.busy')
EMPTY_SCAN = busy.winapi.ProcessScan({}, True)


class BusyState(unittest.TestCase):
    def setUp(self):
        self.state = busy.LaunchState(lambda message: None)
        context = SimpleNamespace(o=None, run_main=lambda fn, **kwargs: fn(),
                                  note=lambda message: None)
        self.guard = busy.BusyGuard(context, self.state)
        self.guard.game_exe = 'game.exe'
        self.guard.window_locked = lambda: False

    def test_nested_launch_restores_owner_after_exception(self):
        self.assertFalse(self.state.is_starting())
        with self.guard.starting():
            with self.assertRaisesRegex(RuntimeError, 'launch failed'):
                with self.guard.starting():
                    self.assertTrue(self.state.is_starting())
                    raise RuntimeError('launch failed')
            self.assertTrue(self.state.is_starting())
        self.assertFalse(self.state.is_starting())

    def own(self, path):
        with self.guard.starting():
            self.state.on_about_to_run(path)

    def during_enumeration(self, callback):
        entered, release = threading.Event(), threading.Event()

        def enumerate_processes(names):
            entered.set()
            if not release.wait(2):
                raise AssertionError('callback could not finish while process lookup waited')
            return EMPTY_SCAN

        with patch.object(busy.winapi, 'pids_by_exe', side_effect=enumerate_processes), \
                ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(self.guard.busy)
            try:
                self.assertTrue(entered.wait(2))
                callback()
            finally:
                release.set()
            return future.result(timeout=2)

    def test_callback_during_name_iteration_cannot_invalidate_iterator(self):
        self.state.on_about_to_run('First.exe')
        entered, release = threading.Event(), threading.Event()
        basename = os.path.basename

        def scheduled(path):
            if path == 'First.exe':
                entered.set()
                if not release.wait(2):
                    raise AssertionError('callback blocked while names were inspected')
            return basename(path)

        with patch.object(busy.os.path, 'basename', side_effect=scheduled), \
                patch.object(busy.winapi, 'pids_by_exe', return_value=EMPTY_SCAN), \
                ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(self.guard.busy)
            try:
                self.assertTrue(entered.wait(2))
                self.state.on_about_to_run('Second.exe')
            finally:
                release.set()
            result = future.result(timeout=2)
        self.assertEqual(result['mo2Run'], ['First.exe', 'Second.exe'])
        self.assertTrue(result['heldByUnknown'])

    def test_stale_empty_process_snapshot_cannot_remove_new_foreign_run(self):
        self.own('Tool.exe')

        def restart():
            self.state.on_finished_run('Tool.exe')
            self.state.on_about_to_run('Tool.exe')

        result = self.during_enumeration(restart)
        self.assertEqual(result['mo2Run'], ['Tool.exe'])
        self.assertEqual(self.state.snapshot(), {'Tool.exe': {'n': 1, 'mine': False}})

    def test_same_own_record_values_after_restart_do_not_authorize_stale_removal(self):
        self.own('Tool.exe')

        def restart():
            self.state.on_finished_run('Tool.exe')
            self.own('Tool.exe')

        result = self.during_enumeration(restart)
        self.assertEqual(result['mo2Run'], ['Tool.exe'])
        self.assertEqual(self.state.snapshot(), {'Tool.exe': {'n': 1, 'mine': True}})
        with patch.object(busy.winapi, 'pids_by_exe', return_value=EMPTY_SCAN):
            self.assertIsNone(self.guard.busy())

    def test_own_launch_is_held_while_its_process_is_still_starting(self):
        with self.guard.starting():
            self.state.on_about_to_run('Tool.exe')
            with patch.object(busy.winapi, 'pids_by_exe', return_value=EMPTY_SCAN):
                during_start = self.guard.busy()

        def enumerate_running_tool(names):
            return busy.winapi.ProcessScan({42: 'Tool.exe'} if 'tool.exe' in names else {}, True)

        with patch.object(busy.winapi, 'pids_by_exe', side_effect=enumerate_running_tool):
            later = self.guard.refusal('op.toggle')
        self.assertIsNotNone(during_start)
        self.assertTrue(during_start['heldByUnknown'])
        self.assertIsNotNone(later)
        self.assertEqual(later['running']['pids'], [42])
        with patch.object(busy.winapi, 'pids_by_exe', return_value=EMPTY_SCAN):
            self.assertIsNone(self.guard.busy())

    def test_empty_scan_started_during_launch_cannot_retire_its_record_after_return(self):
        self.state.set_starting(True)
        self.state.on_about_to_run('Tool.exe')
        result = self.during_enumeration(lambda: self.state.set_starting(False))

        self.assertIsNotNone(result)
        self.assertEqual(result['mo2Run'], ['Tool.exe'])
        with patch.object(busy.winapi, 'pids_by_exe', return_value=EMPTY_SCAN):
            self.assertIsNone(self.guard.busy())

    def test_own_dead_runs_retire_and_foreign_runs_wait_for_native_finish(self):
        self.own('Own.exe')
        self.state.on_about_to_run('Foreign.exe')
        self.state.on_about_to_run('Foreign.exe')
        with patch.object(busy.winapi, 'pids_by_exe', return_value=EMPTY_SCAN):
            self.assertEqual(self.guard.busy()['mo2Run'], ['Foreign.exe'])
            self.state.on_finished_run('Foreign.exe')
            self.assertEqual(self.state.snapshot(), {'Foreign.exe': {'n': 1, 'mine': False}})
            self.state.on_finished_run('Foreign.exe')
            self.assertIsNone(self.guard.busy())

    @unittest.skipUnless(os.name == 'nt', 'requires Windows process snapshot types')
    def test_snapshot_failure_blocks_writes_and_preserves_own_run_until_recovery(self):
        kernel = Mock()
        kernel.CreateToolhelp32Snapshot.return_value = busy.winapi.INVALID_HANDLE
        self.own('Tool.exe')
        with patch.object(busy.winapi, 'kernel32', kernel):
            stop = self.guard.refusal('op.toggle')
            self.assertEqual(self.state.snapshot(), {'Tool.exe': {'n': 1, 'mine': True}})
            self.assertIsNotNone(stop)
            self.assertFalse(stop['applied'])
            self.assertTrue(stop['busy'])
            self.assertFalse(stop['running']['processScanComplete'])
            self.assertEqual(stop['running']['pids'], [])
            self.assertEqual(stop['running']['mo2Run'], ['Tool.exe'])
            kernel.CloseHandle.assert_not_called()

            kernel.CreateToolhelp32Snapshot.return_value = 123
            self.configure_snapshot(kernel, 'Other.exe', next_error=18)
            self.assertIsNone(self.guard.refusal('op.toggle'))
            self.assertEqual(self.state.snapshot(), {})
            kernel.CloseHandle.assert_called_once_with(123)

            kernel.CreateToolhelp32Snapshot.return_value = busy.winapi.INVALID_HANDLE
            result = self.guard.busy()
            self.assertFalse(result['processScanComplete'])
            self.assertEqual(result['mo2Run'], [])
            self.assertFalse(result['windowLocked'])

    @unittest.skipUnless(os.name == 'nt', 'requires Windows process snapshot types')
    def test_incomplete_snapshot_keeps_observed_pid_and_missing_own_record(self):
        self.own('Tool.exe')
        for error in (5, None):
            kernel = Mock()
            kernel.CreateToolhelp32Snapshot.return_value = 123
            self.configure_snapshot(kernel, 'GAME.EXE', next_error=error)
            with self.subTest(error=error), patch.object(busy.winapi, 'kernel32', kernel):
                result = self.guard.busy()
                self.assertFalse(result['processScanComplete'])
                self.assertTrue(result['isGame'])
                self.assertEqual(result['pids'], [42])
                self.assertEqual(result['mo2Run'], ['Tool.exe'])
                kernel.CloseHandle.assert_called_once_with(123)

    @unittest.skipUnless(os.name == 'nt', 'requires Windows process snapshot types')
    def test_snapshot_without_process_rows_cannot_establish_idleness(self):
        kernel = Mock()
        kernel.CreateToolhelp32Snapshot.return_value = 123
        for error in (5, 18):
            with self.subTest(error=error), patch.object(busy.winapi, 'kernel32', kernel):
                def no_process_rows(_handle, _entry):
                    ctypes.set_last_error(error)
                    return False

                kernel.Process32FirstW.side_effect = no_process_rows
                result = self.guard.busy()
                self.assertIsNotNone(result)
                self.assertFalse(result['processScanComplete'])
                self.assertIsNone(result['app'])
        kernel.Process32NextW.assert_not_called()
        self.assertEqual(kernel.CloseHandle.call_count, 2)

    @unittest.skipUnless(os.name == 'nt', 'requires Windows process snapshot types')
    def test_process_consumers_keep_distinct_names_and_close_each_snapshot(self):
        kernel = Mock()
        kernel.CreateToolhelp32Snapshot.return_value = 123
        self.configure_snapshot(kernel, 'Tool.EXE', next_error=18)
        with patch.object(busy.winapi, 'kernel32', kernel):
            self.assertEqual(busy.winapi._process_rows(), {42: (0, 'tool.exe')})
            found, complete = busy.winapi.pids_by_exe({'tool.exe'})
            self.assertEqual(found, {42: 'Tool.EXE'})
            self.assertTrue(complete)
            with self.assertRaises(ValueError):
                busy.winapi._scan_processes(Mock(side_effect=ValueError))
        self.assertEqual(kernel.CloseHandle.call_count, 3)

    @staticmethod
    def configure_snapshot(kernel, name, next_error):
        def first(_handle, entry):
            row = ctypes.cast(entry, ctypes.POINTER(busy.winapi.PROCESSENTRY32W)).contents
            row.th32ProcessID = 42
            row.szExeFile = name
            ctypes.set_last_error(18)  # Simulate a stale end marker after success.
            return True

        def next_row(_handle, _entry):
            if next_error is not None:
                ctypes.set_last_error(next_error)
            return False

        kernel.Process32FirstW.side_effect = first
        kernel.Process32NextW.side_effect = next_row

    def assert_mixed_launches_hold_until_native_finish(self):
        self.assertEqual(self.state.snapshot(), {'Tool.exe': {'n': 2, 'mine': False}})
        with patch.object(busy.winapi, 'pids_by_exe', return_value=EMPTY_SCAN):
            self.assertEqual(self.guard.busy()['mo2Run'], ['Tool.exe'])
            self.state.on_finished_run('Tool.exe')
            self.assertEqual(self.guard.busy()['mo2Run'], ['Tool.exe'])
            self.assertEqual(self.state.snapshot(), {'Tool.exe': {'n': 1, 'mine': False}})
            self.state.on_finished_run('Tool.exe')
            self.assertIsNone(self.guard.busy())

    def test_foreign_then_own_at_same_path_cannot_auto_retire_foreign_evidence(self):
        self.state.on_about_to_run('Tool.exe')
        self.own('Tool.exe')
        self.assert_mixed_launches_hold_until_native_finish()

    def test_own_then_foreign_at_same_path_cannot_auto_retire_foreign_evidence(self):
        self.own('Tool.exe')
        self.state.on_about_to_run('Tool.exe')
        self.assert_mixed_launches_hold_until_native_finish()

    def test_legacy_assignment_and_read_snapshots_do_not_share_mutable_records(self):
        records = {'Tool.exe': {'n': 1, 'mine': False}}
        self.guard.launched = records
        records['Tool.exe']['n'] = 99
        snapshot = self.guard.launched
        snapshot['Tool.exe']['n'] = 77
        snapshot.clear()
        self.assertEqual(self.state.snapshot(), {'Tool.exe': {'n': 1, 'mine': False}})

    def test_reset_during_process_lookup_cannot_resurrect_old_bookkeeping(self):
        self.own('Tool.exe')
        self.assertIsNone(self.during_enumeration(self.state.reset))
        self.assertEqual(self.state.snapshot(), {})

    def test_nested_starting_scope_restores_prior_ownership_flag(self):
        with self.guard.starting():
            with self.guard.starting():
                self.own('First.exe')
            self.state.on_about_to_run('Second.exe')
        self.state.on_about_to_run('Foreign.exe')
        self.assertEqual(self.state.snapshot(), {
            'First.exe': {'n': 1, 'mine': True}, 'Second.exe': {'n': 1, 'mine': True},
            'Foreign.exe': {'n': 1, 'mine': False}})
        self.assertFalse(self.state.is_starting())


if __name__ == '__main__':
    unittest.main()
