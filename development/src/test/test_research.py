"""Offline profile export, change detection and read-only HTTP against fake_mo2."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if importlib.util.find_spec('skyrim_autotest') is None:
    print('SKIPPED: put Skyrim Autotest on PYTHONPATH for the research CLI tests')
    raise SystemExit(77)

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import saved_profiles
import observe
import profile_layers

CLI = Path(saved_profiles.__file__).with_name('research.py')


def write(path, text):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(text.encode('utf-8'))


class Saved(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.instance = base / 'reader'
        self.output = base / 'report'
        self.ini = self.instance / 'ModOrganizer.ini'
        self.home = base / 'data home'
        self.game = base / 'game'
        self.a, self.b = [self.home / 'my profiles' / name for name in ('Альфа', 'Beta')]
        write(self.ini, '[General]\ngameName=Skyrim Special Edition\n'
              f'gamePath=@ByteArray({self.game.as_posix()})\nselected_profile=@ByteArray(Beta)\n'
              f'[Settings]\nbase_directory="{self.home.as_posix()}"\n'
              'profiles_directory=%BASE_DIR%/my profiles\nmod_directory=installed\n'
              'download_directory=%BASE_DIR%/archives\noverwrite_directory=%BASE_DIR%/changes\n[Secrets]\nkey=must-never-appear\n')
        for p in (self.a, self.b):
            write(p / 'modlist.txt', '\ufeff# order\r\n\n+Upper\n+Lower\n-Skip\n-X_separator\n'
                  '*DLC: Dawnguard\n*Creation Club: CC1\n')
            write(p / 'plugins.txt', '*Alpha.esp\nBeta.esp\n')
            write(p / 'loadorder.txt', 'Skyrim.esm\ncc1.esl\nUnknown.esp\nAlpha.esp\nBeta.esp\n')

    def test_order_and_hashes_for_multiple_saved_profiles(self):
        write(self.b / 'modlist.txt', '+Lower\n-Upper\n')
        with patch('socket.socket', side_effect=AssertionError('network in saved mode')):
            result = saved_profiles.export(self.instance, self.output)
        self.assertTrue(result['complete'])
        self.assertFalse({'mobase', 'PyQt6', 'PySide6'}.intersection(sys.modules))
        self.assertEqual(result['selectedProfile'], 'Beta')
        self.assertEqual(result['paths']['downloads'], str(self.home/'archives'))
        self.assertEqual(result['paths']['mods'], str(self.home/'installed'))
        self.assertEqual(result['paths']['overwrite'], str(self.home/'changes'))
        self.assertEqual(result['paths']['game'], str(self.game))
        self.assertEqual(len(result['profiles']), 2)
        self.assertNotIn('must-never-appear', (self.output / 'saved.json').read_text('utf-8'))
        self.assertFalse(result['atomic'])
        a = next(p for p in result['profiles'] if p['profile'] == self.a.name)
        self.assertEqual(a['pluginCounts'], {'implicit': 2, 'starred': 1, 'unknown': 1, 'unstarred': 1})
        self.assertEqual(a['documents']['modlist.txt']['rows'][2], dict(marker='+', name='Upper'))
        for name, doc in a['documents'].items():
            self.assertEqual(doc['sha256'], hashlib.sha256((self.a / name).read_bytes()).hexdigest())
            self.assertEqual(doc['path'], str(self.a / name))
            self.assertEqual([r.get('text') if 'text' in r else r['marker'] + r['name'] for r in doc['rows']],
                             (self.a / name).read_text('utf-8-sig').splitlines())

    def run_cli(self, *args):
        return subprocess.run([sys.executable, '-B', CLI, 'saved', '--instance', self.instance, *args],
                              capture_output=True, timeout=15)

    def test_stdout_utf8_stable_no_files_or_tracebacks(self):
        original = {p: p.read_bytes() for p in self.instance.parent.rglob('*') if p.is_file()}
        a, b = self.run_cli(), self.run_cli()
        self.assertEqual((a.returncode, a.stderr), (0, b''))
        self.assertEqual(a.stdout, b.stdout)
        self.assertEqual(json.loads(a.stdout.decode('utf-8'))['schema'], 'mo2-bridge/saved/1')
        self.assertIn(self.a.name.encode(), a.stdout)
        self.assertNotIn(b'must-never-appear', a.stdout)
        self.assertEqual(original, {p: p.read_bytes() for p in self.instance.parent.rglob('*') if p.is_file()})
        refused = self.run_cli('--profile', 'absent')
        self.assertEqual((refused.returncode, refused.stdout), (2, b''))
        self.assertNotIn(b'Traceback', refused.stderr)
        (self.a / 'modlist.txt').unlink()
        partial = self.run_cli('--profile', self.a.name)
        self.assertEqual(partial.returncode, 1)
        report = json.loads(partial.stdout)
        self.assertFalse(report['complete'])
        docs = report['profiles'][0]['documents']
        self.assertEqual(docs['modlist.txt']['status'], 'missing')
        self.assertEqual(docs['loadorder.txt']['status'], 'present')

    def test_isolated_python_explicit_autotest_import(self):
        package_root = Path(saved_profiles.skyrim_autotest.__file__).parents[1]
        command = [sys.executable, '-B', '-I', '-X', 'utf8', CLI, 'saved',
                   '--instance', self.instance, '--autotest', package_root]
        result = subprocess.run(command, capture_output=True, timeout=15)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        self.assertEqual(json.loads(result.stdout), saved_profiles.export(self.instance))

    def test_missing_modlist_cannot_appear_during_read(self):
        (self.a / 'modlist.txt').unlink()
        original = saved_profiles._profile
        def change(path, game):
            record = original(path, game)
            write(path / 'modlist.txt', '+New')
            return record
        with patch.object(saved_profiles, '_profile', change), self.assertRaises(ValueError):
            saved_profiles.export(self.instance, self.output, profiles=[self.a.name])
        self.assertFalse(self.output.exists())

    def test_missing_and_malformed_do_not_invent_disabled_plugins(self):
        (self.a / 'plugins.txt').unlink()
        write(self.a / 'modlist.txt', '+../escape\n?new\n+Upper\n+upper\n')
        result = saved_profiles.export(self.instance, self.output, profiles=[self.a.name])
        self.assertFalse(result['complete'])
        self.assertEqual(len(result['profiles']), 1)
        profile = result['profiles'][0]
        self.assertEqual(profile['pluginCounts'], {'unknown': 5})
        self.assertEqual(profile['documents']['plugins.txt']['status'], 'missing')
        rows = profile['documents']['modlist.txt']['rows']
        self.assertEqual([r['text'] for r in rows if r.get('unknown')], ['+../escape', '?new', '+upper'])

    def test_qsettings_escaped_unicode_and_literal_backslashes(self):
        self.assertEqual(saved_profiles._setting(r'@ByteArray(\xd0\xa2\xd0\xb5\xd1\x81\xd1\x82\x30\x31)'), 'Тест01')
        self.assertEqual(saved_profiles._setting(r'@ByteArray(D:\\\xd0\xa2\\xfc)'), 'D:\\Т\\xfc')

    def test_undecodable_document_retains_hash_and_marks_partial(self):
        (self.b / 'loadorder.txt').write_bytes(b'\xff\x00')
        record = saved_profiles.export(self.instance, profiles=['Beta'])['profiles'][0]
        self.assertFalse(record['complete'])
        self.assertEqual(record['documents']['loadorder.txt']['error'], 'undecodable')
        self.assertEqual(record['documents']['loadorder.txt']['sha256'], hashlib.sha256(b'\xff\x00').hexdigest())

    def test_pin_change_including_optional_file_creation_discards_export(self):
        for action in ('added', 'changed', 'ini', 'new profile'):
            with self.subTest(action=action):
                optional = self.a / 'plugins.txt'
                optional.unlink(missing_ok=True)
                original = saved_profiles.profile_inputs.pinned_order_documents
                def change(*args):
                    if action == 'added':
                        write(optional, '*New.esp\n')
                    elif action == 'changed':
                        write(self.b / 'loadorder.txt', 'New.esp\n')
                    elif action == 'ini':
                        write(self.ini, self.ini.read_text('utf-8') + '\na=1\n')
                    else:
                        (self.b.parent / 'new').mkdir(exist_ok=True)
                    return original(*args)
                with patch.object(saved_profiles.profile_inputs, 'pinned_order_documents', change), self.assertRaises(ValueError):
                    saved_profiles.export(self.instance, self.output)
                self.assertFalse(self.output.exists())

    def test_refuse_existing_output_or_output_under_any_source(self):
        for output in (self.instance/'export', self.home/'x', self.game/'y', self.output.parent):
            with self.subTest(output=output), self.assertRaises(ValueError):
                saved_profiles.export(self.instance, output)
        with self.assertRaises(ValueError):
            saved_profiles.export(self.instance, self.output, profiles=['../reader'])
        self.assertFalse(self.output.exists())

    def make_layers(self):
        self.mods = self.home / 'installed'
        for name in ('Upper', 'Lower', 'Skip', 'Unlisted', 'X_separator'):
            write(self.mods / name / 'Alpha.esp', name)
        write(self.mods / 'Upper/Root/probe.dll', 'mod')
        write(self.mods / 'Upper/meta.ini', 'metadata')
        write(self.mods / 'Upper/hide.mohidden/x', 'hidden')
        write(self.mods / 'Upper/y.MOHIDDEN', 'hidden')
        write(self.mods / 'Upper/mesh.nif', 'upper')
        write(self.mods / 'Lower/MESH.NIF', 'lower')
        write(self.home / 'changes/mesh.nif', 'overwrite')
        write(self.home / 'changes/root/PROBE.dll', 'overwrite')
        write(self.game / 'Data/mesh.nif', 'base')
        write(self.game / 'Data/probe.dll', 'data')
        write(self.b / 'modlist.txt', '+Lower\n-Upper\n')
        return saved_profiles.export(self.instance)

    def test_layers_are_shared_and_root_stays_separate(self):
        saved = self.make_layers()
        with patch.object(profile_layers, '_scan', wraps=profile_layers._scan) as scan:
            index = profile_layers.build(saved)
            self.assertTrue(index.complete)
            self.assertEqual((index.source_count, index.physical_files), (6, 11))
            a, b = self.a.name, self.b.name
            for name, expected in [(a, ['Overwrite', 'Upper', 'Lower', 'Data']),
                                   (b, ['Overwrite', 'Lower', 'Data'])]:
                layers = index.layers(name)
                self.assertEqual([layer['name'] for layer in layers], expected)
                rows = {(r['namespace'], r['path'].lower()): r['providers'] for r in index.project(name)}
                self.assertEqual(len(rows), 4)
                mesh = rows['Data', 'mesh.nif']
                self.assertEqual([p['name'] for p in mesh], expected)
                self.assertEqual([p['priority'] for p in mesh], list(range(len(expected))))
                self.assertEqual(rows['Data', 'probe.dll'][0]['kind'], 'data')
                self.assertEqual(rows['Root', 'probe.dll'][0]['kind'], 'overwrite')
                for providers in rows.values():
                    for provider in providers:
                        self.assertEqual(Path(provider['path']).stat().st_size, provider['size'])
            self.assertEqual(scan.call_count, index.source_count)
            plugins = {row['name']: row for row in index.plugin_sources(a)}
            self.assertEqual({k: row['enabled'] for k, row in plugins.items()},
                             {'Upper': True, 'Lower': True, 'Skip': False, 'Unlisted': None})
            self.assertIsNone(plugins['Skip']['priority'])
            self.assertEqual(plugins['Lower']['priority'], 2)
            index.recheck()
            self.assertEqual(scan.call_count, 2 * index.source_count)

    def test_projection_rechecks_content_metadata_and_profile_scope(self):
        saved = self.make_layers()
        index = profile_layers.build(saved)
        write(self.mods/'Upper/mesh.nif', 'changed size')
        with self.assertRaisesRegex(ValueError, 'Physical layer changed'):
            index.recheck()
        index = profile_layers.build(saved)
        write(self.mods/'Created/extra', 'added')
        with self.assertRaisesRegex(ValueError, 'Installed directories'):
            index.recheck()
        index = profile_layers.build(saved)
        write(self.b / 'modlist.txt', '-Lower\n')
        with self.assertRaises(ValueError):
            index.recheck()

    def test_project_paths_and_missing_mod(self):
        self.make_layers()
        write(self.b / 'modlist.txt', '+Missing\n')
        saved = saved_profiles.export(self.instance)
        report = profile_layers.summary(saved, ['Data/MESH.NIF', 'Data\\mesh.nif', 'Root/probe.dll', 'Data/absent'])
        self.assertFalse(report['complete'])
        self.assertEqual(report['issues'], [dict(profile=self.b.name, mod='Missing', reason='missing-mod')])
        first = next(r for r in report['profiles'] if r['profile'] == self.a.name)
        self.assertEqual((first['data'], first['overwriteRoot'], first['contested']), (3, 1, 3))
        self.assertIsNone(first['selected']['Data/absent'])
        self.assertEqual(first['selected']['Data/MESH.NIF'], first['selected']['Data\\mesh.nif'])
        self.assertEqual(len(first['selected']['Root/probe.dll']['providers']), 2)
        for path in ('Root/../probe.dll', 'C:/data/x', 'Data//x', 'game.ini', 'Data/NUL', 'Root/x.', 'Data/*.dds'):
            with self.assertRaises(ValueError):
                profile_layers.summary(saved, [path])

    def test_project_cli_subset_and_missing_document(self):
        self.make_layers()
        (self.b / 'loadorder.txt').unlink()
        result = subprocess.run([sys.executable, '-B', CLI, 'project', '--instance', self.instance,
                                 '--profile', self.b.name, '--path', 'Data/Alpha.esp'],
                                capture_output=True, timeout=15)
        self.assertEqual((result.returncode, result.stderr), (1, b''))
        report = json.loads(result.stdout)
        self.assertEqual(report['schema'], 'mo2-bridge/project/1')
        self.assertEqual(report['source'], 'inferred')
        self.assertFalse(report['complete'])
        self.assertEqual(report['issues'], [dict(profile='Beta', document='loadorder.txt', reason='missing')])
        profile, = report['profiles']
        self.assertEqual(profile['profile'], 'Beta')
        self.assertEqual(profile['selected']['Data/Alpha.esp']['providers'][0]['name'], 'Lower')

    def test_overlap_cannot_be_counted_twice(self):
        self.make_layers()
        write(self.ini, self.ini.read_text('utf-8').replace('%BASE_DIR%/changes', '%BASE_DIR%/installed/Upper'))
        with self.assertRaisesRegex(ValueError, 'Overlapping physical layers'):
            profile_layers.build(saved_profiles.export(self.instance))

    @unittest.skipUnless(os.name == 'nt', 'Windows long path')
    def test_windows_long_path(self):
        saved = self.make_layers()
        parent = self.mods / 'Upper'
        for component in ('a' * 120, 'b' * 120):
            parent = parent / component
            folder = Path('\\\\?\\' + str(parent))
            folder.mkdir()
            self.addCleanup(folder.rmdir)
        file = folder / 'long.dds'
        file.write_bytes(b'dds')
        self.addCleanup(file.unlink)
        index = profile_layers.build(saved)
        self.assertTrue(index.complete)
        item, = [r for r in index.project(self.a.name) if r['path'].endswith('long.dds')]
        self.assertEqual(Path(item['providers'][0]['path']).read_bytes(), b'dds')

    def test_redirects_reported_even_for_unlisted_mods_and_never_followed(self):
        saved = self.make_layers()
        for link in (self.mods / 'Upper/redirect', self.mods / 'redirect'):
            if os.name == 'nt':
                from _winapi import CreateJunction
                CreateJunction(str(self.game), str(link))
                self.addCleanup(link.rmdir)
            else:
                link.symlink_to(self.game, target_is_directory=True)
        index = profile_layers.build(saved)
        self.assertFalse(index.complete)
        self.assertEqual([i['reason'] for i in index.issues], ['redirected', 'redirected'])
        self.assertEqual(index.physical_files, 11)
        self.assertFalse(any('redirect' in row['path'] for row in index.project(self.a.name)))
        index.recheck()


@unittest.skipUnless(importlib.util.find_spec('PyQt6') and os.name == 'nt', 'Standalone Windows PyQt6')
class Web(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(CLI.parents[1] / "src" / "main"))
        import fake_mo2
        fake_mo2.install()
        from plugin_mo2aibridge import config, runtime, services
        self.fx = fake_mo2.Fixture()
        self.addCleanup(self.fx.cleanup)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base, instance = Path(temp.name), Path(self.fx.root)
        write(instance/'ModOrganizer.ini', '[General]\ngameName=Skyrim VR\n')
        saved_profiles.export(instance, base/'saved', profiles=['Claude'])
        self.svc = services.Services(self.fx.organizer, lambda fn, timeout=None: fn(), '',
                                     cfg=config.Config({'researchAccess': True, 'vfsVerifyPathLimit': 1}))
        self.svc.game_exe = 'FakeSkyrimVR.exe'
        self.admin, token = runtime.new_token(), 'research-' + runtime.new_token()
        get, post, fresh = self.svc.routes()
        handler = runtime.make_handler(self.admin, get, post, self.svc.ctx.operations, fresh,
                                       research_token=token, research_routes=services.RESEARCH_ROUTES)
        server, _ = runtime.serve(0, handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.args = SimpleNamespace(port=server.server_address[1], profile='Claude',
                                    saved=base/'saved/saved.json', token_file=base/'research.txt',
                                    paths=None, pins=None)
        write(self.args.token_file, token)
        self.inputs = base/'paths.json'

    def test_lookup_and_pinned_batches(self):
        self.args.paths = self.inputs
        write(self.inputs, json.dumps(['meshes/shared.nif', 'MESHES\\shared.nif', 'missing']))
        result = observe.observe(self.args)
        self.assertTrue(result['complete'])
        self.assertEqual([r['status'] for r in result['files']], ['loose-file', 'not-found'])
        self.assertEqual(result['files'][0]['winner'], 'Beta Mod')
        self.args.paths, self.args.pins = None, self.inputs
        real = self.fx.organizer.resolvePath('meshes/shared.nif')
        pins = [dict(path='meshes/shared.nif', sha256=hashlib.sha256(Path(real).read_bytes()).hexdigest(),
                     real=real), dict(path='missing', absent=True)]
        write(self.inputs, json.dumps(pins))
        self.assertEqual(len(observe.observe(self.args)['verification']), 2)
        pins[0]['sha256'] = '0' * 64
        write(self.inputs, json.dumps(pins))
        with self.assertRaises(ValueError):
            observe.observe(self.args)
        self.assertFalse(self.svc.ctx.operations.records)

    def test_drift_and_full_token_are_rejected(self):
        self.args.paths = self.inputs
        write(self.inputs, '["abc"]')
        def drift(path):
            self.svc.event_log.add('plugins.moved')
            return []
        with patch.object(self.fx.organizer, 'getFileOrigins', side_effect=drift):
            with self.assertRaisesRegex(ValueError, 'Discard'):
                observe.observe(self.args)
        self.fx.organizer._profile = 'Second'
        with self.assertRaisesRegex(ValueError, 'idle instance'):
            observe.observe(self.args)
        write(self.args.token_file, self.admin)
        with patch.object(observe, '_request', side_effect=AssertionError('sent full token')):
            with self.assertRaisesRegex(ValueError, 'Research access'):
                observe.observe(self.args)

    def test_unknown_mapping_and_unsaved_change_are_visible(self):
        self.args.paths = self.inputs
        write(self.inputs, '["mesh.nif"]')
        self.fx.organizer.modList().setActive('Alpha Mod', False)
        with patch.object(self.fx.organizer, 'getFileOrigins', side_effect=RuntimeError('busy')):
            result = observe.observe(self.args)
        self.assertFalse(result['complete'])
        self.assertEqual(result['files'][0]['status'], 'native-unavailable')
        self.assertIn(dict(mod='Alpha Mod', saved=True, observed=False),
                      result['activationDifferences']['mods'])


if __name__ == '__main__':
    unittest.main()
