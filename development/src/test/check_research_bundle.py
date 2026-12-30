"""Exercise both extracted archives together with a synthetic organizer on loopback."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from http.client import HTTPConnection
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch


def write(path, text):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(text.encode('utf-8'))


def redirect(test, link, target):
    """Use a real NTFS junction on Windows and unlink it before fixture cleanup."""
    if os.name == 'nt':
        from _winapi import CreateJunction
        CreateJunction(str(target), str(link))
        remove = link.rmdir
    else:
        link.symlink_to(target, target_is_directory=True)
        remove = link.unlink
    test.addCleanup(lambda: remove() if os.path.lexists(link) else None)
    return remove


class BridgeHost(unittest.TestCase):
    plugin = 'plugin_mo2aibridge'
    worker_python = ''

    def setUp(self):
        import fake_mo2
        fake_mo2.install()
        config, runtime, services = (importlib.import_module(self.plugin + '.' + module)
                                     for module in ('config', 'runtime', 'services'))
        self.fx = fake_mo2.Fixture()
        self.addCleanup(self.fx.cleanup)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base, self.instance = Path(temp.name), Path(self.fx.root)
        game = self.instance/'game'
        (game/'Data').mkdir(parents=True)
        self.fx.organizer.managedGame().gameDirectory = lambda: SimpleNamespace(absolutePath=lambda: str(game))
        write(self.instance/'ModOrganizer.ini', f'[General]\ngameName=Skyrim VR\ngamePath={game.as_posix()}\n')
        cfg = config.Config({'researchAccess': True, 'vfsVerifyPathLimit': 1,
                             'researchPython': self.worker_python})
        self.svc = services.Services(self.fx.organizer, lambda fn, timeout=None: fn(), '', cfg=cfg)
        self.addCleanup(self.svc.research.close)
        self.svc.game_exe = 'FakeSkyrimVR.exe'
        self.admin, token = runtime.new_token(), 'research-' + runtime.new_token()
        get, post, fresh = self.svc.routes()
        handler = runtime.make_handler(self.admin, get, post, self.svc.ctx.operations, fresh,
                                       research_token=token, research_routes=services.RESEARCH_ROUTES)
        server, self.svc.research.port = runtime.serve(0, handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.args = SimpleNamespace(port=server.server_address[1], profile='Claude',
                                    token_file=base/'research.txt')
        write(self.args.token_file, token)


def use_research_sources():
    """Test the checkout against the three readers from an extracted Research package."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'main'))
    if importlib.util.find_spec('mo2_readers') is None:
        print('SKIPPED: put the extracted Research folder containing mo2_readers on PYTHONPATH')
        raise SystemExit(77)


def check_files(folder):
    info = json.loads((folder / 'manifest.json').read_bytes())
    files = {p.relative_to(folder).as_posix(): sha256(p.read_bytes()).hexdigest()
             for p in folder.rglob('*') if p.is_file() and p != folder / 'manifest.json'}
    if files != info['sha256']:
        raise ValueError('Bundle contents differ from the build manifest')
    return info


