# -*- coding: utf-8 -*-
"""Archive accounting over disposable files and a mocked native installer.

No manager, installed mod, token, remote service or game is accessed. Real
QSettings exercises MO2's metadata format; these tests are not host acceptance.
"""
import importlib
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import ExitStack
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_mo2
fake_mo2.install()
import common

installer = importlib.import_module(common.NAME + '.install')
archives = importlib.import_module(common.NAME + '.archives')
native = importlib.import_module(common.NAME + '.nativeinstall')
services = importlib.import_module(common.NAME + '.services')
try:
    from PyQt6.QtCore import QSettings
except ImportError:
    QSettings = None


def settings(path):
    return QSettings(path, QSettings.Format.IniFormat)


class PathContract(unittest.TestCase):
    def test_windows_aliases_traversal_and_streams_are_rejected(self):
        for path in ('', '.', '..', '/x', 'C:x', 'a/../b', 'a//b', 'a\\..\\b',
                     'CON', 'x/LPT1.txt', 'x. ', 'a:stream', 'a\x00b', 'x/aux',
                     'x*', 'x?y', 'x\ny'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                archives.archive_member(path)
        self.assertEqual(archives.archive_member('00 Core\\SKSE\\x.dll'),
                         '00 Core/SKSE/x.dll')

    def test_real_archive_extracts_only_selection_and_fomod_metadata(self):
        fx = fake_mo2.Fixture()
        try:
            svc = services.Services(fx.organizer, lambda f, timeout=None: f(), 'README.md')
            if not svc.cfg.seven_zip():
                self.skipTest('7-Zip unavailable')
            archive = fx.path('selection.zip')
            with zipfile.ZipFile(archive, 'w') as output:
                output.writestr('00 Core/a.txt', 'selected')
                output.writestr('01 Other Runtime/a.txt', 'not selected')
                output.writestr('Wrapped/FoMoD/ModuleConfig.xml', '<config/>')
                output.writestr('Wrapped/FoMoD/large-image.bin', 'not selected')
            root = svc.installer._unpack_selected(archive, ['00 Core/a.txt'])
            try:
                self.assertEqual(installer.tree_files(root),
                    {os.path.join('00 core', 'a.txt'),
                     os.path.join('wrapped', 'fomod', 'moduleconfig.xml')})
            finally:
                shutil.rmtree(root)
        finally:
            fx.cleanup()


@unittest.skipUnless(QSettings, 'PyQt6 unavailable; no host acceptance implied')
class Accounting(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.fx = fake_mo2.Fixture()
        self.stack.callback(self.fx.cleanup)
        self.svc = services.Services(self.fx.organizer, lambda f, timeout=None: f(), 'README.md')
        self.svc.guard.refusal = lambda *a: None
        self.archive = self.fx.path('downloads', 'Original-101-123.7z')
        with zipfile.ZipFile(self.archive, 'w') as archive:
            archive.writestr('00 Core/payload.esp', b'exact selected payload')
            archive.writestr('01 Wrong Runtime/payload.esp', b'must never install')
            archive.writestr('fomod/ModuleConfig.xml', b'<config/>')
        meta = settings(self.archive + '.meta')
        meta.setValue('installed', False)
        meta.setValue('uninstalled', False)
        meta.setValue('modID', 101)
        meta.setValue('fileID', 123)
        meta.setValue('version', '1.0')
        meta.setValue('signedURL', 'opaque-scratch-value-preserved')
        meta.sync()
        with open(self.archive, 'rb') as source:
            self.original = source.read()
        self.body = {'archive': self.archive, 'name': 'Native Selection', 'native': True,
                     'archiveSha256': installer.file_sha256(self.archive),
                     'files': [{'source': '00 Core/payload.esp', 'destination': 'payload.esp'}],
                     'selection': {'runtime': 'fixture', 'options': ['core']}}
        self.calls = []
        self.saved_settings = []
        self.behavior = ''
        self.stack.enter_context(patch.object(native, 'check_available', return_value=True))
        self.stack.enter_context(patch.object(native, 'install', side_effect=self.native_install))
        self.stack.enter_context(patch.object(native, 'refresh_downloads', create=True,
            side_effect=lambda *a, **kw: {'verified': self.behavior != 'model-stale', 'found': True}))
        self.stack.enter_context(patch.object(self.svc.installer, '_unpack_selected',
            side_effect=lambda arc, sources: self.unpack(arc)))

    def tearDown(self):
        self.stack.close()

    def unpack(self, arc):
        root = tempfile.mkdtemp(dir=self.fx.root)
        with zipfile.ZipFile(arc) as archive:
            archive.extractall(root)
        return root

    def native_install(self, organizer, arc, name, mappings, **kwargs):
        self.calls.append((arc, name, mappings))
        mod = organizer.createMod(fake_mo2.GuessedString(name))
        with zipfile.ZipFile(arc) as archive:
            for row in mappings:
                target = os.path.join(mod.absolutePath(), *row['destination'].split('/'))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, 'wb') as output:
                    output.write(archive.read(row['source']))
        if self.behavior == 'extra':
            open(os.path.join(mod.absolutePath(), 'unselected.dll'), 'wb').close()
        if self.behavior == 'corrupt':
            with open(os.path.join(mod.absolutePath(), mappings[0]['destination']), 'wb') as output:
                output.write(b'wrong bytes')
        if self.behavior == 'raises':
            raise native.NativeInstallError('synthetic-native-failure', {'installerInvoked': True})
        metadata_path = os.path.join(mod.absolutePath(), 'meta.ini')
        metadata = settings(metadata_path)
        metadata.setValue('installationFile', os.path.basename(arc))
        metadata.setValue('modid', 101)
        metadata.setValue('version', '1.0')
        metadata.setValue('installedFiles/size', 0 if self.behavior in
                          ('missing-file-id', 'dirty-model-ids') else 1)
        metadata.setValue('installedFiles/1/modid', 101)
        metadata.setValue('installedFiles/1/fileid', 999 if self.behavior == 'wrong-file-id' else 123)
        metadata.sync()
        download = settings(arc + '.meta')
        if self.behavior != 'not-marked':
            download.setValue('installed', True)
        if self.behavior == 'metadata-damage':
            download.remove('signedURL')
        download.sync()

        class NativeMod(fake_mo2.FakeMod):
            def installationFile(self):
                return settings(metadata_path).value('installationFile', '')

            def setPluginSetting(self, plugin, key, value):
                saved_settings.append(key)
                if ((self_behavior == 'provenance-held' and key == 'installProvenance')
                        or (self_behavior == 'checkpoint-held' and key == 'installCheckpoint')):
                    return False
                if self_behavior == 'checkpoint-not-saved' and key == 'installCheckpoint':
                    return True  # Native setters can report true after a save failure.
                if self_behavior == 'provenance-not-saved' and key == 'installProvenance':
                    return True
                metadata = settings(metadata_path)
                # MO2 addInstalledFile() dirties its model only. setPluginSetting()
                # calls saveMeta(), which finally writes the native ID array too.
                if self_behavior == 'dirty-model-ids':
                    metadata.setValue('installedFiles/size', 1)
                metadata.setValue('Plugins/' + plugin + '/' + key, value)
                metadata.sync()
                return True

            def pluginSetting(self, plugin, key, default=None):
                return settings(metadata_path).value('Plugins/' + plugin + '/' + key, default)

        self_behavior = self.behavior
        saved_settings = self.saved_settings
        native_mod = NativeMod(organizer, name)
        original_get = organizer.modList().getMod
        self.stack.enter_context(patch.object(organizer.modList(), 'getMod', side_effect=
            lambda target: native_mod if target == name else original_get(target)))
        return native_mod, {'selectionPrepared': True, 'installerInvoked': True}

    def test_completed_native_install_records_original_archive_selection_and_accounting(self):
        result = self.svc.install(self.body)
        self.assertTrue(result['applied'])
        for key in ('installationComplete', 'filesVerified', 'archiveInstalled',
                    'archiveMetadataPreserved', 'provenanceSaved', 'refreshRequested',
                    'downloadStatusVerified'):
            self.assertTrue(result[key], key)
        self.assertEqual(result['files'], 1)
        with open(self.archive, 'rb') as source:
            self.assertEqual(source.read(), self.original)
        self.assertEqual(settings(self.archive + '.meta').value('signedURL'),
                         'opaque-scratch-value-preserved')
        provenance = result['installProvenance']
        self.assertEqual(provenance['archiveSha256'], self.body['archiveSha256'])
        self.assertEqual(provenance['selection'], self.body['selection'])
        self.assertEqual(len(provenance['fomod']), 1)
        self.assertEqual(provenance['files'][0]['source'], '00 Core/payload.esp')
        self.assertEqual(provenance['nativeMetadata'], {
            'installationFile': os.path.basename(self.archive), 'version': '1.0',
            'nexusId': 101, 'gameName': 'SkyrimVR',
            'installedFiles': [{'modId': 101, 'fileId': 123}]})
        self.assertEqual(self.svc.mod({'name': ['Native Selection']})['installProvenance'], provenance)
        self.assertNotIn('signedURL', json.dumps(result))

    def test_unrecognized_download_flag_cannot_become_a_completed_install(self):
        receipt = installer.NativeReceipt(self.archive, 'Target', self.fx.mod_path('Target'))
        metadata = settings(self.archive + '.meta')
        metadata.setValue('installed', 'not-a-boolean')
        metadata.setValue('uninstalled', False)
        metadata.sync()
        with self.assertRaises(RuntimeError):
            with receipt.check('downloadSidecar', 'download-sidecar'):
                receipt.verify_download({})
        self.assertFalse(receipt.result['archiveInstalled'])
        self.assertEqual(receipt.result['checks']['downloadSidecar'], 'error')
        self.assertEqual(receipt.result['checks']['provenance'], 'not-run')

    def test_one_archive_source_can_fill_two_distinct_destinations(self):
        self.body['files'].append({'source': '00 Core/payload.esp',
                                   'destination': 'other/payload.esp'})
        with patch.object(installer, 'file_sha256', wraps=installer.file_sha256) as hashes:
            result = self.svc.install(self.body)
        sources = [call.args[0] for call in hashes.call_args_list
                   if call.args[0].endswith(os.path.join('00 Core', 'payload.esp'))]
        self.assertEqual(len(sources), 1)
        self.assertTrue(result['installationComplete'])
        self.assertEqual(result['files'], 2)
        rows = result['installProvenance']['files']
        self.assertEqual(rows[0]['sha256'], rows[1]['sha256'])
        self.assertEqual({row['destination'] for row in rows},
                         {'payload.esp', 'other/payload.esp'})

    def test_dirty_native_ids_are_saved_before_strict_readback_and_final_receipt(self):
        self.behavior = 'dirty-model-ids'
        result = self.svc.install(self.body)
        self.assertTrue(result['installationComplete'], result)
        self.assertTrue(result['nativeMetadataSaved'])
        self.assertEqual(self.saved_settings, ['installCheckpoint', 'installProvenance'])
        checkpoint = json.loads(settings(self.fx.mod_path('Native Selection') + '/meta.ini')
                                .value('Plugins/mo2aibridge/installCheckpoint'))
        self.assertFalse(checkpoint['installationComplete'])
        self.assertEqual(checkpoint['stage'], 'payload-verified')
        self.assertEqual(result['installProvenance']['nativeMetadata']['installedFiles'],
                         [{'modId': 101, 'fileId': 123}])

    def test_wrong_positive_file_id_and_failed_checkpoint_never_save_final_provenance(self):
        for behavior in ('wrong-file-id', 'checkpoint-held', 'checkpoint-not-saved'):
            with self.subTest(behavior=behavior):
                self.behavior = behavior
                self.saved_settings.clear()
                body = dict(self.body, name='Rejected ' + behavior)
                code, result = self.svc.ctx.operations.invoke('/install', body, self.svc.install)
                self.assertEqual(code, 500)
                self.assertFalse(result['installationComplete'])
                self.assertTrue(result['reconciliationRequired'])
                self.assertNotIn('installProvenance', self.saved_settings)
                self.assertFalse(settings(self.fx.mod_path(body['name']) + '/meta.ini')
                                 .contains('Plugins/mo2aibridge/installProvenance'))

    def test_unicode_filename_inventory_uses_consistent_normalization(self):
        self.body['files'][0]['destination'] = 'Straße.esp'
        self.assertTrue(self.svc.install(self.body)['installationComplete'])

    def test_native_payload_beneath_fomod_keeps_original_source_identity(self):
        with zipfile.ZipFile(self.archive, 'a') as archive:
            archive.writestr('fomod/f/esp/Data/Selected.esp', b'original nested payload')
            archive.writestr('fomod/f/alternate/Selected.esp', b'unselected alternate')
        self.body['archiveSha256'] = installer.file_sha256(self.archive)
        self.body['files'] = [{'source': 'fomod/f/esp/Data/Selected.esp',
                               'destination': 'Selected.esp'}]
        archive_hash = installer.file_sha256(self.archive)
        result = self.svc.install(self.body)
        self.assertTrue(result['installationComplete'], result)
        self.assertEqual(result['installProvenance']['files'][0]['source'],
                         'fomod/f/esp/Data/Selected.esp')
        self.assertEqual(result['installProvenance']['archiveSha256'], archive_hash)
        self.assertEqual(installer.file_sha256(self.archive), archive_hash)
        self.assertEqual(self.calls[0][0], self.archive)
        self.assertEqual(installer.tree_files(self.fx.mod_path('Native Selection')),
                         {'selected.esp', 'meta.ini'})

    def test_inventory_failure_reports_delta_before_checkpoint_without_retry(self):
        self.behavior = 'extra'
        code, result = self.svc.ctx.operations.invoke('/install', self.body, self.svc.install)
        self.assertEqual(code, 500)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(result['failureStage'], 'payload-inventory')
        self.assertEqual(result['payloadInventory'], {
            'expectedCount': 1, 'observedCount': 2, 'missingCount': 0, 'extraCount': 1,
            'missing': [], 'extra': ['unselected.dll']})
        self.assertEqual(result['checks']['payloadInventory'], 'mismatch')
        self.assertEqual(result['checks']['payloadHashes'], 'not-run')
        self.assertEqual(result['checks']['nativeMetadata'], 'not-run')
        self.assertFalse(self.saved_settings)
        self.assertFalse(result['installationComplete'])

    def test_hash_failure_has_distinct_check_and_no_completion_setting(self):
        self.behavior = 'corrupt'
        result = self.svc.install(self.body)
        self.assertEqual(result['failureStage'], 'payload-hash')
        self.assertEqual(result['checks']['payloadInventory'], 'verified')
        self.assertEqual(result['checks']['payloadHashes'], 'mismatch')
        self.assertEqual(result['checks']['nativeMetadata'], 'not-run')
        self.assertFalse(self.saved_settings)

    def test_invalid_manifest_hash_and_options_refuse_before_any_native_effect(self):
        invalid = [dict(archiveSha256='0' * 64), dict(files=[]), dict(selection={}),
                   dict(files=[{'source': 'missing.esp', 'destination': 'x.esp'}]),
                   dict(files=[{'source': '00 Core/payload.esp', 'destination': 'meta.ini'}]),
                   dict(files=[{'source': '00 Core/payload.esp', 'destination': 'INI Tweaks/x.ini'}]),
                   dict(paths=[]), dict(mode='merge'),
                   dict(files=[{'source': '00 Core/payload.esp', 'destination': 'x'},
                               {'source': '00 Core/payload.esp', 'destination': 'X/y'}])]
        for update in invalid:
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.svc.install(dict(self.body, **update))
        self.assertEqual(self.calls, [])
        self.assertFalse(os.path.exists(self.fx.mod_path('Native Selection')))
        self.assertFalse(settings(self.archive + '.meta').value('installed', type=bool))

    def test_existing_target_refuses_before_native_effect(self):
        self.body['name'] = 'Alpha Mod'
        with self.assertRaises(ValueError):
            self.svc.install(self.body)
        self.assertEqual(self.calls, [])

    def test_preview_and_install_reject_the_same_raw_windows_name_aliases(self):
        for name in ('Native Selection ', 'Native Selection.', 'Native Selection\n'):
            body = dict(self.body, name=name)
            with self.subTest(name=name):
                preview = self.svc.install_preview(body)
                self.assertFalse(preview['ready'])
                self.assertFalse(preview['accepted'])
                with self.assertRaises(ValueError):
                    self.svc.install(body)
        self.assertEqual(self.calls, [])

    def test_concurrent_target_refusal_never_suggests_deleting_foreign_mod(self):
        def foreign_target(*args, **kwargs):
            target = self.fx.mod_path(self.body['name'])
            os.mkdir(target)
            with open(os.path.join(target, 'foreign.txt'), 'w') as output:
                output.write('belongs to another operation')
            raise native.NativeInstallError('target-exists')
        with patch.object(native, 'install', side_effect=foreign_target):
            result = self.svc.install(self.body)
        self.assertFalse(result['applied'])
        self.assertIsNone(result['created'])
        self.assertIsNone(result['undo'])
        self.assertTrue(result['targetExists'])
        self.assertTrue(os.path.isfile(self.fx.mod_path('Native Selection') + '/foreign.txt'))

    def test_archive_outside_downloads_refuses_before_native_effect(self):
        outside = self.fx.path('outside.7z')
        shutil.copy2(self.archive, outside)
        self.body['archive'] = outside
        with self.assertRaises(ValueError):
            self.svc.install(self.body)
        self.assertEqual(self.calls, [])

    def test_partial_or_unverified_native_results_are_never_complete(self):
        for behavior in ('extra', 'corrupt', 'not-marked', 'metadata-damage',
                         'provenance-held', 'provenance-not-saved', 'raises',
                         'model-stale', 'missing-file-id'):
            with self.subTest(behavior=behavior):
                self.behavior = behavior
                download = settings(self.archive + '.meta')
                download.setValue('installed', False)
                download.sync()
                body = dict(self.body, name='Partial ' + behavior)
                result = self.svc.install(body)
                self.assertFalse(result['applied'])
                self.assertFalse(result['installationComplete'])
                self.assertTrue(result['partial'])
                self.assertTrue(result['reconciliationRequired'])
                if behavior == 'raises':
                    self.assertIsNone(result['undo'])
                    self.assertIsNone(result['created'])
                else:
                    self.assertIsNotNone(result['undo'])
                self.assertNotIn('opaque-scratch-value', json.dumps(result))
                if behavior == 'metadata-damage':
                    meta = settings(self.archive + '.meta')
                    meta.setValue('signedURL', 'opaque-scratch-value-preserved')
                    meta.sync()

    def test_archive_inspection_keeps_unknowns_and_rejects_entities(self):
        parser = importlib.import_module(common.NAME + '.fomod')
        xml = b'<config><moduleDependencies><fileDependency file="A.esp" state="Active"/><flagDependency flag="VR" value="1"/></moduleDependencies></config>'
        deps = parser.parse(xml).find('moduleDependencies')
        self.assertIsNone(parser.condition(deps, {'a.esp': 'Active'}, {}))
        self.assertFalse(parser.condition(deps, {'a.esp': 'Inactive'}, {}))
        for bad in [b'<!DOCTYPE x><config/>', b'<bad/>', b'<config>', '<!DOCTYPE x><config/>'.encode('utf-16')]:
            with self.assertRaises(ValueError):
                parser.parse(bad)

    def test_explicit_fomod_choice_and_conditional_override(self):
        parser = importlib.import_module(common.NAME + '.fomod')
        root = parser.parse(b"""
        <config><requiredInstallFiles><folder source="Core" destination=""/></requiredInstallFiles>
        <installSteps><installStep name="Runtime"><optionalFileGroups>
        <group type="SelectExactlyOne" name="Choose"><plugins>
        <plugin name="VR"><description>VR only</description>
        <conditionFlags><flag name="VR">1</flag></conditionFlags>
        <typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
        <plugin name="SE"><typeDescriptor><type name="Optional"/></typeDescriptor></plugin>
        </plugins></group></optionalFileGroups></installStep></installSteps>
        <conditionalFileInstalls><patterns><pattern><dependencies>
        <flagDependency flag="VR" value="1"/></dependencies><files>
        <file source="VR/a.dll" destination="a.dll" priority="1"/>
        </files></pattern></patterns></conditionalFileInstalls></config>""")
        for ids in [set(), {'0.0.0', '0.0.1'}, {'absent'}]:
            self.assertTrue(parser.choices(root, {}, ids)[2])
        info, entries, problems = parser.choices(root, {}, {'0.0.0'})
        self.assertFalse(problems)
        self.assertEqual(info['groups'][0]['options'][0]['name'], 'VR')
        members = {'core/a.dll': 'Core/a.dll', 'vr/a.dll': 'VR/a.dll'}
        self.assertEqual(parser.mappings(entries, members, ''),
                         [dict(source='VR/a.dll', destination='a.dll')])
        entries[1].set('priority', '0')
        with self.assertRaises(ValueError):
            parser.mappings(entries, members, '')

    def test_folders_at_different_depths_use_exact_path_components(self):
        parser = importlib.import_module(common.NAME + '.fomod')
        members = {p.lower(): p for p in ('P/Core0/a', 'P/Core VR/b', 'P/Core/s/a', 'P/Core/\u0130',
                                           'P/Mesh/\U0001f400.nif', 'P/Mesh2/elsewhere')}
        entries = list(parser.parse(b'<config><folder source="core" destination=""/>'
                                    b'<folder source="MESH" destination="New"/></config>'))
        rows = parser.mappings(entries, members, 'p/')
        self.assertEqual({m['destination'] for m in rows}, {'s/a', '\u0130', 'New/\U0001f400.nif'})
        self.assertEqual(rows, parser.mappings(entries, dict(reversed(members.items())), 'p/'))
        entries[-1].set('source', 'Me')
        with self.assertRaisesRegex(ValueError, 'Missing source'):
            parser.mappings(entries, members, 'p/')
        with self.assertRaisesRegex(ValueError, 'Folder expansion limit'):
            parser.mappings(entries * 2500, dict.fromkeys(range(1001)), '')

    def test_retired_copy_inputs_never_start_installation(self):
        for update in ({'paths': ['']}, {'native': False}, {'native': None},
                       {'mode': 'merge'}, {'mode': 'replace'}, {'mode': ''}):
            with self.assertRaises(ValueError):
                self.svc.install(dict(self.body, **update))
        self.assertEqual(self.calls, [])


if __name__ == '__main__':
    unittest.main()
