"""Offline profile export, change detection and read-only HTTP against fake_mo2."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from check_research_bundle import BridgeHost, redirect, use_research_sources, write

use_research_sources()
from mo2aibridge_research import generator_inputs, saved_profiles, observe, profile_layers, worker
import compare_project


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
            result = saved_profiles.export(self.instance)
        self.assertTrue(result['complete'])
        self.assertFalse({'mobase', 'PyQt6', 'PySide6'}.intersection(sys.modules))
        self.assertEqual(result['selectedProfile'], 'Beta')
        self.assertEqual(result['paths']['downloads'], str(self.home/'archives'))
        self.assertEqual(result['paths']['mods'], str(self.home/'installed'))
        self.assertEqual(result['paths']['overwrite'], str(self.home/'changes'))
        self.assertEqual(result['paths']['game'], str(self.game))
        self.assertEqual(len(result['profiles']), 2)
        self.assertNotIn('must-never-appear', json.dumps(result))
        self.assertFalse(result['atomic'])
        a = next(p for p in result['profiles'] if p['profile'] == self.a.name)
        self.assertEqual(a['pluginCounts'], {'implicit': 2, 'starred': 1, 'unknown': 1, 'unstarred': 1})
        self.assertEqual(a['documents']['modlist.txt']['rows'][2], dict(marker='+', name='Upper'))
        for name, doc in a['documents'].items():
            self.assertEqual(doc['sha256'], hashlib.sha256((self.a / name).read_bytes()).hexdigest())
            self.assertEqual(doc['path'], str(self.a / name))
            self.assertEqual([r.get('text') if 'text' in r else r['marker'] + r['name'] for r in doc['rows']],
                             (self.a / name).read_text('utf-8-sig').splitlines())

    def analyze(self, mode, **options):
        roots = saved_profiles.layout(self.instance)['paths']
        return worker.analyze(instance=self.instance, roots=roots, request=dict(mode=mode, **options))

    def test_download_state_and_incomplete_id_evidence(self):
        downloads = self.home / 'archives'
        name = 'Особый вариант.zip'
        write(downloads / name, 'content')
        sidecar = downloads / (name + '.meta')
        general = '[General]\nmodID=12\nfileID=11\ninstalled=true\nuninstalled=true\nremoved=true\n'
        write(sidecar, general + 'paused=true\n')
        write(self.b / 'modlist.txt', '-Upper\n+Lower\n')
        destination = self.home / 'installed/Upper/meta.ini'
        meta = f'[General]\ninstallationFile={name}\nmodid=12\n[installedFiles]\n1\\modid=12\n'
        for trailing in ('size=1\n', '1\\fileid=11\n', 'size=999999999\n'):
            write(destination, meta + trailing)
            data = self.analyze('downloads')
            self.assertTrue(data['complete'])
            self.assertEqual(data['incompleteIdentities'], ['Upper'])
            row, = data['archives']
            self.assertEqual(row['downloadState'], 'paused')
            self.assertIsNone(row['statusMismatch'])
            self.assertTrue(row['hidden'])
            match, = row['matches']
            self.assertEqual(match['evidence'], 'nameOnly')
            self.assertEqual(match['enabled'], {self.a.name: True, self.b.name: False})
        write(sidecar, general)
        write(destination, meta + 'size=1\n1\\fileid=25\n')
        row, = self.analyze('downloads')['archives']
        self.assertEqual(row['downloadState'], 'uninstalled')
        self.assertEqual(row['matches'][0]['evidence'], 'conflict')
        self.assertFalse(row['nameLinked'])
        self.assertIsNone(row['statusMismatch'])
        write(sidecar, general + 'paused=invalid\n')
        invalid = self.analyze('downloads')
        self.assertFalse(invalid['complete'])
        self.assertEqual(invalid['archives'][0]['downloadState'], 'unknown')

    def test_local_install_does_not_turn_a_guessed_month_into_a_nexus_identity(self):
        # MO2 2.5.2 can interpret "-11-" in a timestamp as a mod ID when the
        # original download lacks a sidecar. Installing only adds accounting flags.
        name = 'Local 12345 0.8.3 2026-11-22T23-04Z example.zip'
        archive = self.home / 'archives' / name
        write(archive, 'payload')
        (self.home / 'installed').mkdir()
        before, = self.analyze('downloads', archives=[name])['archives']
        self.assertEqual(before['downloadState'], 'downloaded')
        self.assertIsNone(before['sidecarSha256'])
        write(archive.with_name(name + '.meta'), '[General]\ninstalled=true\nuninstalled=false\n')
        write(self.home / 'installed/Upper/meta.ini',
              f'[General]\ninstallationFile={name}\nmodid=11\nversion=d2026.12.26.0\n'
              '[installedFiles]\nsize=1\n1\\modid=0\n1\\fileid=0\n')
        report = self.analyze('downloads', archives=[name])
        self.assertTrue(report['complete'])
        self.assertEqual(report['incompleteIdentities'], ['Upper'])
        after, = report['archives']
        self.assertEqual(after['sha256'], before['sha256'])
        self.assertEqual(after['downloadState'], 'installed')
        self.assertEqual((after['modId'], after['fileId']), (None, None))
        local, = after['matches']
        self.assertEqual(local['modId'], 11)
        self.assertEqual(local['evidence'], 'nameOnly')
        self.assertEqual(local['installedFiles'], [])

    def test_download_rechecks_selected_bytes_and_missing_sidecars(self):
        archive = self.home / 'archives/local.zip'
        sidecar = self.home / 'archives/local.zip.meta'
        (self.home / 'installed').mkdir()
        check = profile_layers.PinnedInputs.recheck
        for path in (archive, sidecar):
            write(archive, 'old')
            def changed(inputs):
                write(path, 'new')
                check(inputs)
            with patch.object(profile_layers.PinnedInputs, 'recheck', changed):
                with self.assertRaisesRegex(ValueError, 'Evidence changed'):
                    self.analyze('downloads', archives=[archive.name])

    def test_download_redirect_is_never_followed(self):
        (self.home / 'installed').mkdir()
        archives = self.home / 'archives'
        archives.mkdir()
        write(self.output / 'secret.zip', 'unrelated')
        redirect(self, archives / 'link.zip', self.output)
        result = self.analyze('downloads')
        self.assertFalse(result['complete'])
        self.assertEqual(result['archives'], [])
        self.assertEqual(result['issues'], [dict(archive='link.zip', reason='unsafe-archive')])

    def test_worker_saved_preserves_unicode_and_reads_only(self):
        original = {p: p.read_bytes() for p in self.instance.parent.rglob('*') if p.is_file()}
        a, b = self.analyze('saved'), self.analyze('saved')
        self.assertEqual(a, b)
        self.assertEqual(a['schema'], 'mo2-bridge/saved/1')
        self.assertIn(self.a.name, [row['profile'] for row in a['profiles']])
        self.assertNotIn('must-never-appear', json.dumps(a))
        self.assertEqual(original, {p: p.read_bytes() for p in self.instance.parent.rglob('*') if p.is_file()})
        for name in ('absent', '../reader'):
            with self.assertRaises(ValueError):
                self.analyze('saved', profile=name)
        (self.a / 'modlist.txt').unlink()
        report = self.analyze('saved', profile=self.a.name)
        self.assertFalse(report['complete'])
        docs = report['profiles'][0]['documents']
        self.assertEqual(docs['modlist.txt']['status'], 'missing')
        self.assertEqual(docs['loadorder.txt']['status'], 'present')

    def test_missing_modlist_cannot_appear_during_read(self):
        (self.a / 'modlist.txt').unlink()
        original = saved_profiles._profile
        def change(path, game):
            record = original(path, game)
            write(path / 'modlist.txt', '+New')
            return record
        with patch.object(saved_profiles, '_profile', change), self.assertRaises(ValueError):
            saved_profiles.export(self.instance, profiles=[self.a.name])
        self.assertFalse(self.output.exists())

    def test_missing_and_malformed_do_not_invent_disabled_plugins(self):
        (self.a / 'plugins.txt').unlink()
        write(self.a / 'modlist.txt', '+../escape\n?new\n+Upper\n+upper\n')
        result = saved_profiles.export(self.instance, profiles=[self.a.name])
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
                original = saved_profiles.mo2_profile.pinned_order_documents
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
                with patch.object(saved_profiles.mo2_profile, 'pinned_order_documents', change), self.assertRaises(ValueError):
                    saved_profiles.export(self.instance)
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

    def test_vfs_preserves_native_aliases_order_and_literal_hidden_paths(self):
        saved = self.make_layers()
        for root in [self.mods / 'Upper', self.home / 'changes', self.game / 'Data']:
            write(root/'Readme.TXT', 'reserved')
            write(root/'FoMod/info.xml', 'reserved')
        write(self.mods/'Lower/textures/Fomod/info.xml', 'kept')
        write(self.mods/'Lower/textures/meta.ini', 'kept')
        write(self.game/'Data/Dawnguard.esm', 'base')
        write(self.game/'Data/CC1.bsa', 'creation')
        write(self.game/'Data/other/CC1.bsa', 'unregistered')
        write(self.home/'changes/meta.ini', 'reserved')
        write(self.game/'Data/Root/probe.dll', 'base')
        index = profile_layers.build(saved, view='vfs')
        rows = {r['path'].casefold(): r for r in index.project(self.a.name)}
        self.assertTrue(index.complete)
        self.assertEqual({r['namespace'] for r in rows.values()}, {'Data'})
        self.assertTrue({'y.mohidden', 'hide.mohidden/x', 'textures/fomod/info.xml', 'textures/meta.ini'} <= rows.keys())
        self.assertFalse({'meta.ini', 'readme.txt', 'fomod/info.xml'} & rows.keys())
        self.assertEqual([s['name'] for s in rows['mesh.nif']['providers']], ['Overwrite', 'Upper', 'Lower', 'Data'])
        self.assertEqual(rows['mesh.nif']['expectedOrigins'], ['Overwrite', 'data', 'Lower', 'Upper'])
        self.assertEqual(rows['root/probe.dll']['expectedOrigins'], ['Overwrite', 'data', 'Upper'])
        self.assertEqual(rows['dawnguard.esm']['expectedOrigins'], ['DLC: Dawnguard'])
        self.assertEqual(rows['cc1.bsa']['expectedOrigins'], ['Creation Club: CC1'])
        self.assertEqual(rows['other/cc1.bsa']['expectedOrigins'], ['data'])
        self.assertEqual(rows['cc1.bsa']['providers'][0]['name'], 'Data')
        other = {r['path'].casefold(): r for r in index.project(self.b.name)}
        self.assertEqual(other['cc1.bsa']['expectedOrigins'], ['data'])
        index.recheck()
        report = profile_layers.summary(saved, ['Data/Root/probe.dll'], view='vfs')
        self.assertEqual(report['view'], 'vfs')
        self.assertTrue(all(r['data'] == r['paths'] and 'modRoot' not in r for r in report['profiles']))
        with self.assertRaisesRegex(ValueError, 'Data/Root'):
            profile_layers.summary(saved, ['Root/probe.dll'], view='vfs')
        physical = {r['path'].casefold(): r for r in profile_layers.build(saved).project(self.a.name)}
        self.assertIn('readme.txt', physical)
        self.assertNotIn('hide.mohidden/x', physical)
        self.assertNotIn('expectedOrigins', physical['mesh.nif'])

    def test_inventory_checks_reverse_coverage_and_origin_order(self):
        expected = {'a/b': {'expectedOrigins': ['High', 'Low', 'Mid']},
                    'b': {'expectedOrigins': ['data']}}
        head = 'rel;winner;archive;providers\n'
        row = 'A\\b;High;;High|Low|Mid\n'
        def inspect(rows):
            write(self.output, head + rows)
            return compare_project.inventory(self.output, expected)
        self.assertEqual(inspect(row + 'B;data;;data\n'), dict(extra=0, missing=0, changed=0))
        self.assertEqual(inspect(row.replace('Low|Mid', 'Mid|Low') + 'C;data;;data\n'),
                         dict(extra=1, missing=1, changed=1))
        self.assertEqual(inspect(row + 'B;data;Example.bsa;data\n')['changed'], 1)
        for invalid in [row + 'a/b;High;;High|Low|Mid\n', 'path;winner\n']:
            with self.assertRaises(ValueError):
                inspect(invalid)

    def test_pin_batches_read_winners_only_and_skip_oversized_files(self):
        raw = b'test'
        self.output.write_bytes(raw)
        winner = dict(path=str(self.output), size=len(raw))
        missing = dict(path=str(self.home / 'missing'), size=9)
        rows = [dict(path='one', providers=[winner, missing]), dict(path='two', providers=[missing])]
        self.assertEqual(list(compare_project.pin_batches(rows, 4)),
                         [[dict(path='one', real=str(self.output), sha256=hashlib.sha256(raw).hexdigest())]])
        self.assertFalse(list(compare_project.pin_batches(rows, 3)))

    def test_summary_only_formats_selected_chains(self):
        saved = self.make_layers()
        for view in ('physical', 'vfs'):
            index = profile_layers.build(saved, view=view)
            names = ['Data/mesh.nif', 'Data\\MESH.NIF', 'Data/absent']
            with patch.object(profile_layers, '_provider', wraps=profile_layers._provider) as detail:
                counts = profile_layers.summary(saved, [], view=view)
                detail.assert_not_called()
                report = profile_layers.summary(saved, names, view=view)
                self.assertEqual(detail.call_count, 4 + 3)  # One chain per profile, despite aliases.
            for count, profile in zip(counts['profiles'], report['profiles'], strict=True):
                selected = profile['selected']
                self.assertEqual(count, dict(profile, selected={}))
                rows = list(index.project(profile['profile']))
                self.assertEqual(profile['paths'], len(rows))
                self.assertEqual(profile['contested'], sum(len(row['providers']) > 1 for row in rows))
                expected = next(row for row in rows if row['path'].casefold() == 'mesh.nif')
                self.assertEqual(selected, {names[0]: expected, names[1]: expected, names[2]: None})

    def test_filtered_inventory_and_sparse_lookups_match_stream(self):
        saved = self.make_layers()
        for i in range(80):
            write(self.mods / 'Upper' / f'Sparse/{i:02}.NIF', 'nif')
        index = profile_layers.build(saved)
        for profile in (self.a.name, self.b.name):
            rows = list(index.project(profile))
            files, roots = index.data_files(profile, ('.nif',))
            expected = {r['path'].casefold(): r['providers'] for r in rows
                        if r['namespace'] == 'Data' and r['path'].casefold().endswith('.nif')}
            self.assertEqual(list(files.items()), list(expected.items()))
            self.assertEqual(roots, sum(r['namespace'] == 'Root' for r in rows))
            keys = ['sparse/00.nif', 'sparse/35.nif', 'sparse/79.nif', 'absent', 'zzz']
            subset = index.file_sources(profile, keys)
            dense = index.file_sources(profile, keys + [f'sparse/{i:02}.nif' for i in range(80)])
            self.assertEqual(subset, {k: dense[k] for k in keys})
            self.assertEqual([row['name'] for row in subset['sparse/35.nif']], ['Upper'])
        index.recheck()

    def test_project_paths_and_missing_mod(self):
        self.make_layers()
        write(self.b / 'modlist.txt', '+Missing\n')
        saved = saved_profiles.export(self.instance)
        report = profile_layers.summary(saved, ['Data/MESH.NIF', 'Data\\mesh.nif', 'Root/probe.dll', 'Data/absent'])
        self.assertFalse(report['complete'])
        self.assertEqual(report['issues'], [dict(profile=self.b.name, mod='Missing', reason='missing-mod')])
        first = next(r for r in report['profiles'] if r['profile'] == self.a.name)
        self.assertTrue(first['complete'])
        self.assertEqual(first['issues'], [])
        self.assertTrue(generator_inputs.inspect(profile_layers.build(saved), self.a.name)['readComplete'])
        self.assertEqual((first['data'], first['overwriteRoot'], first['contested']), (3, 1, 3))
        self.assertIsNone(first['selected']['Data/absent'])
        self.assertEqual(first['selected']['Data/MESH.NIF'], first['selected']['Data\\mesh.nif'])
        self.assertEqual(len(first['selected']['Root/probe.dll']['providers']), 2)
        for path in ('Root/../probe.dll', 'C:/data/x', 'Data//x', 'game.ini', 'Data/NUL', 'Root/x.', 'Data/*.dds'):
            with self.assertRaises(ValueError):
                profile_layers.summary(saved, [path])

    def test_project_worker_subset_and_missing_document(self):
        self.make_layers()
        (self.b / 'loadorder.txt').unlink()
        report = self.analyze('project', profile=self.b.name, paths=['Data/Alpha.esp'])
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

    def test_disabled_links_are_scoped_to_each_profile(self):
        saved = self.make_layers()
        links = [self.mods / 'Upper' / name for name in ('first', 'second')]
        for link in links:
            redirect(self, link, self.game)
        expected = {str(path) for path in links}
        for view in ('physical', 'vfs'):
            report = profile_layers.summary(saved, [], view=view)
            self.assertFalse(report['complete'])
            self.assertEqual(len(report['issues']), 2)
            rows = {r['profile']: r for r in report['profiles']}
            for name, enabled in [(self.a.name, True), (self.b.name, False)]:
                row = rows[name]
                self.assertEqual(row['complete'], not enabled)
                self.assertEqual(row['alternativesComplete'], enabled)
                self.assertEqual(row['alternativeIssues' if enabled else 'issues'], [])
                issues = row['issues' if enabled else 'alternativeIssues']
                self.assertEqual({i['path'] for i in issues}, expected)
                self.assertTrue(all(i['reason'] == 'redirected' and i['mod'] == 'Upper' for i in issues))
                subset = saved_profiles.export(self.instance, profiles=[name])
                single = profile_layers.summary(subset, [], view=view)
                self.assertEqual(single['profiles'], [row])
                for key in ('complete', 'issues', 'alternativesComplete', 'alternativeIssues'):
                    self.assertEqual(single[key], row[key])

        index = profile_layers.build(saved)
        for name, enabled in [(self.b.name, False), (self.a.name, True)]:
            info = generator_inputs.inspect(index, name)
            self.assertEqual((info['complete'], info['readComplete']), (not enabled, not enabled))
            self.assertEqual(info['alternativesComplete'], enabled)
            issues = info['issues' if enabled else 'alternativeIssues']
            self.assertEqual({i['path'] for i in issues if i['kind'] == 'read'}, expected)
        self.assertEqual(index.physical_files, 11)
        index.recheck()

    def test_disabled_mod_root_is_redirected_not_missing_and_changes_are_rechecked(self):
        self.make_layers()
        link = self.mods / 'Models'
        remove = redirect(self, link, self.game)
        write(self.b / 'modlist.txt', '-models\n+Lower\n')
        write(self.b / 'settings.ini', '[custom_overwrites]\nTool=Models\n')
        saved = saved_profiles.export(self.instance, profiles=[self.b.name])
        index = profile_layers.build(saved)
        self.assertTrue(index.complete)
        self.assertEqual(index.issues, [])
        report = generator_inputs.inspect(index, self.b.name)
        self.assertTrue(report['readComplete'])
        self.assertEqual(report['settings']['targets'][0]['status'], 'disabled')
        self.assertEqual(report['alternativeIssues'], [
            dict(path=str(link), reason='redirected', mod='Models', kind='read')])
        index.recheck()
        write(self.a / 'modlist.txt', '+Models\n')
        active = profile_layers.build(saved_profiles.export(self.instance, profiles=[self.a.name]))
        self.assertFalse(active.complete)
        self.assertEqual(active.issues, [dict(path=str(link), reason='redirected', mod='Models')])
        active.recheck()
        remove()
        with self.assertRaisesRegex(ValueError, 'scan errors changed'):
            index.recheck()
        missing = profile_layers.build(saved)
        self.assertTrue(missing.complete)
        self.assertFalse(missing.coverage()['alternativesComplete'])
        self.assertEqual(missing.coverage()['alternativeIssues'],
                         [dict(profile=self.b.name, mod='models', reason='missing-mod')])
        self.assertEqual(generator_inputs.inspect(missing, self.b.name)['settings']['targets'][0]['status'],
                         'missing')

    def test_same_missing_mod_is_scoped_by_saved_activation_and_rechecked(self):
        self.make_layers()
        write(self.a / 'modlist.txt', '+Absent\n')
        write(self.b / 'modlist.txt', '-Absent\n')
        saved = saved_profiles.export(self.instance)
        index = profile_layers.build(saved)
        both = index.coverage()
        self.assertFalse(both['complete'])
        self.assertFalse(both['alternativesComplete'])
        self.assertEqual(both['issues'], [dict(profile=self.a.name, mod='Absent', reason='missing-mod')])
        self.assertEqual(both['alternativeIssues'], [dict(profile=self.b.name, mod='Absent', reason='missing-mod')])
        for name, active in ((self.a.name, True), (self.b.name, False)):
            info = generator_inputs.inspect(index, name)
            self.assertEqual(info['readComplete'], not active)
            self.assertEqual(info['alternativesComplete'], active)
        index.recheck()
        (self.mods / 'Absent').mkdir()
        with self.assertRaisesRegex(ValueError, 'Installed directories changed'):
            index.recheck()

    def test_unlisted_mod_data_and_overwrite_links_cannot_be_downgraded(self):
        self.make_layers()
        for parent in [self.mods / 'Skip', self.home / 'changes', self.game / 'Data', self.mods / 'Unlisted']:
            redirect(self, parent / 'redirect', self.game)
        saved = saved_profiles.export(self.instance, profiles=[self.a.name])
        index = profile_layers.build(saved)
        self.assertFalse(index.complete)
        self.assertEqual(len(index.issues), 3)
        self.assertEqual([i['mod'] for i in index.coverage()['alternativeIssues']], ['Skip'])
        index.recheck()

    def test_redirects_reported_even_for_unlisted_mods_and_never_followed(self):
        saved = self.make_layers()
        for link in (self.mods / 'Upper/redirect', self.mods / 'redirect'):
            redirect(self, link, self.game)
        index = profile_layers.build(saved)
        self.assertFalse(index.complete)
        self.assertEqual([i['reason'] for i in index.issues], ['redirected', 'redirected'])
        self.assertEqual(index.physical_files, 11)
        self.assertFalse(any('redirect' in row['path'] for row in index.project(self.a.name)))
        index.recheck()


@unittest.skipUnless(importlib.util.find_spec('PyQt6') and os.name == 'nt', 'Standalone Windows PyQt6')
class Web(BridgeHost):
    def setUp(self):
        super().setUp()
        self.saved = saved_profiles.export(self.instance, profiles=[self.args.profile])

    def sample(self, **selection):
        args = self.args
        return compare_project.sample_http(self.saved, args.profile, args.port, args.token_file, **selection)

    def test_snapshot_does_not_require_batch_support(self):
        self.svc.cfg.values['vfsVerifyPathLimit'] = 0
        self.assertTrue(self.sample()['complete'])
        with self.assertRaises(ValueError):
            self.sample(paths=['example.nif'])

    def test_shared_verifier_accepts_the_maximum_batch_over_http(self):
        self.svc.cfg.values['vfsVerifyPathLimit'] = 256
        args = self.args
        token = args.token_file.read_text('ascii')
        session = compare_project._request(args.port, 'session', token=token, timeout=5)
        paths = ['missing/item-%d.nif' % i for i in range(256)]
        proof = observe.bridge_vfs.verify(
            context=dict(session, profile=args.profile),
            profile_dir=str(self.instance / 'profiles' / args.profile),
            entries=[dict(path=p, absent=True) for p in paths],
            capabilities=session['capabilities'], request=compare_project._request,
            port=args.port, token=token, deadline=monotonic() + 10)
        self.assertTrue(proof['observation']['snapshot']['mappingRechecked'])
        self.assertEqual([f['path'] for f in proof['observation']['files']], paths)

    def test_lookup_and_pinned_batches(self):
        result = self.sample(paths=['meshes/shared.nif', 'MESHES\\shared.nif', 'missing'])
        self.assertTrue(result['complete'])
        self.assertEqual([r['status'] for r in result['files']], ['loose-file', 'not-found'])
        self.assertEqual(result['files'][0]['winner'], 'Beta Mod')
        real = self.fx.organizer.resolvePath('meshes/shared.nif')
        pins = [dict(path='meshes/shared.nif', sha256=hashlib.sha256(Path(real).read_bytes()).hexdigest(),
                     real=real), dict(path='missing', absent=True)]
        self.assertEqual(len(self.sample(pins=pins)['verification']), 2)
        pins[0]['sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            self.sample(pins=pins)
        self.assertFalse(self.svc.ctx.operations.records)

    def test_sample_rejects_ambiguous_input(self):
        with patch.object(compare_project, '_request', side_effect=AssertionError('invalid selection sent')):
            for kwargs in (dict(paths=['x'], pins=[]), dict(paths=[]), dict(pins={}), dict(paths='x')):
                with self.assertRaises(ValueError):
                    self.sample(**kwargs)

    def test_verified_pins_are_split_and_rechecked(self):
        self.svc.cfg.values.update(vfsVerifyPathLimit=8, vfsVerifyByteLimit=4)
        args = self.args
        params = self.saved, args.profile, args.port, args.token_file
        pins = []
        for path in ('textures/alpha.dds', 'textures/gamma.dds'):
            real = self.fx.organizer.resolvePath(path)
            Path(real).write_bytes(b'data')
            pins.append(dict(path=path, real=real, sha256=hashlib.sha256(b'data').hexdigest()))
        proof, = compare_project.sample_http(*params, pins=pins)['verification']
        self.assertFalse(proof['byteLimitedObservation']['complete'])
        self.assertEqual(len(proof['batches']), 2)
        for batch in proof['batches']:
            self.assertTrue(batch['observation']['complete'])
            self.assertEqual(batch['observation'], batch['recheck'])
        self.svc.cfg.values['vfsVerifyByteLimit'] = 3
        with self.assertRaises(observe.bridge_vfs.ByteLimit):
            compare_project.sample_http(*params, pins=pins[:1])

    def test_full_projection_comparison_detects_a_missing_winner_and_an_unknown(self):
        root = self.instance
        args = SimpleNamespace(instance=root, profile=self.args.profile, port=self.args.port,
                               token_file=self.args.token_file, inventory=[], absent=['absent'], hash_up_to_mib=1)
        self.svc.cfg.values['vfsVerifyPathLimit'] = 128
        before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
        report = compare_project.compare(args)
        self.assertTrue(report['matched'], report)
        self.assertEqual((report['paths'], report['contested'], report['hashes']['verified']), (7, 1, 7))
        mo = self.fx.organizer
        mo._vfs.pop(mo._norm('meshes/shared.nif'))
        self.assertEqual(compare_project.compare(args)['mismatches'], {'not-found': 1})
        with patch.object(mo, 'getFileOrigins', side_effect=RuntimeError('not available')):
            report = compare_project.compare(args)
        self.assertFalse(report['matched'])
        self.assertEqual(report['mismatches'], {'native-unavailable': 8, 'incomplete-batch': 1})
        self.assertIsNone(report['hashes'])
        self.assertEqual(before, {p: p.read_bytes() for p in root.rglob('*') if p.is_file()})

    def test_three_active_origins_keep_mo2_order_across_mod_changes(self):
        root = self.instance
        for rel in ('readme.txt', 'FOMOD/ModuleConfig.xml', 'textures/readme.txt'):
            write(root/'mods/Delta Mod'/rel, rel)
        args = self.args
        paths = ['meshes/shared.nif', 'readme.txt', 'fomod/ModuleConfig.xml', 'textures/readme.txt']
        for enable, origins in [(True, ['Delta Mod', 'Alpha Mod', 'Beta Mod']), (False, ['Beta Mod', 'Alpha Mod'])]:
            self.fx.organizer.modList().setActive('Delta Mod', enable)
            saved = saved_profiles.export(root, profiles=[args.profile])
            view = profile_layers.build(saved, view='vfs')
            expected = {r['path']: r['expectedOrigins'] for r in view.project(args.profile)}
            files = compare_project.sample_http(saved, args.profile, args.port, args.token_file, paths=paths)['files']
            self.assertEqual(files[0]['origins'], origins)
            self.assertEqual([r['origins'] for r in files], [expected.get(p, []) for p in paths])
            self.assertEqual(files[-1]['winner'], 'Delta Mod' if enable else None)
            view.recheck()

    def test_archive_member_is_neither_absent_nor_verified_loose_data(self):
        args = self.args
        params = self.saved, args.profile, args.port, args.token_file
        path = 'meshes/shared.nif'
        mo = self.fx.organizer
        real = mo.resolvePath(path)
        info = SimpleNamespace(filePath=real, origins=mo.getFileOrigins(path), archive='Example.bsa')
        with patch.object(mo, 'findFileInfos', return_value=[info]):
            row, = compare_project.sample_http(*params, paths=[path])['files']
            self.assertEqual((row['status'], row['archive'], row['real']), ('archive-member', 'Example.bsa', None))
            with self.assertRaises(observe.bridge_vfs.UnexpectedFiles):
                compare_project.sample_http(*params, pins=[dict(path=path, absent=True)])
            with self.assertRaises(ValueError):
                compare_project.sample_http(*params, pins=[dict(path=path, real=real,
                                                  sha256=hashlib.sha256(Path(real).read_bytes()).hexdigest())])

    def test_unrelated_transfers_do_not_invalidate_vfs(self):
        def progress(path):
            self.svc.event_log.add('downloads.busy', download={'active': 1})
            return []
        with patch.object(self.fx.organizer, 'getFileOrigins', side_effect=progress):
            result = self.sample(paths=['mesh.nif'])
        self.assertEqual(len(result['files']), 1)

    def test_drift_and_full_token_are_rejected(self):
        def drift(path):
            self.svc.event_log.add('plugins.moved')
            return []
        with patch.object(self.fx.organizer, 'getFileOrigins', side_effect=drift):
            with self.assertRaisesRegex(ValueError, 'Discard'):
                self.sample(paths=['mesh.nif'])
        self.fx.organizer._profile = 'Second'
        with self.assertRaisesRegex(ValueError, 'idle instance'):
            self.sample(paths=['mesh.nif'])
        write(self.args.token_file, self.admin)
        with patch.object(compare_project, '_request', side_effect=AssertionError('sent full token')):
            with self.assertRaisesRegex(ValueError, 'Research access'):
                self.sample(paths=['mesh.nif'])

    def test_unknown_mapping_and_unsaved_change_are_visible(self):
        self.fx.organizer.modList().setActive('Alpha Mod', False)
        with patch.object(self.fx.organizer, 'getFileOrigins', side_effect=RuntimeError('busy')):
            result = self.sample(paths=['mesh.nif'])
        self.assertFalse(result['complete'])
        self.assertEqual(result['files'][0]['status'], 'native-unavailable')
        self.assertIn(dict(mod='Alpha Mod', saved=True, observed=False),
                      result['activationDifferences']['mods'])


if __name__ == '__main__':
    unittest.main()
