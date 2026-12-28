"""Offline contract between the physical inventory and the compatibility reader."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from zlib import crc32

from test_research import write

from mo2aibridge_research import generator_inputs, profile_layers, saved_profiles


class GeneratorInputs(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).absolute()
        self.mods, self.data = self.root / 'mods', self.root / 'game/Data'
        self.profile = self.root / 'profiles/Case'
        self.settings = self.profile / 'settings.ini'
        self.ini = self.root / 'ModOrganizer.ini'
        self.ini_text = ('[General]\ngameName=Skyrim VR\n'
                         f'gamePath={self.data.parent.as_posix()}\n'
                         '[customExecutables]\n1\\title=Build\n1\\binary=/info/BodySlide.exe\n')
        write(self.ini, self.ini_text)
        for name in ('Top', 'PG', 'Base', 'Empty-output', 'Off', 'Other'):
            (self.mods / name).mkdir(parents=True)
        (self.root / 'overwrite').mkdir()
        self.data.mkdir(parents=True)
        write(self.profile / 'modlist.txt', '+Top\n+PG\n+Base\n+Empty-output\n-Off\n')
        write(self.profile / 'plugins.txt', '*Active.esp\nUnstarred.esp\n*Off.esp\n')
        write(self.profile / 'loadorder.txt', 'SkyrimVR.esm\nActive.esp\nUnstarred.esp\nOff.esp\n')
        write(self.settings, '[custom_overwrites]\nBodySlide=PG\n')
        write(self.mods / 'Top/Active.esp', 'main')
        write(self.mods / 'Base/Unstarred.esp', 'plugin')
        write(self.mods / 'Base/resource.dds', 'image')
        write(self.mods / 'Off/Off.esp', 'plugin')
        write(self.mods / 'Empty-output/meta.ini', 'meta')
        write(self.data / 'SkyrimVR.esm', 'main')

    def build(self, **kwargs):
        self.index = profile_layers.build(saved_profiles.export(self.root), **kwargs)
        return self.index

    def inspect(self, **kwargs):
        self.build()
        evidence = generator_inputs.inspect(self.index, self.index.saved['profiles'][0], **kwargs)
        self.assertEqual('mo2-bridge/generators/1', evidence['schema'])
        self.assertEqual(evidence, json.loads(json.dumps(evidence)))
        self.index.recheck()
        return evidence

    @staticmethod
    def rules(evidence):
        return {f['rule'] for f in evidence['findings']}

    def test_all_sources_priority_roots_hidden_and_unknown(self):
        for name in ('Base', 'Top', 'Off', 'Other'):
            write(self.mods / name / 'Meshes/F.nif', name)
        write(self.mods / 'Base/Root/F.nif', 'root')
        write(self.mods / 'Base/X.mohidden/G.nif', 'hidden')
        write(self.data / 'meshes/f.nif', 'low')
        result = self.build().file_sources('Case', ['Meshes\\F.NiF', 'meshes/f.nif', 'F.nif', 'X.mohidden/G.nif'])
        self.assertEqual(list(result), ['meshes/f.nif', 'f.nif', 'x.mohidden/g.nif'])
        self.assertEqual(result['f.nif'] + result['x.mohidden/g.nif'], [])
        self.assertEqual([(s['name'], s['enabled']) for s in result['meshes/f.nif']],
                         [('Top', True), ('Base', True), ('Data', True), ('Off', False), ('Other', None)])
        for invalid in ('../F.nif', '/abs', 'a:b', 'F.nif/../data', '\\\\server\\net', 'PRN', 'x\0x'):
            with self.assertRaises(ValueError):
                self.index.file_sources('Case', [invalid])
        with self.assertRaises(ValueError):
            self.index.file_sources('Case', 'F.nif')

    def test_settings_targets_are_names_and_not_paths(self):
        write(self.settings, '[custom_overwrites]\nBodySlide=pg\nOff=Off\nOther=Other\nMissing=Absent\n'
              'Tool%20One=@ByteArray(Top)\n')
        result = self.inspect()
        self.assertTrue(result['complete'], result['issues'])
        self.assertEqual(result['settings']['bodySlidePrograms'], ['Build'])
        self.assertEqual({r['tool']: r['status'] for r in result['settings']['targets']},
                         {'BodySlide': 'active', 'Off': 'disabled', 'Other': 'unlisted',
                          'Missing': 'missing', 'Tool One': 'active'})
        self.assertIn('generator_target_missing', self.rules(result))
        self.assertIn('generator_target_inactive', self.rules(result))
        self.assertTrue(any(d['path'] == str(self.settings) and len(d['sha256']) == 64 for d in result['documents']))
        write(self.settings, '[custom_overwrites]\nBodySlide=Other\n')
        with self.assertRaisesRegex(ValueError, 'Evidence changed'):
            self.index.recheck()

    def test_settings_cannot_redirect_to_an_external_profile(self):
        write(self.settings, '[custom_overwrites]\nBodySlide=../extra\n')
        info = self.inspect()
        self.assertEqual(info['settings']['targets'][0]['status'], 'unknown')
        self.assertFalse(info['complete'])
        self.index.saved['profiles'][0]['documents']['modlist.txt']['path'] = str(self.root / 'modlist.txt')
        with self.assertRaisesRegex(ValueError, 'outside'):
            generator_inputs.inspect(self.index, 'Case')

    def test_oversized_settings_input_and_missing_source_are_read_problems(self):
        with self.settings.open('wb') as stream:
            stream.truncate(16 * 1024**2 + 1)
        report = self.inspect()
        self.assertFalse(report['readComplete'])
        self.assertEqual(report['settings']['status'], 'unreadable')
        self.assertEqual(report['issues'][0]['kind'], 'read')

    def test_reparse_parent_cannot_supply_a_document(self):
        link = self.root / 'linked'
        if os.name == 'nt':
            from _winapi import CreateJunction
            CreateJunction(str(self.profile), str(link))
            self.addCleanup(link.rmdir)
        else:
            link.symlink_to(self.profile, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'Redirected'):
            self.build().read_input(link / 'settings.ini')

    def test_no_override_and_malformed_are_different(self):
        write(self.settings, '[General]\nprofile=1\n')
        self.assertEqual(self.inspect()['settings']['targets'], [])
        write(self.settings, '[custom_overwrites]\nTool=PG\nTool=Off\n')
        result = self.inspect()
        self.assertFalse(result['complete'])
        self.assertEqual(result['settings']['status'], 'invalid')
        self.settings.unlink()
        self.assertEqual(self.inspect()['settings']['status'], 'missing')
        write(self.settings, '[General]\n')
        with self.assertRaisesRegex(ValueError, 'Evidence changed'):
            self.index.recheck()

    def test_empty_shadowed_and_disabled_are_distinct(self):
        write(self.mods / 'PG/a.dll', 'a')
        write(self.mods / 'Top/a.dll', 'b')
        write(self.mods / 'Off/Active.esp', 'inactive')
        result = self.inspect()
        layers = {r['name']: r for r in result['layers']}
        self.assertEqual((layers['Empty-output']['files'], layers['Empty-output']['metaIni']), (0, True))
        self.assertEqual(layers['PG']['overriddenBy'], {'Top': 1})
        self.assertIn('generator_empty_layer', self.rules(result))
        self.assertIn('layer_fully_overridden', self.rules(result))
        self.assertIn('plugin_unstarred_with_resources', self.rules(result))
        self.assertIn('plugin_missing_active_source', self.rules(result))
        rows = {(r['plugin'], r['source']): r for r in result['pluginBindings']}
        self.assertEqual(rows['Active.esp', 'Off']['winner'], 'Top')
        self.assertFalse(rows['Active.esp', 'Off']['enabled'])
        self.assertIsNone(rows['Off.esp', 'Off']['winner'])
        self.assertEqual(rows['SkyrimVR.esm', 'Data']['state'], 'implicit')

    def test_project_visibility_weights_and_choice(self):
        bs = 'CalienteTools/BodySlide/'
        project = ('<SliderSetInfo><SliderSet><OutputPath>Meshes\\Outfit</OutputPath>'
                   '<OutputFile GenWeights="true">Cap</OutputFile></SliderSet></SliderSetInfo>')
        for name in ('Base', 'Top', 'Off'):
            write(self.mods / name / bs / 'SliderSets/Test.osp', project)
        write(self.mods / 'Top' / bs / 'BuildSelection.xml',
              '<BuildSelection><OutputChoice path="meshes/Outfit/Cap" choice="Blue"/></BuildSelection>')
        write(self.mods / 'Top' / bs / 'BodySlide.exe', 'never run')
        write(self.mods / 'Top' / bs / 'Config.xml',
              '<Config><TargetGame>6</TargetGame><GameDataPath>copied metadata</GameDataPath></Config>')
        result = self.inspect()
        body = result['bodyslide']
        self.assertEqual(body['outputs'], {f'meshes/outfit/cap_{i}.nif': ['Top', 'Base', 'Off'] for i in (0, 1)})
        self.assertEqual([p['source'] for p in body['projects'] if p['selected']], ['Top'])
        self.assertEqual(body['choices'][0]['choice'], 'Blue')
        self.assertNotIn('bodyslide_unconfigured', self.rules(result))

    def test_bad_osp_and_dtd_cannot_supply_models(self):
        bs = self.mods / 'Top/CalienteTools/BodySlide/SliderSets'
        write(bs / 'Bad.osp', '<Root>\n<Attribute missing=">\n</Root>')
        write(bs / 'Unknown.osp', '<!DOCTYPE x SYSTEM "file:///external"><x/>')
        write(bs / 'Escape.osp', '<SliderSet><OutputPath>../outside</OutputPath><OutputFile>A</OutputFile></SliderSet>')
        result = self.inspect()
        self.assertFalse(result['complete'])
        self.assertEqual(result['bodyslide']['outputs'], {})
        self.assertIn('bodyslide_invalid_xml', self.rules(result))
        self.assertEqual(len(result['issues']), 3)
        self.assertTrue(result['readComplete'])
        self.assertEqual({r['kind'] for r in result['issues']}, {'invalid'})

    def test_inactive_invalid_alternative_does_not_taint_active_profile(self):
        bs = 'CalienteTools/BodySlide/SliderSets/Project.osp'
        write(self.mods / 'Off' / bs, 'bad')
        write(self.mods / 'Base' / bs, 'bad as well')
        write(self.mods / 'Top' / bs, '<SliderSetInfo/>')
        report = self.inspect()
        self.assertTrue(report['complete'])
        self.assertFalse(report['alternativesComplete'])
        self.assertEqual(len(report['alternativeIssues']), 2)
        self.assertNotIn('bodyslide_invalid_xml', self.rules(report))

    def test_bodyslide_only_normalizes_internal_separators_and_keeps_choice_conflicts(self):
        path = self.mods / 'Top/CalienteTools/BodySlide/BuildSelection.xml'
        write(path, '<BuildSelection><OutputChoice path="meshes/x" choice="A"/>'
              '<OutputChoice path="MESHES\\\\X" choice="A"/>'
              '<OutputChoice path="Meshes//X" choice="B"/>'
              '<OutputChoice path="meshes/y" choice="A"/>'
              '<OutputChoice path="Meshes/Y" choice="A"/></BuildSelection>')
        report = self.inspect()
        bs = report['bodyslide']
        self.assertTrue(report['complete'])
        self.assertEqual(bs['uniqueChoices'], 2)
        self.assertEqual(len(bs['choiceConflicts']), 1)
        self.assertEqual(bs['choiceConflicts'][0]['options'], {'A': [1, 2], 'B': [3]})
        self.assertEqual(bs['choices'][1]['raw'], 'MESHES\\\\X')
        self.assertIn('bodyslide_choice_conflict', self.rules(report))
        write(path, '<BuildSelection><OutputChoice path="//server/share" choice="C"/>'
              '<OutputChoice path="a/../b" choice="C"/><OutputChoice path="z:/path" choice="C"/></BuildSelection>')
        report = self.inspect()
        self.assertEqual(len(report['issues']), 3)
        self.assertEqual(report['bodyslide']['choices'], [])

    def test_unknown_archive_coverage_keeps_read_status_and_does_not_prove_absence(self):
        write(self.mods / 'Top/ParallaxGen_Diff.json',
              json.dumps({'assets/c.nif': dict(crc32original=10, crc32patched=0)}))
        write(self.mods / 'Top/assets/C.nif', '')
        row = self.inspect()
        self.assertFalse(row['complete'])
        self.assertTrue(row['readComplete'])
        self.assertEqual(row['issues'][0]['kind'], 'coverage')
        self.assertEqual(row['pg']['manifests'][0]['original'], {'unresolved': 1})

    def test_changed_profile_input_must_be_rejected_even_if_the_size_did_not_change(self):
        self.build()
        generator_inputs.inspect(self.index, 'Case')
        write(self.settings, '[custom_overwrites]\nBodySlide=XX\n')
        with self.assertRaisesRegex(ValueError, 'Evidence changed'):
            self.index.recheck()

    def test_templates_shared_data_auxbones_and_history(self):
        write(self.mods / 'Top/Pandora_Engine/Template/actors/a/behaviors/temp.hkx', 'template')
        write(self.mods / 'Top/meshes/auxbones/sub/behaviors/aux.hkx', 'aux')
        write(self.data / 'meshes/actors/character/behaviors/game.hkx', 'hi')
        write(self.data / 'Pandora_Engine/PreviousOutput.txt',
              'old/path/meshes/actors/character/behaviors/game.hkx\n'
              '\\\\unreachable\\old\\meshes\\actors\\character\\behaviors\\missing.hkx\n')
        result = self.inspect()
        self.assertEqual(result['behaviors']['templates'], {'Top': 1})
        self.assertEqual(len(result['behaviors']['game']), 1)
        self.assertEqual(len(result['behaviors']['otherMeshes']), 1)
        self.assertEqual([r['state'] for r in result['pandora']['previous']], ['same-layer', 'missing'])
        self.assertIn('shared_behavior_output', self.rules(result))
        self.assertIn('pandora_output_missing', self.rules(result))

    def test_invalid_active_mods_cannot_imply_none_selected(self):
        write(self.mods / 'Base/Nemesis_Engine/mod/abc/info.ini', 'name=sample')
        write(self.mods / 'Base/Pandora_Engine/ActiveMods.json', '[{"code":"abc","active":"false"}]')
        report = self.inspect()
        self.assertFalse(report['complete'])
        self.assertFalse(report['pandora']['selectionKnown'])
        self.assertIsNone(report['pandora']['unselected'])
        self.assertNotIn('pandora_module_unselected', self.rules(report))
        write(self.mods / 'Base/Pandora_Engine/ActiveMods.json', '[]')
        self.assertEqual(self.inspect()['pandora']['unselected'], ['abc'])

    def test_active_modules_marker_observations_and_source_linked_scene_names(self):
        top = self.mods / 'Top'
        write(top / 'SCSI-ACTbfco-Main.esp', 'mod')
        write(self.profile / 'plugins.txt', '*SCSI-ACTbfco-Main.esp\n')
        write(top / 'Pandora_Engine/ActiveMods.json', '[{"code":"amco","active":true}]')
        write(top / 'Nemesis_Engine/mod/patch/info.ini', 'name=Module')
        write(top / 'Nemesis_Engine/mod/patch/0_master/#0106.txt',
              '<hkcstring>Sequence_1_0</hkcstring><hkcstring>Other_1</hkcstring>')
        write(top / 'meshes/actors/character/characters/defaultmale.hkx', 'MCO_a\0mco_b')
        write(top / 'meshes/actors/character/behaviors/0_master.hkx', '\0OTHER_1\0')
        write(top / 'SKSE/Plugins/OStim/scenes/one.json',
              '{"speeds":[{"animation":"Sequence_1"},{"animation":"Other"},{"animation":"Unconnected"}]}')
        result = self.inspect()
        p = result['pandora']
        self.assertEqual(p['unselected'], ['patch'])
        self.assertEqual(p['markers']['defaultmale.hkx']['mco'], 2)
        self.assertEqual(p['scenes']['references'], 3)
        self.assertEqual(p['scenes']['modules']['patch']['unmatched'], 1)
        self.assertEqual(p['scenes']['modules']['patch']['references'], 2)
        self.assertIn('pandora_framework_mismatch', self.rules(result))
        self.assertIn('pandora_scene_gap', self.rules(result))

    def test_pg_compares_three_distinct_files_and_uses_bsa_only_for_missing_inputs(self):
        pg = self.mods / 'PG'
        catalog = {'meshes\\a.nif': dict(crc32original=crc32(b'NEW'), crc32patched=crc32(b'PG')),
                   'meshes/b.nif': dict(crc32original=crc32(b'BSA'), crc32patched=crc32(b'good')),
                   'meshes/c.nif': dict(crc32original=crc32(b'missing'), crc32patched=0)}
        write(pg / 'ParallaxGen_Diff.json', json.dumps(catalog))
        write(pg / 'meshes/a.nif', 'PG')
        write(self.mods / 'Top/meshes/a.nif', 'NEW')
        write(self.mods / 'Base/meshes/a.nif', 'OLD')
        write(pg / 'meshes/b.nif', 'bad')
        lookup = Mock(side_effect=lambda key: (crc32(b'BSA'), 'Other.bsa') if key == 'meshes/b.nif' else None)
        result = self.inspect(archive_lookup=lookup)
        self.assertEqual([c.args[0] for c in lookup.call_args_list], ['meshes/b.nif', 'meshes/c.nif'])
        record = result['pg']['manifests'][0]
        self.assertEqual(record['original'], {'matched': 2, 'unresolved': 1})
        self.assertEqual(record['patched'], {'matched': 1, 'changed': 1, 'missing': 1})
        self.assertEqual(record['winner']['overridden'], 1)
        self.assertEqual(record['differences'][0]['actualWinner'], crc32(b'NEW'))
        self.assertNotEqual(record['differences'][0]['actualPatched'], crc32(b'NEW'))
        self.assertIn('pg_output_overridden', self.rules(result))
        self.assertFalse(result['complete'])

    def test_pg_invalid_manifest_paths_never_reach_lookup(self):
        bad = {key: dict(crc32original=2, crc32patched=1)
               for key in ('../out.nif', 'x.dll', '//other/net.nif', 'invalid:stream.nif')}
        bad['mesh.nif'] = dict(crc32original=True, crc32patched=1)
        for name in ('two/path.nif', 'TWO\\path.NIF'):
            bad[name] = dict(crc32original=0, crc32patched=0)
        write(self.mods / 'Top/ParallaxGen_Diff.json', json.dumps(bad))
        lookup = Mock(side_effect=AssertionError('called with an invalid key'))
        result = self.inspect(archive_lookup=lookup)
        self.assertFalse(result['complete'])
        self.assertEqual(result['pg']['manifests'][0]['checked'], 0)
        lookup.assert_not_called()

    def test_pg_does_not_use_a_disabled_original_or_claim_missing_as_overridden(self):
        write(self.mods / 'Off/meshes/a.nif', 'inactive')
        write(self.mods / 'PG/ParallaxGen_Diff.json',
              json.dumps({'meshes/a.nif': dict(crc32original=0, crc32patched=1)}))
        pg = self.inspect(archive_lookup=lambda key: (0, 'Selected.bsa'))['pg']['manifests'][0]
        self.assertEqual(pg['patched'], {'missing': 1})
        self.assertNotIn('overridden', pg['winner'])
        self.assertEqual(pg['differences'][0]['winnerSource'], 'Selected.bsa')

    def test_recheck_detects_a_same_size_same_timestamp_mesh_change(self):
        path = self.mods / 'PG/meshes/file.nif'
        write(path, 'x')
        write(self.mods / 'PG/ParallaxGen_Diff.json',
              json.dumps({'meshes/file.nif': dict(crc32original=0, crc32patched=crc32(b'x'))}))
        self.assertTrue(self.inspect(archive_lookup=lambda p: (0, 'Game.bsa'))['complete'])
        prior = path.stat()
        write(path, 'y')
        os.utime(path, ns=(prior.st_atime_ns, prior.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, 'Evidence changed'):
            self.index.recheck()

    def test_checksum_batches_preserve_order_missing_input_and_repeatability(self):
        paths = [self.mods / 'Base' / f'meshes/{i}.nif' for i in range(135)]
        for i, path in enumerate(paths):
            write(path, str(i))
        paths.append(self.mods / 'Base/meshes/missing.nif')
        index = self.build()
        first = list(index.checksums(paths + paths[:10], limit=100))
        self.assertEqual([r[0] for r in first], paths)
        self.assertEqual([r[2] for r in first[:-1]], [crc32(str(i).encode()) for i in range(135)])
        self.assertEqual(first[-1][1:], (None, None, None))
        self.assertEqual(first, list(index.checksums(paths, limit=100)))
        index.recheck()
        path = paths[129]
        before = path.stat()
        write(path, 'new')
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, 'Evidence changed'):
            index.recheck()

    def test_autotest_single_archive_stream_and_metadata_read_pin_the_same_bytes(self):
        folder = self.root / 'downloads'
        manifest = folder / 'one.7z'
        write(manifest, 'input')
        index = self.build()
        # Match the optional Autotest packages.py caller, including str(path).
        args = dict(limit=512 << 20, crc_only=True)
        digest, value, raw = index.read_input(str(manifest), **args)
        self.assertEqual((len(digest), value, raw), (64, crc32(b'input'), None))
        self.assertEqual(index.read_input(str(manifest), limit=5), (digest, value, b'input'))
        self.assertEqual(index.read_input(str(folder / 'absent.7z'), **args), (None, None, None))
        with self.assertRaisesRegex(ValueError, 'oversized'):
            index.read_input(str(manifest), limit=4, crc_only=True)
        index.recheck()
        write(manifest, 'other')
        with self.assertRaisesRegex(ValueError, 'Evidence changed'):
            index.recheck()

    def test_reject_wrong_profile_or_view(self):
        index = self.build()
        for argument in ('Absent', {'profile': 'Case'}):
            with self.assertRaises(ValueError):
                generator_inputs.inspect(index, argument)
        with self.assertRaises(ValueError):
            generator_inputs.inspect(self.build(view='vfs'), 'Case')


if __name__ == '__main__':
    unittest.main()
