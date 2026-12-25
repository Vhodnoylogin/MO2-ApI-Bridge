"""Offline launch evidence with fake MO2 and harmless Win32 Python processes."""
import importlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))
import fake_mo2
fake_mo2.install()
import common

base = importlib.import_module(common.NAME + '.base')
config = importlib.import_module(common.NAME + '.config')
launch = importlib.import_module(common.NAME + '.launch')
services = importlib.import_module(common.NAME + '.services')
winapi = importlib.import_module(common.NAME + '.winapi')


def process(pid, born, name, exited=None):
    return {'pid': pid, 'creationTime': born, 'path': os.path.join('fixture', name),
            'exitTime': exited}


class LaunchObservationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fake_mo2.Fixture()
        self.addCleanup(self.fixture.cleanup)
        self.svc = services.Services(self.fixture.organizer, lambda fn, **kw: fn(), '',
                                     cfg=config.Config({'launchDiscoveryPollMs': 20,
                                                        'launchDiscoverySec': 5}))
        self.svc.guard.refusal = lambda *_: None
        self.svc.guard.game_exe = 'skyrimse.exe'
        self.game_directory = self.fixture.root
        self.fixture.organizer.managedGame().gameDirectory = (
            lambda: SimpleNamespace(absolutePath=lambda: self.game_directory))
        self.addCleanup(self.svc.launcher.close)

    def invoke(self):
        body = {base.DANGER_KEY: base.DANGER_VALUE,
                'binary': 'Registered launcher', 'operationId': 'probe-launch',
                'callerRunId': 'probe-run', 'expectedServerBootId': self.svc.ctx.boot_id}
        code, result = self.svc.ctx.operations.invoke('/run', body, self.svc.run)
        self.assertEqual(code, 200, result)
        self.assertEqual(result['operationRecordId'], result['operation']['id'])
        self.assertEqual(result['operationId'], body['operationId'])
        self.assertEqual(result['callerRunId'], body['callerRunId'])
        return body, result

    def test_full_parent_chain_refuses_reuse_and_mismatching_images(self):
        parents = {10: process(10, 50, 'skse64_loader.exe', 90)}
        rows = {20: (10, 'wrapper.exe'), 30: (20, 'skyrimse.exe'),
                40: (10, 'skyrimse.exe'), 45: (10, 'skyrimse.exe'),
                50: (10, 'skyrimse.exe'), 60: (999, 'skyrimse.exe')}
        children = {30: process(30, 100, 'skyrimse.exe'), 20: process(20, 70, 'wrapper.exe'),
                    40: process(40, 101, 'skyrimse.exe'), 45: process(45, 30, 'skyrimse.exe'),
                    50: process(50, 60, 'skyrimvr.exe'), 60: process(60, 70, 'skyrimse.exe')}
        result = winapi._verified_descendants(rows, parents, children)
        self.assertEqual(set(result), {20, 30})
        self.assertEqual(result[30]['parentPid'], 20)
        self.assertEqual(result[30]['evidence'], 'parentChain')

    def test_recycled_child_between_snapshots_is_refused_and_closed(self):
        parents = [(101, process(10, 50, 'skse64_loader.exe'))]
        snapshots = [{20: (10, 'skyrimse.exe')}, {20: (999, 'skyrimse.exe')}]
        identities = {101: parents[0][1], 202: process(20, 70, 'skyrimse.exe')}
        with patch.object(winapi, 'kernel32', object()), \
                patch.object(winapi, '_process_rows', side_effect=snapshots), \
                patch.object(winapi, '_open_process', return_value=202), \
                patch.object(winapi, 'process_identity', side_effect=lambda h, *_: identities[h]), \
                patch.object(winapi, 'close_process_handle') as close:
            self.assertEqual(winapi.open_process_descendants(parents, {'skyrimse.exe'}), [])
            close.assert_called_once_with(202)

    def test_missing_identity_has_no_fabricated_identity_or_game_exit(self):
        self.fixture.organizer.start_result = 704
        closer = patch.object(winapi, 'close_process_handle')
        closer.start()
        self.addCleanup(closer.stop)
        self.addCleanup(self.svc.launcher.close)
        with patch.object(winapi, 'process_id', return_value=182), \
                patch.object(winapi, 'process_running', return_value=None), \
                patch.object(winapi, 'process_identity', return_value=None) as identify, \
                patch.object(winapi, 'open_process_descendants') as descend:
            _, launch_result = self.invoke()
            record = self.svc.operation_status({'id': launch_result['operationRecordId']})['launch']
            self.assertTrue(launch_result['started'])
            self.assertEqual(record['pid'], 182)
            self.assertIsNone(record['process'])
            self.assertEqual(record['skseLoaders'], [])
            self.assertEqual(record['gameChildren'], [])
            self.assertIsNone(record['gameAlive'])
            self.assertIsNone(record['gameExit'])
            self.assertEqual(record['gameExitStatus'], 'unknown')
            identify.assert_called_once_with(704)
            descend.assert_not_called()

    def test_confirmed_wait_allows_one_qt_sample_but_keeps_the_write_lease(self):
        ctx = self.svc.ctx
        lease = ctx.mutations.acquire('run', ctx.boot_id)
        try:
            with self.assertRaisesRegex(ValueError, 'mutation active'):
                self.svc.plugins({})
        finally:
            lease.release()

        def waiting(handle, timeout):
            self.assertEqual(handle, 704)
            self.assertEqual(ctx.mutations.snapshot()['op'], 'run')
            self.assertTrue(ctx.mutations.observation()['active'])
            self.assertGreater(self.svc.plugins({})['count'], 0)
            with self.assertRaises(ValueError):
                self.svc.plugins({'expectedProfile': 'WrongProfile'})
            with self.assertRaisesRegex(ValueError, 'mutation active'):
                ctx.read_boundary({})
            with self.assertRaisesRegex(ValueError, 'mutation active'):
                ctx.mutations.read_generation(sampling_boot='different-server')
            self.assertEqual(self.svc.toggle(dict(mod='Alpha Mod', active=False))['reason'],
                             'mutationBusy')
            return 0

        self.fixture.organizer.start_result = 704
        with patch.object(winapi, 'process_id', return_value=182), \
                patch.object(winapi, 'process_identity', return_value=None), \
                patch.object(winapi, 'process_running', return_value=None), \
                patch.object(winapi, 'wait_process', side_effect=waiting), \
                patch.object(winapi, 'close_process_handle'):
            try:
                result = self.svc.run({base.DANGER_KEY: base.DANGER_VALUE,
                                       'binary': 'Tool', 'wait': True})
                self.assertEqual(result['exit'], 0)
                self.assertIsNone(ctx.mutations.snapshot())
            finally:
                self.svc.launcher.close()

    def test_button_inventory_and_click_share_exact_control_evidence(self):
        controls = {21: 'Edit', 22: 'Button', 23: 'WindowsForms10.BUTTON.app.0.34f5582',
                    24: 'WindowsForms10.Window.8.app.0.x', 25: 'WindowsForms10.BUTTON.app.1'}
        captions = {22: '&Cancel', 23: 'Close', 25: ''}
        posted, validated = [], []
        def children(parent, visit, data):
            for child in controls:
                visit(child, data)
        user = SimpleNamespace(EnumChildWindows=children,
                               PostMessageW=lambda *args: posted.append(args) or True)
        with patch.object(winapi, 'user32', user), \
                patch.object(winapi, 'WNDENUMPROC', lambda f: f, create=True), \
                patch.object(winapi, 'class_name', side_effect=controls.__getitem__), \
                patch.object(winapi, 'window_text', side_effect=captions.__getitem__):
            count, buttons = winapi.window_buttons(20)
            self.assertEqual(count, 5)
            self.assertEqual([row['hwnd'] for row in buttons], [22, 23])
            for caption, handle in [('Cancel', 22), ('&Cancel', 22), ('close', 23)]:
                self.assertEqual(winapi.click_by_caption(20, caption, validated.append), captions[handle])
                self.assertEqual(posted[-1], (handle, winapi.BM_CLICK, 0, 0))
            self.assertIsNone(winapi.click_by_caption(20, 'Other', validated.append))
            self.assertEqual(len(posted), 3)
            self.assertEqual(validated, [22, 22, 23])

    @unittest.skipUnless(winapi.available(), 'Windows error handling')
    def test_rejected_window_message_does_not_report_success(self):
        with patch.object(winapi, 'user32', SimpleNamespace(PostMessageW=lambda *_: False)):
            with self.assertRaises(OSError):
                winapi.close(456)

    def test_invalid_native_handle_is_not_the_manager_pseudo_handle(self):
        body = {base.DANGER_KEY: base.DANGER_VALUE, 'binary': 'Failed launcher'}
        with patch.object(winapi, 'close_process_handle') as close, \
                patch.object(winapi, 'process_id') as pid, \
                patch.object(winapi, 'process_identity') as identify:
            for invalid in (None, 0, -1, winapi.INVALID_HANDLE):
                self.fixture.organizer.start_result = invalid
                result = self.svc.run(body)
                self.assertFalse(result['started'])
                self.assertEqual(result['pid'], 0)
                self.assertIsNone(result['process'])
                self.assertEqual(result['gameExitStatus'], 'unknown')
            close.assert_not_called()
            pid.assert_not_called()
            identify.assert_not_called()

    def test_explicit_host_handle_is_not_a_launch_root(self):
        self.fixture.organizer.start_result = 704
        with patch.object(winapi, 'process_id', return_value=os.getpid()), \
                patch.object(winapi, 'process_identity') as identify, \
                patch.object(winapi, 'close_process_handle') as close:
            _, result = self.invoke()
            self.assertFalse(result['started'])
            self.assertEqual(result['pid'], 0)
            self.assertIsNone(result['process'])
            self.assertEqual(result['gameExitStatus'], 'unknown')
            identify.assert_not_called()
            close.assert_called_once_with(704)

    def test_handle_without_a_process_id_cannot_confirm_a_launch(self):
        self.fixture.organizer.start_result = 704
        with patch.object(winapi, 'process_id', return_value=0), \
                patch.object(winapi, 'process_identity', return_value=None) as identify, \
                patch.object(winapi, 'wait_process', return_value=0) as wait, \
                patch.object(winapi, 'close_process_handle') as close:
            body = {base.DANGER_KEY: base.DANGER_VALUE, 'binary': 'Registered launcher',
                    'wait': True, 'idempotencyKey': 'unusable-handle',
                    'expectedServerBootId': self.svc.ctx.boot_id}
            status, result = self.svc.ctx.operations.invoke('/run', body, self.svc.run)
            self.assertEqual((status, result['started'], result['applied'], result['reason']),
                             (200, False, False, 'nativeStartUnconfirmed'))
            self.assertEqual(result['operation']['state'], 'refused')
            self.assertFalse(result['processHandleOwned'])
            self.assertIsNone(result['process'])
            self.assertEqual(result['gameExitStatus'], 'unknown')
            self.assertEqual(self.svc.ctx.operations.invoke('/run', body, self.svc.run),
                             (status, result))
            self.assertEqual(len(self.fixture.organizer.started), 1)
            identify.assert_not_called()
            wait.assert_not_called()
            close.assert_not_called()

    def test_only_edition_matched_loader_is_listed(self):
        self.fixture.organizer.start_result = 704
        identity = process(182, 100, 'sksevr_loader.exe')
        with patch.object(winapi, 'process_id', return_value=182), \
                patch.object(winapi, 'process_identity', return_value=identity), \
                patch.object(winapi, 'process_running', side_effect=lambda h: False if h else None), \
                patch.object(winapi, 'wait_process', return_value=0), \
                patch.object(winapi, 'open_process_descendants', return_value=[]), \
                patch.object(winapi, 'close_process_handle'):
            try:
                _, result = self.invoke()
                current = self.svc.launcher.operation_launch(result['operationRecordId'])
                self.assertEqual(current['process']['role'], 'loader')
                self.assertEqual(current['skseLoaders'], [])
                self.assertEqual(current['exit'], 0)
                self.assertIsNone(current['gameExit'])
                self.assertEqual(current['gameExitStatus'], 'unknown')
            finally:
                worker = self.svc.launcher._observer
                self.svc.launcher.close()
                if worker:
                    worker.join(2)

    def test_multiple_games_do_not_share_one_exit_code(self):
        first = dict(process(20, 70, 'skyrimse.exe', 90), role='game', alive=False, exit=0)
        other = dict(process(22, 75, 'skyrimse.exe', 99), role='game', alive=False, exit=12)
        self.assertEqual(launch.game_outcome(None, [first]),
                         {'gameAlive': False, 'gameExit': 0, 'gameExitStatus': 'observed'})
        self.assertEqual(launch.game_outcome(None, [first, other]),
                         {'gameAlive': False, 'gameExit': None, 'gameExitStatus': 'unknown'})

    def test_skyrim_evidence_requires_the_managed_game_directory(self):
        game_name, loader_name = 'skyrimse.exe', 'skse64_loader.exe'
        game_path = os.path.join(self.game_directory, game_name)
        loader_path = os.path.join(self.game_directory, loader_name)
        images = {game_name: launch.path_key(game_path), loader_name: launch.path_key(loader_path)}
        record = launch.LaunchEvidence(None, None, None, game_name, loader_name, images, 0)
        self.assertEqual(record.verified_role(game_path), 'game')
        self.assertEqual(record.verified_role(loader_path), 'loader')
        self.assertIsNone(record.verified_role(os.path.join(self.game_directory, 'other', game_name)))
        self.assertIsNone(record.verified_role(os.path.join(self.game_directory, 'other', loader_name)))
        absent = launch.LaunchEvidence(None, None, None, game_name, loader_name, {}, 0)
        self.assertIsNone(absent.verified_role(game_path))

    def test_legacy_seeded_process_is_still_listed(self):
        self.svc.procs['seeded'] = (None, 182, 'tool')
        self.svc.launcher.identities['seeded'] = process(182, 100, 'tool.exe')
        with patch.object(winapi, 'identity_alive', return_value=True):
            row = self.svc.procs_list({})['procs'][0]
        self.assertEqual((row['key'], row['pid'], row['alive']), ('seeded', 182, True))
        self.assertIsNone(row['operationRecordId'])

    def test_shutdown_does_not_adopt_a_child_from_an_inflight_scan(self):
        self.fixture.organizer.start_result = 704
        root = process(182, 100, os.path.join(self.game_directory, 'skse64_loader.exe'))
        child = process(183, 110, os.path.join(self.game_directory, 'skyrimse.exe'))
        entered, release = threading.Event(), threading.Event()

        def discover(parents, names, limit, include):
            entered.set()
            release.wait(3)
            return [(706, child)] if include(child['path']) else []

        with patch.object(winapi, 'process_id', return_value=182), \
                patch.object(winapi, 'process_identity', return_value=root), \
                patch.object(winapi, 'process_running', side_effect=lambda h: True if h else None), \
                patch.object(winapi, 'open_process_descendants', side_effect=discover), \
                patch.object(winapi, 'close_process_handle') as close:
            try:
                _, result = self.invoke()
                self.assertTrue(entered.wait(1))
                self.svc.launcher.close()
                close.assert_not_called()
            finally:
                release.set()
                worker = self.svc.launcher._observer
                if worker:
                    worker.join(2)
            self.assertCountEqual([call.args[0] for call in close.call_args_list], [704, 706])
            current = self.svc.launcher.operation_launch(result['operationRecordId'])
            self.assertEqual(current['gameChildren'], [])
            self.assertEqual(current['gameExitStatus'], 'unknown')

    @unittest.skipUnless(os.name == 'nt', 'Win32 process observation')
    def test_background_retains_fast_loader_and_child_exit_without_http_polling(self):
        with tempfile.TemporaryDirectory(prefix='bridge-launch-probe-') as directory:
            folder = Path(directory)
            executable = Path(sys.base_prefix) / 'python.exe'
            loader = folder / 'bridge-probe-loader.exe'
            game = folder / 'bridge-probe-game.exe'
            shutil.copyfile(executable, loader)
            shutil.copyfile(executable, game)
            environment = dict(os.environ, PYTHONHOME=sys.base_prefix,
                               PATH=sys.base_prefix + os.pathsep + os.environ.get('PATH', ''))
            child_pid_file, release = folder / 'pid', folder / 'release'
            child_script = ('import os,sys,time; from pathlib import Path\n'
                            'Path(sys.argv[1]).write_text(str(os.getpid()))\n'
                            'deadline=time.monotonic()+6\n'
                            'while not Path(sys.argv[2]).exists() and time.monotonic()<deadline:\n'
                            '    time.sleep(.01)\n'
                            'os._exit(259)')
            loader_script = ('import os,subprocess,sys; '
                             'subprocess.Popen(sys.argv[1:], creationflags=subprocess.CREATE_NO_WINDOW); '
                             'os._exit(7)')
            self.svc.guard.game_exe = game.name
            self.game_directory = str(folder)
            loaders = []

            def spawn(*_):
                proc = subprocess.Popen([str(loader), '-c', loader_script, str(game),
                                         '-c', child_script, str(child_pid_file), str(release)],
                                        env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
                loaders.append(proc)
                return fake_mo2.transferred_handle(proc)

            decoy = subprocess.Popen([str(game), '-c', 'import time; time.sleep(8)'],
                                     env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
            self.fixture.organizer.startApplication = spawn
            try:
                with patch.dict(launch.SKSE_LOADERS, {game.name: loader.name}):
                    body, result = self.invoke()
                    operation_id = result['operationRecordId']
                    self.assertEqual(loaders[0].wait(3), 7)
                    end = time.monotonic() + 3
                    captured = []
                    while time.monotonic() < end:
                        with self.svc.launcher.lock:
                            captured = list(self.svc.launcher.evidence[result['key']].children.values())
                        if captured and child_pid_file.is_file():
                            break
                        time.sleep(.01)
                    self.assertTrue(captured, 'Background startup observer missed the child')
                    self.assertTrue(child_pid_file.is_file(), 'Synthetic child did not start')
                    child_handle = captured[0][0]
                    release.touch()
                    child_pid = int(child_pid_file.read_text())
                    end = time.monotonic() + 3
                    while time.monotonic() < end and winapi.process_running(child_handle) is True:
                        time.sleep(.01)
                    current = self.svc.operation_status({'id': operation_id})['launch']
                    self.assertEqual(current['exit'], 7)
                    self.assertEqual(current['skseLoaders'][0]['pid'], loaders[0].pid)
                    self.assertEqual(current['skseLoaders'][0]['exit'], 7)
                    self.assertCountEqual([child['pid'] for child in current['gameChildren']], [child_pid])
                    child = current['gameChildren'][0]
                    self.assertEqual(child['parentPid'], loaders[0].pid)
                    self.assertEqual(os.path.normcase(child['path']), os.path.normcase(str(game)))
                    self.assertGreaterEqual(child['creationTime'], current['process']['creationTime'])
                    self.assertEqual(child['exit'], 259)
                    self.assertFalse(current['gameAlive'])
                    self.assertEqual(current['gameExit'], 259)
                    self.assertEqual(current['gameExitStatus'], 'observed')
                    self.assertEqual(self.svc.procs_list({})['procs'][0], current)
                    again, replay = self.svc.ctx.operations.invoke('/run', body, self.svc.run)
                    self.assertEqual((again, replay), (200, result))
                    self.assertEqual(len(loaders), 1)
            finally:
                release.touch()
                worker = self.svc.launcher._observer
                handles = list(self.svc.launcher.owned_handles)
                self.svc.launcher.close()
                if worker:
                    worker.join(2)
                for head in loaders + [decoy]:
                    if head.poll() is None:
                        head.terminate()
                    head.wait(3)
                for handle in handles:
                    self.assertEqual(winapi.process_id(handle), 0)


if __name__ == '__main__':
    unittest.main()