def run(folder, plugin, worker_python=None):
    manifest = check_files(folder)
    # The embedded MO2 interpreter needs no Autotest, sqlite3 or Research imports.
    sys.path[:0] = [str(plugin.parent), str(Path(__file__).parent)]
    before = set(sys.modules)

    class Portable(BridgeHost):
        @classmethod
        def setUpClass(cls):
            os.environ['QT_QPA_PLATFORM'] = 'offscreen'
            from PyQt6.QtWidgets import QApplication
            cls.app = QApplication.instance() or QApplication([])
            cls.app.setQuitOnLastWindowClosed(False)

        def api(self, path, body=None, *, code=200, access='research'):
            token = self.args.token_file.read_text('ascii') if access == 'research' else self.admin
            if access == 'invalid':
                token = 'invalid'
            conn = HTTPConnection('127.0.0.1', self.args.port, timeout=10)
            try:
                conn.request('GET' if body is None else 'POST', '/' + path,
                             None if body is None else json.dumps(body).encode(),
                             {'X-Token': token, 'Content-Type': 'application/json'})
                reply = conn.getresponse()
                raw = reply.read()
                self.assertNotIn(token.encode('ascii'), raw)
                self.assertEqual(reply.status, code, raw[:200])
                if code == 200:
                    self.assertEqual(reply.getheader('X-Bridge-Access'), access)
                return json.loads(raw)
            finally:
                conn.close()

        def finish(self, job, state='done'):
            self.assertFalse(job['terminal'])
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                result = self.api('research/status?id=' + job['id'])
                if result['terminal']:
                    self.assertEqual(result['state'], state, result.get('error'))
                    self.assertEqual(result['id'], job['id'])
                    if state != 'done':
                        self.assertNotIn('result', result)
                    return result
                time.sleep(.03)
            self.fail('Worker failed to settle')

        def test_agent_session_and_chained_reports(self):
            session = self.api('session')
            self.assertNotIn('ping', session)
            combined = self.api('session?include=ping')
            self.assertTrue(combined['capabilities']['sessionPing'])
            self.assertEqual(combined['serverBootId'], session['serverBootId'])
            self.assertEqual(combined['instanceId'], session['instanceId'])
            self.assertEqual(combined['ping']['profile'], self.args.profile)
            caps = session['capabilities']['research']
            self.assertTrue(caps['available'])
            digest = sha256((folder / 'manifest.json').read_bytes()).hexdigest()
            self.assertEqual(caps['manifestSha256'], digest)
            self.assertEqual(caps['version'], manifest['version'])
            self.assertEqual(caps['requiredVersion'], manifest['version'])
            self.assertEqual(caps['protocolVersion'], manifest['protocolVersion'])
            self.assertEqual(caps['requiresPython'], manifest['requiresPython'])
            self.assertGreaterEqual(tuple(map(int, caps['pythonVersion'].split('.'))), (3, 11))
            self.assertEqual(caps['modes'], ['saved', 'project', 'observe', 'generators', 'compatibility', 'downloads'])
            doc = self.api('help')['markdown']
            for name in ('start', 'cancel', 'status'):
                self.assertIn('/research/' + name, doc)
            for mode in caps['modes']:
                self.assertIn('"mode":"' + mode + '"', doc)
            self.assertEqual(self.api('research/status')['state'], 'idle')
            args = self.args
            target = dict(expectedInstance=session['instanceId'], expectedProfile=args.profile,
                          expectedServerBootId=session['serverBootId'])
            saved = self.finish(self.api('research/start', dict(mode='saved', profile=args.profile, **target)))
            self.assertEqual(saved['manifestSha256'], digest)
            self.assertEqual(saved['result']['schema'], 'mo2-bridge/saved/1')
            self.assertEqual([r['profile'] for r in saved['result']['profiles']], [args.profile])
            self.assertEqual(self.api('research/status'), saved)
            query = dict(mode='project', savedId=saved['id'], view='vfs', paths=['Data/meshes/shared.nif'])
            projected = self.finish(self.api('research/start', query, access='full'))
            self.assertEqual(projected['result']['schema'], 'mo2-bridge/project/1')
            item = projected['result']['profiles'][0]['selected'][query['paths'][0]]
            paths = ['meshes/shared.nif', 'missing']
            report = self.finish(self.api('research/start', dict(mode='observe', paths=paths, savedId=saved['id'])))
            self.assertEqual(report['result']['schema'], 'mo2-bridge/observed/1')
            found, missing = report['result']['files']
            self.assertEqual(found['origins'], item['expectedOrigins'])
            self.assertEqual(missing['status'], 'not-found')
            self.assertTrue(report['complete'])
            real = self.fx.organizer.resolvePath(found['path'])
            pins = [dict(path=found['path'], real=real, sha256=sha256(Path(real).read_bytes()).hexdigest()),
                    dict(path='missing', absent=True)]
            pinned = self.finish(self.api('research/start', dict(mode='observe', pins=pins)))
            self.assertEqual(len(pinned['result']['verification']), 2)
            self.api('research/status?id=' + saved['id'], code=400)
            self.api('research/start', dict(mode='project', savedId=pinned['id']), code=400)
            self.assertEqual(self.api('research/cancel', dict(id=pinned['id']))['state'], 'done')
            self.assertFalse(self.svc.ctx.operations.records)

        def test_worker_scopes_disabled_junction(self):
            link = self.instance / 'mods/Delta Mod/weights'
            redirect(self, link, self.instance / 'game/Data')
            profile = self.args.profile
            saved = self.finish(self.api('research/start', dict(mode='saved', profile=profile)))
            for mode in ('project', 'generators'):
                job = self.finish(self.api('research/start', dict(mode=mode, savedId=saved['id'])))
                self.assertTrue(job['complete'])
                result = job['result']
                self.assertEqual(result['issues'], [])
                self.assertFalse(result['alternativesComplete'])
                issue, = result['alternativeIssues']
                self.assertEqual((issue['mod'], issue['path'], issue['reason']), ('Delta Mod', str(link), 'redirected'))

        def test_pg_sources_are_searchable_over_http_without_changing_the_report(self):
            from zlib import crc32
            mods = self.instance / 'mods'
            write(mods / 'Gamma Mod/ParallaxGen_Diff.json', json.dumps({
                'Meshes/Shared.NIF': dict(crc32original=crc32(b'old'), crc32patched=crc32(b'pg'))}))
            for name, value in [('Alpha', 'old'), ('Beta', 'now'), ('Gamma', 'pg'), ('Delta', 'old')]:
                write(mods / (name + ' Mod/meshes/shared.nif'), value)
            self.assertEqual(self.api('session')['capabilities']['research']['pgDifferenceFilters'], ['q'])
            for mode, prefix in [('generators', ''), ('compatibility', '/profiles/0/generators')]:
                job = self.finish(self.api('research/start', dict(mode=mode, profile=self.args.profile)))
                route = 'research/status?id=' + job['id']
                paths = route + '&select=' + prefix + '/pg/manifests/0/differences'
                for query in ('Delta%20Mod', 'Meshes%5Cshared.nif', f"{crc32(b'old'):08X}"):
                    page = self.api(paths + '&q=' + query + '&limit=1')
                    self.assertEqual(page['sourceIndices'], [0])
                    row, = page['result']
                    self.assertEqual(row['inputProvider']['source'], 'Beta Mod')
                    self.assertEqual(row['winnerProvider']['source'], 'Gamma Mod')
                    self.assertEqual([(p['source'], p['relation']) for p in row['originalMatches']],
                                     [('Alpha Mod', 'overridden'), ('Delta Mod', 'disabled')])
                self.assertEqual(self.api(paths + '&q=absent-mesh')['total'], 0)
                self.api(paths + '&level=risk', code=400)
                if mode == 'compatibility':
                    findings = self.api(route + '&select=/profiles/0/findings&level=risk&q=delta%20mod')
                    found, = [r for r in findings['result'] if r['rule'] == 'pg_original_changed']
                    self.assertEqual((found['pgManifest'], found['modelIndices']), (0, [0]))
                self.assertEqual(self.api(route)['result'], job['result'])

        def test_scoped_reports_and_generator_inputs(self):
            saved = self.finish(self.api('research/start', dict(mode='saved', profile=self.args.profile)))
            path = 'research/status?id=' + saved['id']
            small = self.api(path + '&select=summary')
            self.assertNotIn('result', small)
            self.assertEqual(small['summary']['counts']['profiles'], 1)
            docs = saved['result']['profiles'][0]['documents']
            query = path + '&select=/profiles/0/documents/modlist.txt/rows'
            page = self.api(query + '&offset=1&limit=2')
            self.assertEqual(page['result'], docs['modlist.txt']['rows'][1:3])
            self.assertEqual(page['total'], len(docs['modlist.txt']['rows']))
            self.assertEqual(self.api(path), saved)
            for field in ('/profiles/1', '/profiles/-1', '/profiles/01', '/profiles/~2', '/schema&limit=1',
                          '/profiles&offset=-1', '/profiles&limit=0', '/profiles&select=/profiles'):
                self.api(path + '&select=' + field, code=400)
            result = self.finish(self.api('research/start', dict(mode='generators', savedId=saved['id'])))
            info = result['result']
            self.assertEqual(info['schema'], 'mo2-bridge/generators/1')
            self.assertEqual(info['archiveMembers'], 'not-inspected')
            self.assertEqual(self.api('research/status?select=/findings')['result'], info['findings'])
            projection = self.finish(self.api('research/start', dict(mode='project', view='vfs', savedId=saved['id'],
                                                                     paths=['Data/meshes/shared.nif'])))
            item = self.api('research/status?select=/profiles/0/selected/Data~1meshes~1shared.nif')
            self.assertEqual(item['result'], projection['result']['profiles'][0]['selected']['Data/meshes/shared.nif'])

        def test_stale_inputs_and_incomplete_data(self):
            args = self.args
            for query in [dict(mode='saved', expectedInstance='other'), dict(mode='observe', profile='Second'),
                          dict(mode='saved', executable='other'), dict(mode='project', instance='other'),
                          dict(mode='observe', paths=['../other']), dict(mode='observe', pins=[], paths=[])]:
                self.api('research/start', query, code=400)
            with patch.object(self.fx.organizer.managedGame(), 'gameDirectory', side_effect=RuntimeError):
                self.api('research/start', dict(mode='project'), code=400)
            params = dict(mode='saved', profile=args.profile)
            saved = self.finish(self.api('research/start', params))
            (self.instance / 'profiles' / args.profile / 'plugins.txt').unlink()
            self.finish(self.api('research/start', dict(mode='project', savedId=saved['id'])), 'failed')
            self.assertFalse(self.finish(self.api('research/start', params))['complete'])
            with patch.object(self.fx.organizer, 'modsPath', return_value=str(self.instance / 'different')):
                failure = self.finish(self.api('research/start', params), 'failed')
                self.assertIn('Saved paths differ', failure['error'])

        def test_drift_while_observing(self):
            def invalidate(path):
                self.svc.event_log.add('plugins.moved')
                return []
            with patch.object(self.fx.organizer, 'getFileOrigins', side_effect=invalidate):
                query = dict(mode='observe', paths=['mesh.nif'])
                self.finish(self.api('research/start', query), 'failed')
            original = self.svc.research._exchange
            def switched(*args):
                report = original(*args)
                self.fx.organizer._profile = 'Second'
                return report
            with patch.object(self.svc.research, '_exchange', side_effect=switched):
                failure = self.finish(self.api('research/start', dict(mode='saved')), 'failed')
                self.assertIn('Profile', failure['error'])

        def test_busy_cancel_timeout_and_close(self):
            jobs = self.svc.research
            module = sys.modules[self.plugin + '.research_jobs']
            original = jobs._exchange
            def block(process, inputs):
                active.set()
                self.assertTrue(resume.wait(8))
                return original(process, inputs)
            for reason in ('cancel', 'close', 'timeout'):
                active, resume = threading.Event(), threading.Event()
                with self.subTest(reason=reason), patch.object(jobs, '_exchange', side_effect=block), \
                        patch.object(module, 'COMPATIBILITY_TIMEOUT', 1 if reason == 'timeout' else 30):
                    job = self.api('research/start', dict(mode='compatibility'))
                    try:
                        self.assertTrue(active.wait(5))
                        process = jobs.process
                        self.assertEqual(self.api('research/status')['id'], job['id'])
                        self.assertTrue(self.api('ping')['ok'])
                        self.api('research/start', dict(mode='saved'), code=400)
                        self.api('research/cancel', dict(id='wrong'), code=400)
                        if reason == 'cancel':
                            self.api('research/cancel', dict(id=job['id']))
                        elif reason == 'close':
                            jobs.close()
                        process.wait(timeout=5)
                    finally:
                        resume.set()
                    self.finish(job, 'timedOut' if reason == 'timeout' else 'cancelled')
                    self.assertIsNone(jobs.process)
            self.finish(self.api('research/start', dict(mode='saved')))

        def test_qt_main_thread_dispatch(self):
            from PyQt6.QtCore import QCoreApplication, QEventLoop, QTimer
            module = sys.modules[self.plugin + '.runtime']
            app = QCoreApplication.instance() or QCoreApplication([])
            original_path = app.property('dataPath')
            app.setProperty('dataPath', str(self.instance))
            self.addCleanup(app.setProperty, 'dataPath', original_path)
            runner = module.MainThreadRunner()
            self.addCleanup(runner.close)
            for owner in (self.svc, self.svc.ctx, self.svc.reader, self.svc.guard):
                owner.run_main = runner.call
            calls = []
            organizer = self.fx.organizer
            original_profile = organizer.profile
            def profile():
                calls.append(threading.get_ident())
                return original_profile()
            def compare():
                return self.finish(self.api('research/start', dict(mode='observe', paths=['meshes/shared.nif'])))
            timer, loop, ticks = QTimer(), QEventLoop(), []
            with patch.object(organizer, 'profile', side_effect=profile), ThreadPoolExecutor(1) as pool:
                task = pool.submit(compare)
                def tick():
                    ticks.append(time.monotonic())
                    if task.done():
                        loop.quit()
                timer.timeout.connect(tick)
                timer.start(5)
                loop.exec()
                timer.stop()
                self.assertTrue(task.result()['complete'])
            self.assertGreater(len(ticks), 1)
            self.assertGreater(len(calls), 2)
            self.assertEqual(set(calls), {threading.get_ident()})

        def test_changed_package_refuses_launch(self):
            jobs = sys.modules[self.plugin + '.research_jobs']
            damaged = dict(hashes={jobs.WORKER: '0' * 64}, digest='invalid')
            with patch.object(jobs, '_manifest', return_value=(damaged, None)), \
                    patch.object(jobs.subprocess, 'Popen') as create:
                report = self.finish(self.api('research/start', dict(mode='saved')), 'failed')
                self.assertIn('package', report['error'])
                create.assert_not_called()
            self.assertTrue(self.api('ping')['ok'])

        def test_api_only_package(self):
            self.assertEqual(manifest['version'], sys.modules[self.plugin].__version__)
            self.assertTrue(Path(sys.modules[self.plugin].__file__).is_relative_to(plugin))
            self.assertTrue(sys.modules[self.plugin].BUILD_SHA256)
            self.assertNotIn('launcher', manifest)
            self.assertFalse((folder / 'Research.cmd').exists())
            self.assertFalse((folder / 'mo2aibridge_research/__main__.py').exists())
            files = manifest['sha256']
            self.assertEqual(manifest['requiresPython'], 'CPython >=3.11 x64')
            self.assertNotIn('python', manifest)
            self.assertFalse((folder / 'python').exists())
            self.assertTrue(all(k == 'LICENSE' or Path(k).suffix in ('.py', '.md') for k in files))
            self.assertIn('mo2aibridge_research/compatibility/check.py', files)
            self.assertFalse(any(k.startswith(('skyrim_autotest/', 'compatibility/')) for k in files))
            self.assertEqual({k for k in files if k.startswith('mo2_readers/')},
                             {'mo2_readers/' + name + '.py' for name in
                              ('__init__', 'bridge_vfs', 'mo2_profile', 'pex_format')})
            pin = json.loads((Path(__file__).resolve().parents[2] / 'tools' / 'readers.lock.json').read_bytes())
            for key in ('source', 'revision', 'tag'):
                self.assertEqual(manifest['sharedReaders'][key], pin[key])
            for name, digest in pin['sha256'].items():
                self.assertEqual(files['mo2_readers/' + name], digest)

        def test_no_interpreter_does_not_disable_bridge(self):
            jobs = sys.modules[self.plugin + '.research_jobs']
            with patch.object(jobs.research_python, 'find', return_value=None), \
                    patch.object(jobs.subprocess, 'Popen') as launch:
                caps = self.api('session')['capabilities']['research']
                self.assertTrue(caps['installed'])
                self.assertFalse(caps['available'])
                self.assertEqual(caps['reason'], 'pythonUnavailable')
                self.assertIsNone(caps['pythonVersion'])
                error = self.api('research/start', {'mode': 'saved'}, code=400)
                self.assertIn('pythonUnavailable', str(error))
                self.assertIn('python.org/downloads/windows/', str(error))
                self.assertTrue(self.api('ping')['ok'])
                self.assertEqual(self.api('research/status')['state'], 'idle')
                launch.assert_not_called()

        def test_interpreter_selected_locally_and_isolated(self):
            jobs = sys.modules[self.plugin + '.research_jobs']
            runtime = jobs.research_python
            selected = runtime.find(self.worker_python)
            self.assertIsNotNone(selected)
            self.svc.cfg.values['researchPython'] = str(selected[1])
            with patch.object(runtime, '_candidates', side_effect=AssertionError('Unexpected fallback')), \
                    patch.object(jobs.subprocess, 'Popen', wraps=jobs.subprocess.Popen) as launch:
                caps = self.api('session')['capabilities']['research']
                self.assertTrue(caps['available'])
                self.assertEqual(caps['pythonVersion'], f'3.{selected[0]}')
                for field in ('researchPython', 'python', 'executable'):
                    self.api('research/start', {'mode': 'saved', field: str(selected[1])}, code=400)
                launch.assert_not_called()
                self.finish(self.api('research/start', {'mode': 'saved'}))
                launch.assert_called_once()
                self.assertEqual(launch.call_args.args[0], [
                    str(selected[1]), '-I', '-B', '-S', '-X', 'utf8', str(folder / jobs.WORKER)])
                self.assertEqual(launch.call_args.kwargs['cwd'], selected[1].parent)

        def test_analyzer_matches_this_checkout(self):
            source = Path(__file__).resolve().parents[1] / 'main' / 'mo2aibridge_research'
            expected = {p.relative_to(source.parent).as_posix(): sha256(
                p.read_bytes().replace(b'\r\n', b'\n')).hexdigest() for p in source.rglob('*.py')}
            shipped = {p: digest for p, digest in manifest['sha256'].items()
                       if p.startswith('mo2aibridge_research/') and p.endswith('.py')}
            self.assertEqual(expected, shipped)

        def test_downloads_separate_shared_flags_from_installed_components(self):
            files = self.instance / 'downloads'
            name = 'Alpha Mod-101-1-0.7z'
            alias = '1_' + name
            original = files / name
            (files / alias).write_bytes(original.read_bytes())
            meta = '[General]\ngameName=SkyrimSE\nmodID=101\nfileID=22\nurl=SECRET\n'
            for item in (name, alias):
                write(files / (item + '.meta'), meta + 'installed=false\n')
            write(files / 'SDK.zip', 'sdk')
            write(files / 'SDK.zip.meta', meta.replace('fileID=22', 'fileID=23') + 'installed=true\n')
            write(files / 'manual.rar', 'manual')
            installed = self.instance / 'mods/Alpha Mod/meta.ini'
            write(installed, installed.read_text('utf-8') + '[installedFiles]\nsize=1\n1\\modid=101\n1\\fileid=22\n')
            baseline = {f: f.read_bytes() for f in self.instance.rglob('*') if f.is_file()}
            saved = self.finish(self.api('research/start', dict(mode='saved', profile=self.args.profile)))
            query = dict(mode='downloads', archives=[name, alias, 'SDK.zip', 'manual.rar'], savedId=saved['id'])
            job = self.finish(self.api('research/start', query))
            self.assertTrue(job['complete'], job['result']['issues'])
            data = job['result']
            self.assertEqual(data['schema'], 'mo2-bridge/downloads/1')
            self.assertEqual(data['identicalArchives'], [[name, alias]])
            self.assertNotIn('SECRET', json.dumps(data))
            main, copy, sdk, local = data['archives']
            self.assertEqual(main['sha256'], sha256(original.read_bytes()).hexdigest())
            self.assertTrue(main['nameLinked'] and main['statusMismatch'])
            self.assertEqual(main['matches'][0]['evidence'], 'nameAndIds')
            self.assertEqual(main['matches'][0]['enabled'], {self.args.profile: True})
            self.assertEqual(copy['matches'][0]['evidence'], 'idsOnly')
            self.assertIsNone(copy['statusMismatch'])
            self.assertEqual(sdk['matches'][0]['evidence'], 'sameMod')
            self.assertFalse(sdk['nameLinked'])
            self.assertTrue(sdk['statusMismatch'])
            self.assertIsNone(local['sidecarSha256'])
            self.assertEqual(local['downloadState'], 'downloaded')
            page = self.api('research/status?id=' + job['id'] + '&select=/archives&offset=1&limit=1')
            self.assertEqual(page['result'], [copy])
            catalog = self.finish(self.api('research/start', dict(mode='downloads', profile=self.args.profile)))
            self.assertTrue(all(row['sha256'] is None for row in catalog['result']['archives']))
            self.assertEqual(baseline, {f: f.read_bytes() for f in self.instance.rglob('*') if f.is_file()})

        def test_downloads_confined_to_manager_root(self):
            body = dict(mode='downloads')
            self.api('research/start', body, code=403, access='invalid')
            for bad in (None, [], 'a.zip', [1], ['../a.zip'], ['a.zip', 'A.ZIP'], ['a.zip.meta'],
                        ['CON.zip'], [r'C:\test.zip'], ['x:a.zip'], [f'{i}.zip' for i in range(257)]):
                self.api('research/start', dict(body, archives=bad), code=400)
            self.api('research/start', dict(body, downloadsPath='D:/'), code=400)
            with patch.object(self.fx.organizer, 'downloadsPath', return_value=str(self.instance / 'other')):
                self.finish(self.api('research/start', body), state='failed')
            missing = self.finish(self.api('research/start', dict(body, archives=['missing.zip'])))
            self.assertFalse(missing['complete'])
            self.assertEqual(missing['result']['issues'], [dict(archive='missing.zip', reason='not-found')])

        def test_profile_menu_and_agent_share_one_worker_report(self):
            from PyQt6.QtTest import QTest
            package = importlib.import_module(self.plugin)
            with patch.object(sys.modules['mobase'], 'IPluginInstallerSimple', object, create=True):
                bridge, _, tool = package.createPlugins()
            bridge._svc = self.svc
            tool.display()
            window = tool._dialog
            self.addCleanup(window.close)
            identifier = window.job
            self.assertTrue(identifier, window.status.text())
            self.assertIn(identifier, window.identity.text())
            deadline = time.monotonic() + 20
            while window.timer.isActive() and time.monotonic() < deadline:
                QTest.qWait(20)
            job = self.api('research/status?id=' + identifier)
            self.assertEqual(job['state'], 'done', job.get('error'))
            self.assertEqual(job['profile'], self.args.profile)
            self.assertEqual(job['mode'], 'compatibility')
            self.assertEqual(job['result'], window.report, window.status.text())
            profile, = window.report['profiles']
            self.assertEqual(profile['profile'], self.args.profile)
            self.assertEqual(window.table.topLevelItemCount(), len(profile['findings']))
            self.assertTrue(window.copy.isEnabled())
            self.assertFalse(self.svc.ctx.operations.records)

        def test_compatibility_all_profiles_and_pages(self):
            caps = self.api('session')['capabilities']['research']
            self.assertGreater(caps['compatibilityTimeoutSec'], caps['timeoutSec'])
            original = {f: f.read_bytes() for f in self.instance.rglob('*') if f.is_file()}
            job = self.api('research/start', dict(mode='compatibility'))
            self.assertEqual(job['timeoutSec'], caps['compatibilityTimeoutSec'])
            report = self.finish(job)
            data = report['result']
            self.assertEqual(data['schema'], 'skyrim-autotest/compatibility/1')
            self.assertEqual(data['source'], 'saved')
            self.assertIs(data['liveVerified'], False)
            self.assertIs(data['readComplete'], report['complete'])
            # Second has no order files. Partial evidence is still a finished job.
            self.assertIs(report['complete'], False)
            self.assertEqual([p['profile'] for p in data['profiles']], [self.args.profile, 'Second'])
            path = 'research/status?id=' + report['id'] + '&select='
            summary = self.api(path + 'summary')
            self.assertNotIn('result', summary)
            self.assertEqual(summary['summary']['profiles'], [
                dict(profile=p['profile'], counts=p['counts']) for p in data['profiles']])
            self.assertIs(summary['summary']['readComplete'], False)
            findings = data['profiles'][0]['findings']
            self.assertTrue(findings)
            page = self.api(path + '/profiles/0/findings&offset=0&limit=1')
            self.assertEqual((page['total'], page['result']), (len(findings), findings[:1]))
            section = path + '/profiles/0/findings'
            filtered = self.api(section + '&q=' + findings[0]['rule'].upper()
                                + '&level=' + findings[0]['level'] + '&limit=1')
            self.assertEqual((filtered['sourceIndices'], filtered['result']), ([0], findings[:1]))
            self.assertEqual(filtered['unfilteredTotal'], len(findings))
            self.assertEqual(self.api(section + '&q=__no_match__')['total'], 0)
            self.api(section + '&level=invalid', code=400)
            self.api(path + 'summary&q=invalid', code=400)
            self.assertEqual(self.api(path + '/profiles/0/findings/0/rule')['result'], findings[0]['rule'])
            self.assertEqual(self.api(path + '/recommendations')['result'], data['recommendations'])
            self.assertEqual(original, {f: f.read_bytes() for f in self.instance.rglob('*') if f.is_file()})
            self.assertFalse(self.svc.ctx.operations.records)

        def test_compatibility_reuses_only_the_selected_saved_inputs(self):
            def start(**params):
                return self.api('research/start', dict(mode='compatibility', **params), access='full')
            saved = self.finish(self.api('research/start', dict(mode='saved')))
            by_id = self.finish(start(profile=self.args.profile, savedId=saved['id']))
            direct = self.finish(start(profile=self.args.profile))
            self.assertEqual(by_id['result'], direct['result'])
            profile, = direct['result']['profiles']
            self.assertEqual(profile['profile'], self.args.profile)
            # Changing the *other* profile invalidates the original saved set before filtering.
            write(self.instance/'profiles/Second/plugins.txt', '*Added.esp')
            self.finish(start(profile=self.args.profile, savedId=saved['id']), 'failed')
            saved = self.finish(self.api('research/start', dict(mode='saved', profile=self.args.profile)))
            self.finish(start(savedId=saved['id'], profile='Second'), 'failed')
            self.finish(start(profile='absent'), 'failed')

        def test_compatibility_distinguishes_errors_from_missing_coverage(self):
            # All order inputs are readable. Missing game files are real findings.
            folder = self.instance / 'profiles' / self.args.profile
            write(folder / 'plugins.txt', '# implicit masters\n')
            write(folder / 'loadorder.txt', 'Skyrim.esm\nUpdate.esm\nDawnguard.esm\n'
                                            'HearthFires.esm\nDragonborn.esm\nSkyrimVR.esm\n')
            write(folder / 'SkyrimVR.ini', '[Archive]\nsResourceArchiveList=Sample.bsa\n')
            mods = self.instance / 'mods'
            order = ''.join('-' + mod.name + '\n' for mod in mods.iterdir() if mod.is_dir())
            write(folder / 'modlist.txt', order)
            link = mods / 'Delta Mod/weights'
            redirect(self, link, self.instance / 'game/Data')
            body = dict(mode='compatibility', profile=self.args.profile)
            disabled = self.finish(self.api('research/start', body))
            self.assertTrue(disabled['complete'])
            self.assertEqual(disabled['result']['projectionIssues'], [])
            row, = disabled['result']['profiles']
            self.assertGreater(row['counts']['error'], 0)
            self.assertIn(('review', 'generator_alternative_unreadable'),
                          [(f['level'], f['rule']) for f in row['findings']])

            write(folder / 'modlist.txt', order.replace('-Delta Mod', '+Delta Mod'))
            enabled = self.finish(self.api('research/start', body))
            self.assertFalse(enabled['complete'])
            self.assertGreater(enabled['result']['profiles'][0]['counts']['gap'], 0)
            issue, = enabled['result']['projectionIssues']
            self.assertEqual((issue['mod'], issue['path'], issue['reason']), ('Delta Mod', str(link), 'redirected'))

        def test_compatibility_admission(self):
            body = dict(mode='compatibility')
            self.api('research/start', body, access='invalid', code=403)
            for key in ('saved', 'instance', 'roots', 'paths', 'output', 'archive_listings',
                        'executable', 'sevenZip', 'autotest', 'port', 'token', 'profiles'):
                self.api('research/start', {**body, key: 'untrusted'}, code=400)
            for key in ('savedId', 'expectedInstance', 'expectedServerBootId', 'expectedProfile'):
                self.api('research/start', {**body, key: 'wrong'}, code=400)
            self.api('research/start', dict(body, profile='../escape'), code=400)
            with patch.object(self.fx.organizer.managedGame(), 'gameDirectory', side_effect=RuntimeError):
                self.api('research/start', body, code=400)
            self.assertEqual(self.api('research/status')['state'], 'idle')

    Portable.plugin = plugin.name
    if worker_python:
        Portable.worker_python = str(worker_python.resolve(strict=True))
    result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(Portable))
    check_files(folder)
    imports = {'mo2aibridge_research', 'mo2_readers', 'skyrim_autotest', 'compatibility', 'sqlite3'} & (set(sys.modules) - before)
    if imports:
        raise AssertionError('Unexpected imports in Bridge host: ' + repr(imports))
    return result.wasSuccessful() and not result.skipped


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('client', type=Path, help='Extracted research folder containing manifest.json')
    parser.add_argument('plugin', type=Path, help='Extracted mo2aibridge folder containing _build.py')
    parser.add_argument('--worker-python', type=Path, help='Test a specific local CPython x64 executable')
    args = parser.parse_args()
    raise SystemExit(0 if run(args.client.resolve(), args.plugin.resolve(), args.worker_python) else 1)
