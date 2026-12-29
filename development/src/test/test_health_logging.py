# -*- coding: utf-8 -*-
"""Real Qt regressions for bounded cold health reads and Unicode diagnostics.

Uses disposable fake organizer data; never connects to installed MO2.
"""
import importlib
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_mo2
fake_mo2.install()
import common
try:
    from PyQt6.QtCore import QCoreApplication, qInstallMessageHandler
except ImportError:
    print('SKIPPED: standalone PyQt6 is required')
    raise SystemExit(77)

pkg = common.import_package()
services = importlib.import_module(common.NAME + '.services')
winapi = importlib.import_module(common.NAME + '.winapi')
runtime = importlib.import_module(common.NAME + '.runtime')
config = importlib.import_module(common.NAME + '.config')
journal = importlib.import_module(common.NAME + '.journal')
plugin = importlib.import_module(common.NAME + '.plugin')
app = QCoreApplication.instance() or QCoreApplication([])


class HealthLoggingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.runner = runtime.MainThreadRunner()
        self.addCleanup(self.runner.close)
        self.o = fake_mo2.FakeOrganizer(self.temp.name)
        self.svc = services.Services(self.o, self.runner.call, 'docs',
                                     cfg=config.Config({'timeouts': {'ping': 0.08, 'gameName': 1}}))
        self.addCleanup(self.svc.ctx.operations.close)

    def cold_timeout(self, game=None, launched=None):
        self.svc.game_exe = game
        if launched:
            self.svc.launched = launched
        outcomes = []
        start = time.monotonic()
        thread = threading.Thread(target=lambda: outcomes.append(self.svc.ping()))
        thread.start()
        thread.join(0.6)  # No Qt events: the native queue cannot execute.
        self.assertFalse(thread.is_alive(), 'health exceeded its one native budget')
        self.assertLess(time.monotonic() - start, 0.6)
        self.assertFalse(outcomes[0]['ok'])
        return outcomes[0]

    def test_session_ping_is_opt_in_and_reuses_one_native_job_and_one_os_scan(self):
        self.svc.game_exe = 'skyrimvr.exe'
        with patch.object(self.svc.reader, 'run_main', wraps=self.svc.reader.run_main) as qt, \
                patch.object(winapi, 'pids_by_exe', return_value=winapi.ProcessScan({}, True)) as scan:
            session = self.svc.session()
            self.assertNotIn('ping', session)
            self.assertTrue(session['capabilities']['sessionPing'])
            self.assertEqual(session['capabilities']['mo2CloseDeferral'], 'mo2-close-deferral/1')
            with self.assertRaises(ValueError):
                self.svc.session({'include': ['everything']})
            qt.assert_not_called()
            scan.assert_not_called()
            combined = self.svc.session({'include': ['ping']})
            qt.assert_called_once()
            scan.assert_called_once()
            self.assertEqual(combined.pop('ping'), self.svc.ping())
            self.assertEqual(combined, session)

    def test_session_ping_timeout_keeps_identity_and_unknown_busy(self):
        with patch.object(self.svc.reader, 'run_main', side_effect=TimeoutError('expired')):
            response = self.svc.session({'include': ['ping']})
        self.assertEqual(response['serverBootId'], self.svc.ctx.boot_id)
        self.assertFalse(response['ping']['ok'])
        self.assertFalse(response['ping']['busyKnown'])
        self.assertEqual(response['ping']['mainThread'], 'expired')

    def test_cold_ping_has_only_one_queued_native_job(self):
        with patch.object(self.o.managedGame(), 'binaryName') as binary:
            result = self.cold_timeout()
            self.assertFalse(result['busyKnown'])
            app.processEvents()  # Expired read must not run later and warm the cache.
            binary.assert_not_called()
            self.assertIsNone(self.svc.game_exe)

    def test_warm_degraded_ping_keeps_foreign_busy_record(self):
        # A live SkyrimVR from a different test must not change this fixture.
        for pids in ({}, {42: 'SkyrimVR.exe'}):
            with self.subTest(pids=pids), patch.object(
                    winapi, 'pids_by_exe', return_value=winapi.ProcessScan(pids, True)):
                result = self.cold_timeout('skyrimvr.exe', {'not-running.exe': {'n': 1, 'mine': False}})
                self.assertTrue(result['busyKnown'])
                self.assertEqual(result['busy']['heldByUnknown'], not pids)
                self.assertEqual(result['busy']['isGame'], bool(pids))
                self.assertEqual(result['busy']['pids'], list(pids))
                self.assertTrue(result['busy']['viaMO2'])

    def test_warm_ping_reports_incomplete_process_scan_with_healthy_main_thread(self):
        self.svc.game_exe = 'skyrimvr.exe'
        with patch.object(winapi, 'pids_by_exe', return_value=winapi.ProcessScan({}, False)):
            result = self.svc.ping()
        self.assertTrue(result['ok'])
        self.assertFalse(result['busyKnown'])
        self.assertFalse(result['busy']['processScanComplete'])
        self.assertEqual(result['busy']['pids'], [])

    def test_cold_success_warms_once_and_reports_matching_game(self):
        with patch.object(self.o.managedGame(), 'binaryName', return_value=os.path.basename(sys.executable)) as binary:
            result = self.svc.ping()
            self.assertTrue(result['ok'])
            self.assertTrue(result['busyKnown'])
            self.assertTrue(result['busy']['isGame'])
            self.assertIn(os.getpid(), result['busy']['pids'])
            self.svc.ping()
            binary.assert_called_once()

    def test_setup_busy_check_keeps_native_lookup(self):
        with patch.object(self.o.managedGame(), 'binaryName', return_value=os.path.basename(sys.executable)) as binary:
            self.assertTrue(self.svc.guard.busy()['isGame'])
            binary.assert_called_once()

    def test_utf8_qt_message_round_trip_and_percent_literals(self):
        messages = []
        previous = qInstallMessageHandler(lambda _level, _context, text: messages.append(text))
        try:
            sink = journal.QtSink()
            logger = journal.Journal([sink])
            for text in ('Проверка: профиль «Игрок» — 100% %s', '日本語 😀', 'plain ASCII'):
                logger.log(journal.INFO, text)
                self.assertEqual(messages[-1], logger.line(journal.INFO, text))
                self.assertTrue(sink.alive)
        finally:
            qInstallMessageHandler(previous)

    def test_release_sinks_keep_warnings_errors_and_config_diagnostics(self):
        log_path = Path(self.temp.name) / 'bridge.log'
        config_path = Path(self.temp.name) / 'bridge-config.json'
        config_path.write_text('{broken', encoding='utf-8')
        messages = []
        previous = qInstallMessageHandler(lambda _level, _context, text: messages.append(text))
        file_sink = next(sink for sink in plugin.JOURNAL.sinks if isinstance(sink, journal.FileSink))
        try:
            with patch.object(file_sink, 'path', log_path), patch.object(plugin, 'CONFIG_FILE', config_path), \
                    patch.object(plugin, '_config', None):
                plugin.log('debug probe', journal.DEBUG)
                plugin.log('info probe')
                plugin.warn('Предупреждение')
                plugin.log('Ошибка', journal.ERROR)
                plugin.config()
        finally:
            qInstallMessageHandler(previous)
        self.assertEqual(log_path.read_text(encoding='utf-8').splitlines(), messages)
        self.assertEqual(len(messages), 3)
        self.assertTrue(messages[0].endswith('warn  Предупреждение'))
        self.assertTrue(messages[1].endswith('error Ошибка'))
        self.assertIn('warn ', messages[2])
        self.assertIn(config_path.name, messages[2])


if __name__ == '__main__':
    unittest.main()
