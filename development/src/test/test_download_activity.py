"""Transfer lifecycle driven by the same unfiltered Qt fixture used for installation."""
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))
import test_native_adapter as adapter

if not adapter.QApplication:
    raise SystemExit(77)

activity = import_module(adapter.common.NAME + '.downloadactivity')
runtime = import_module(adapter.common.NAME + '.runtime')
Services = import_module(adapter.common.NAME + '.services').Services


class Transfers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        adapter.NativeDownloadTests.setUpClass()

    def setUp(self):
        self.fx = adapter.NativeDownloadTests()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.model = self.fx.model
        runner = runtime.MainThreadRunner()
        self.addCleanup(runner.close)
        self.svc = Services(self.fx.organizer, runner.call, self.fx.temp.name)
        self.monitor = self.svc.ctx.downloads
        self.addCleanup(self.monitor.close)
        self.clock = 10000
        timer = patch.object(activity.channel, 'ticks', lambda: self.clock)
        timer.start()
        self.addCleanup(timer.stop)
        self.monitor.start(self.fx.window)

    def status(self, expected):
        row = self.monitor.snapshot()
        self.assertEqual(row['state'], expected, row)
        self.assertEqual(row['closeBlocked'], expected != 'idle')
        return row

    def change(self, status, first=0, last=1):
        self.model.status = status
        self.model.dataChanged.emit(self.model.index(first, 0), self.model.index(last, 7))

    def test_hidden_transfer_finalization_and_second_file(self):
        self.assertEqual(self.fx.proxy.rowCount(), 0)
        self.status('settling')
        self.clock += 2000
        self.monitor.refresh()
        start = self.status('idle')
        self.assertEqual(self.svc._events({})['downloadActivity'], start)
        self.fx.window.setEnabled(False)
        self.change('Pending')
        self.assertEqual(self.status('busy')['pending'], 2)
        self.change(None)
        seq = self.status('busy')['seq']
        self.change(None)
        self.assertEqual(self.status('busy')['seq'], seq)
        self.change('Downloaded', 0, 0)
        self.assertEqual(self.status('busy')['active'], 1)
        self.change('Fetching Info', 1, 1)
        self.status('busy')
        self.change('Downloaded')
        self.status('settling')
        self.clock += 1400
        self.change('Started')
        self.status('busy')
        self.change('Installed')
        self.clock += 2000
        self.monitor.refresh()
        last = self.status('idle')
        result = self.svc.events({'after': '0'})
        rows = [e for e in result['events'] if e['downloadActivity']['seq'] > start['seq']]
        self.assertEqual(sum(e['type'] == 'downloads.idle' for e in rows), 1)
        self.assertEqual(rows[-1]['downloadActivity'], last)
        self.assertEqual(result['profileCursor'], 0)
        self.svc.event_log.add('plugins.moved')
        self.assertEqual(self.svc.events({})['profileCursor'], result['cursor'] + 1)
        self.assertEqual(self.fx.refresh_count, 0)

    def test_pause_failure_unknown_and_stale_are_not_success(self):
        for label, state in ((None, 'busy'), ('Pausing', 'busy'), ('Paused', 'paused'),
                             ('Canceling', 'busy'), ('Canceled', 'failed'), ('Error', 'failed'),
                             ('Unsupported', 'unknown'), ('Uninstalled', 'settling')):
            self.change(label)
            self.status(state)
        self.clock += 2000
        self.monitor.refresh()
        self.status('idle')
        self.clock += 5100
        self.assertEqual(self.status('unknown')['reason'], 'stale')
        self.monitor.refresh()
        self.status('settling')
        self.clock += 2000
        self.monitor.refresh()
        self.status('idle')
        self.svc.ctx.stopping = True
        self.monitor.close()
        self.change('Started')
        self.status('unknown')

    def test_reset_recheck_and_filtered_unsupported_model(self):
        self.model.beginResetModel()
        self.assertEqual(self.status('unknown').get('reason'), 'model-reset')
        self.model.status = 'Started'
        self.model.endResetModel()
        self.assertNotIn('reason', self.status('busy'))
        self.fx.view.setObjectName('wrong')
        self.monitor.refresh()
        self.status('unknown')
        self.fx.view.setObjectName('downloadView')
        self.model.status = None
        self.monitor.refresh()
        self.status('busy')

    def test_translations_and_collisions(self):
        tr = {'Pending': 'Ожидание', 'Installed': 'Установлен'}
        labels = activity.download_labels(lambda _, text: tr.get(text, text))
        self.assertEqual(labels['Ожидание'], 'pending')
        self.assertEqual(labels['Установлен'], 'Installed')
        self.assertEqual(activity.download_labels(lambda *_: 'ambiguous')['ambiguous'], 'unknown')
        for conflict in ('Started', 'Uninstalled', 'Downloaded'):
            tr[conflict] = 'Установлен'
            with patch('PyQt6.QtCore.QCoreApplication.translate',
                       side_effect=lambda _, text: tr.get(text, text)):
                self.model.status = 'Установлен'
                self.monitor.refresh()
                self.status('unknown')
                with self.assertRaises(activity.nativeinstall.NativeInstallError) as error:
                    activity.nativeinstall.observe_downloads(self.fx.organizer, self.fx.archive)
                self.assertEqual(error.exception.code, 'download-not-complete')
            del tr[conflict]

    def start_with_pauses(self, *, size=0, duplicate=False, late=False, stamp_offset=0):
        from PyQt6.QtCore import QDateTime
        self.monitor.close()
        archive = Path(self.fx.archive)
        archive.unlink()
        pending = Path(str(archive) + '.unfinished')
        pending.write_bytes(b'x' * size)
        info = pending.stat()
        created = getattr(info, 'st_birthtime_ns', info.st_ctime_ns)

        def row(index, *args):
            if index.column() == 3:
                return QDateTime.fromMSecsSinceEpoch(created // 1000000 + stamp_offset)
            if index.column() == 1 and index.row() and not duplicate:
                return 'Downloaded'
            return type(self.model).data(self.model, index, *args)

        self.model.data = row
        self.model.status = 'Paused'
        self.fx.organizer.downloadManager = lambda: SimpleNamespace(downloadPath=lambda _: str(archive))
        self.monitor = activity.DownloadActivity(self.svc.ctx, self.svc.event_log)
        self.svc.ctx.downloads = self.monitor
        self.addCleanup(self.monitor.close)
        publisher = activity.channel.Publisher()
        if not late:
            publisher.birth = max(created, info.st_mtime_ns) // 100 + 116444736000000000 + 1
        with patch.object(activity.channel, 'Publisher', return_value=publisher):
            self.monitor.start(self.fx.window)
        return pending

    @unittest.skipUnless(os.name == 'nt', 'Windows file and process times')
    def test_preexisting_empty_pause_is_reported_until_first_activity(self):
        pending = self.start_with_pauses()
        self.assertEqual(self.status('settling')['preexistingPaused'], 1)
        self.model.beginResetModel()
        self.status('unknown')
        self.model.endResetModel()
        self.clock += 1700
        self.monitor.refresh()
        status = self.status('idle')
        self.assertEqual((status['paused'], status['preexistingPaused']), (0, 1))
        self.assertNotIn(pending.name, str(status))
        self.change('Started', 0, 0)
        self.assertEqual(self.status('busy')['preexistingPaused'], 0)
        self.change('Paused', 0, 0)
        self.monitor.refresh()
        self.assertEqual(self.status('paused')['paused'], 1)
        self.assertEqual(pending.read_bytes(), b'')

    @unittest.skipUnless(os.name == 'nt', 'Windows file and process times')
    def test_pause_exception_requires_positive_identity(self):
        for args in (dict(size=1), dict(duplicate=True), dict(late=True), dict(stamp_offset=1)):
            with self.subTest(args=args):
                Path(self.fx.archive).touch()
                self.start_with_pauses(**args)
                self.assertEqual(self.status('paused')['preexistingPaused'], 0)

    @unittest.skipUnless(os.name == 'nt', 'Windows file and process times')
    def test_old_empty_pause_must_stay_identical(self):
        pending = self.start_with_pauses()
        self.assertEqual(self.status('settling')['preexistingPaused'], 1)
        info = pending.stat()
        os.utime(pending, ns=(info.st_atime_ns, info.st_mtime_ns - 2000000000))
        self.monitor.refresh()
        self.assertEqual(self.status('paused')['preexistingPaused'], 0)
        os.utime(pending, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.monitor.refresh()
        self.assertEqual(self.status('paused')['paused'], 1)

    @unittest.skipUnless(os.name == 'nt', 'Windows file and process times')
    def test_empty_pause_rechecked_at_qt_close(self):
        pending = self.start_with_pauses()
        body = self.close_request()
        with patch('PyQt6.QtCore.QTimer.singleShot') as timer, patch.object(self.fx.window, 'close') as close:
            self.assertTrue(self.svc.window(body)['requested'])
            pending.write_bytes(b'new data')
            timer.call_args.args[1]()
            close.assert_not_called()
            self.assertEqual(self.status('paused')['preexistingPaused'], 0)
        self.assertEqual(pending.read_bytes(), b'new data')

    def close_request(self):
        self.clock += 2000
        self.monitor.refresh()
        row = self.status('idle')
        self.svc.guard.game_exe = 'skyrimvr.exe'
        self.enterContext(patch.object(self.svc.guard, 'busy', return_value=None))
        self.fx.organizer.profile = lambda: SimpleNamespace(name=lambda: 'test')
        return dict(target='mo2', action='close', expectedProfile='test',
                    expectedInstance=row['instanceId'], expectedServerBootId=row['serverBootId'],
                    expectedPid=row['pid'], expectedBirth=row['birth'], expectedDownloadSeq=row['seq'],
                    expectedTickMs=row['updatedTickMs'],
                    iUnderstandTheRisk='yes-I-read-the-docs-and-accept-irreversible-changes')

    @unittest.skipUnless(os.name == 'nt', 'Windows close guard')
    def test_automatic_close_requires_explicit_matching_live_request(self):
        body = self.close_request()
        for key in body.keys() - {'target'}:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.svc.window(dict(body, **{key: None}))
        for key in ('expectedProfile', 'expectedInstance', 'expectedServerBootId'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.svc.window(dict(body, **{key: 'foreign'}))
        for key in ('expectedDownloadSeq', 'expectedPid', 'expectedBirth', 'expectedTickMs'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.svc.window(dict(body, **{key: body[key] + 1}))
        self.svc.guard.busy.return_value = {'busy': True}
        with self.assertRaises(ValueError):
            self.svc.window(body)
        self.svc.guard.busy.return_value = None
        self.fx.window.setEnabled(False)
        with self.assertRaises(ValueError):
            self.svc.window(body)
        self.fx.window.setEnabled(True)
        self.model.status = 'Pending'  # No signal before the synchronous Qt rescan.
        with self.assertRaises(ValueError):
            self.svc.window(body)
        self.assertFalse(self.monitor.closing)

    @unittest.skipUnless(os.name == 'nt', 'Windows close guard')
    def test_queued_close_rechecks_live_rows_before_touching_main_window(self):
        body = self.close_request()
        with patch('PyQt6.QtCore.QTimer.singleShot') as delayed, patch.object(self.fx.window, 'close') as close:
            self.assertTrue(self.svc.window(body)['requested'])
            with self.assertRaises(ValueError):
                self.svc.window(body)
            finish = delayed.call_args.args[1]
            self.model.status = None
            finish()
            close.assert_not_called()
            self.assertFalse(self.monitor.closing)
            self.change('Downloaded')
            self.clock += 1600
            self.monitor.refresh()
            with self.assertRaises(ValueError):
                self.svc.window(body)
            row = self.status('idle')
            body.update(expectedDownloadSeq=row['seq'], expectedTickMs=row['updatedTickMs'])
            self.assertFalse(self.svc.window(body)['shutdownObserved'])
            delayed.call_args.args[1]()
            close.assert_called_once_with()

    def http_client(self):
        get, post, fresh = self.svc.routes()
        token = runtime.new_token()
        srv, port = runtime.serve(0, runtime.make_handler(token, get, post, self.svc.ctx.operations, fresh))
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        pool = self.enterContext(ThreadPoolExecutor(max_workers=1))

        def request(route, data=None):
            future = pool.submit(adapter.common.ask, port, route, token, data)
            self.assertTrue(adapter.common.drain_until(future.done))
            status, result = future.result()
            self.assertEqual(status, 200, result)
            return result
        return request

    @unittest.skipUnless(os.name == 'nt', 'Local Windows session')
    def test_close_and_profile_handoff_share_one_reservation(self):
        request = self.http_client()
        body = self.close_request()
        switch = {key: body[key] for key in ('expectedProfile', 'expectedInstance',
                                             'expectedServerBootId', 'iUnderstandTheRisk')}
        switch.update(profile='Incoming', operationId='handoff')
        mutation = self.svc.ctx.mutations
        before = mutation.observation()
        self.assertIs(request('/session')['mo2ClosePending'], False)
        with patch('PyQt6.QtCore.QTimer.singleShot') as timer, patch.object(self.fx.window, 'close') as close, \
                patch.object(self.svc.profileops, 'select_native') as select:
            accepted = request('/window', dict(body, operationId='owner-close'))
            self.assertTrue(accepted['requested'])
            self.assertTrue(accepted['operation']['terminal'])
            pending = request('/session')
            self.assertIs(pending['mo2ClosePending'], True)
            self.assertEqual(pending['mutation'], {'op': 'mo2Close', 'serverBootId': body['expectedServerBootId']})
            reply = request('/profiles/select', switch)
            self.assertEqual(reply['operation']['state'], 'refused')
            self.assertFalse(reply['applied'])
            self.assertEqual(reply['reason'], 'mutationBusy')
            self.assertEqual(reply['mutation'], pending['mutation'])
            select.assert_not_called()
            close.side_effect = lambda: self.assertTrue(self.svc.session()['mo2ClosePending'])
            finish = timer.call_args.args[1]
            finish()
            finish()
            close.assert_called_once_with()
            self.assertFalse(request('/session')['mo2ClosePending'])
            self.assertEqual(request('/profiles/select', switch)['operation']['id'], reply['operation']['id'])
            select.assert_not_called()
            self.assertEqual(mutation.observation(), dict(generation=before['generation'] + 1, active=False))
            lease = mutation.acquire('profileSelect', self.svc.ctx.boot_id)
            self.addCleanup(lease.release)
            with self.assertRaises(ValueError):
                self.svc.window(body)
            self.assertFalse(self.svc.session()['mo2ClosePending'])
            self.assertEqual(timer.call_count, 1)

    @unittest.skipUnless(os.name == 'nt', 'Local Windows session')
    def test_close_rejects_intervening_write_and_releases_on_timer_error_or_stop(self):
        body = self.close_request()
        ctx = self.svc.ctx
        refresh = self.monitor.refresh

        def changed():
            refresh()
            ctx.mutations.acquire('profileSelect', ctx.boot_id).release()

        with patch('PyQt6.QtCore.QTimer.singleShot') as timer, patch.object(self.fx.window, 'close') as close:
            with patch.object(self.monitor, 'refresh', changed), self.assertRaises(ValueError):
                self.svc.window(body)
            timer.assert_not_called()
            timer.side_effect = RuntimeError('timer unavailable')
            with self.assertRaisesRegex(RuntimeError, 'timer unavailable'):
                self.svc.window(body)
            self.assertIsNone(ctx.mutations.snapshot())
            timer.side_effect = None
            self.svc.window(body)
            self.monitor.close()
            self.assertIsNone(ctx.mutations.snapshot())
            timer.call_args.args[1]()
            close.assert_not_called()

    @unittest.skipUnless(os.name == 'nt', 'Local Windows session')
    def test_download_deferral_belongs_to_the_exact_window_operation(self):
        body = dict(self.close_request(), operationId='one')
        record = activity.operations.Record('tracked', '/window', body)
        with patch('PyQt6.QtCore.QTimer.singleShot') as timer, patch.object(self.fx.window, 'close') as close, \
                patch.object(activity.operations, 'active', return_value=record):
            self.assertTrue(self.svc.window(body)['requested'])
            finish = timer.call_args.args[1]
            self.change('Started')
            finish()
            snapshot = record.snapshot()
            self.assertEqual([s['stage'] for s in snapshot['stages']], ['mo2CloseDeferredForDownloads'])
            self.assertEqual(snapshot['mo2Close'], dict(schema='mo2-close-deferral/1', state='deferred',
                reason='downloadsChanged', closeAttempted=False, phase='beforeQtClose',
                operationId='one', pid=body['expectedPid'], expectedDownloadSeq=body['expectedDownloadSeq'],
                observedDownloadSeq=self.monitor.snapshot()['seq'], downloadState='busy'))
            snapshot['mo2Close']['phase'] = 'changed externally'
            self.assertEqual(record.snapshot()['mo2Close']['phase'], 'beforeQtClose')
            self.assertFalse(self.monitor.closing)
            self.assertIsNone(self.svc.session()['mutation'])
            deferred = activity.operations.Record('second', '/window', dict(body, operationId='two'))
            with patch.object(activity.operations, 'active', return_value=deferred):
                refused = self.svc.window(dict(body, operationId='two'))
                self.assertFalse(refused['requested'])
                self.assertFalse(refused['applied'])
                self.assertEqual(refused['reason'], 'downloadsChanged')
                self.assertEqual(deferred.snapshot()['mo2Close']['phase'], 'beforeSchedule')
                self.assertEqual(deferred.snapshot()['mo2Close']['operationId'], 'two')
                with self.assertRaises(ValueError):
                    self.svc.window(dict(body, operationId='different'))
                self.assertEqual(len(deferred.snapshot()['stages']), 1)
            self.assertEqual(timer.call_count, 1)
            close.assert_not_called()

    @unittest.skipUnless(os.name == 'nt', 'Local Windows session')
    def test_deferred_receipt_is_bound_to_original_acknowledgement(self):
        body = dict(self.close_request(), operationId='operation-31')
        request = self.http_client()
        with patch('PyQt6.QtCore.QTimer.singleShot') as timer, patch.object(self.fx.window, 'close') as close, \
                patch.object(self.monitor, 'refresh'):
            original = request('/window', body)['operation']
            self.assertTrue(original['result']['requested'])
            self.assertNotIn('mo2Close', original)
            self.change('Started')
            timer.call_args.args[1]()
            status = request('/operations?id=' + original['id'])
            self.assertFalse(request('/session')['mo2ClosePending'])
            self.assertEqual(status['mo2Close']['phase'], 'beforeQtClose')
            self.assertEqual(status['mo2Close']['operationId'], body['operationId'])
            self.assertEqual(status['result'], original['result'])
            self.assertNotIn('mo2Close', original)
            self.assertEqual(status['state'], 'succeeded')
            again = request('/window', body)['operation']
            self.assertEqual(again['mo2Close'], status['mo2Close'])
            self.assertEqual(timer.call_count, 1)
            close.assert_not_called()

    @unittest.skipUnless(os.name == 'nt', 'Local Windows session')
    def test_profile_change_never_attests_to_a_download_deferral(self):
        body = dict(self.close_request(), operationId='one')
        record = activity.operations.Record('tracked', '/window', body)
        with patch('PyQt6.QtCore.QTimer.singleShot') as timer, patch.object(self.fx.window, 'close') as close, \
                patch.object(activity.operations, 'active', return_value=record):
            self.assertTrue(self.svc.window(body)['requested'])
            self.change('Started')
            self.fx.organizer.profile = lambda: SimpleNamespace(name=lambda: 'another')
            timer.call_args.args[1]()
            self.assertEqual(record.snapshot()['stages'], [])
            self.assertNotIn('mo2Close', record.snapshot())
            close.assert_not_called()

    @unittest.skipUnless(os.name == 'nt', 'Local Windows session')
    def test_transition_broadcasts_to_every_subscriber_but_heartbeat_does_not(self):
        from ctypes import WinDLL, wintypes
        kernel = WinDLL('kernel32', use_last_error=True)
        kernel.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.OpenEventW.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]

        def subscribe():
            status = self.monitor.snapshot()
            name = (f"Local\\MO2Bridge.Downloads.1.{status['pid']}.{status['birth']}."
                    f"{status['serverBootId']}.{status['seq']}.changed")
            handle = kernel.OpenEventW(0x00100000, False, name)
            self.assertTrue(handle)
            self.addCleanup(kernel.CloseHandle, handle)
            return handle

        first, second = subscribe(), subscribe()
        self.monitor.refresh()
        self.assertEqual(kernel.WaitForSingleObject(first, 0), 258)
        self.change('Started')
        for handle in (first, second):
            self.assertEqual(kernel.WaitForSingleObject(handle, 0), 0)
        current = subscribe()
        self.assertEqual(kernel.WaitForSingleObject(current, 0), 258)
        self.monitor.close()
        self.assertEqual(kernel.WaitForSingleObject(current, 0), 0)

    @unittest.skipUnless(os.name == 'nt', 'Local Windows session')
    def test_pid_birth_and_snapshot_per_boot(self):
        row = self.monitor.snapshot()
        self.assertGreater(row['birth'], 0)
        self.assertEqual(row['pid'], os.getpid())
        self.assertEqual(row['serverBootId'], self.svc.ctx.boot_id)
        self.assertEqual(row['instanceId'], self.svc.ctx.instance_id)
        self.assertNotIn('path', str(row).lower())


if __name__ == '__main__':
    unittest.main()
