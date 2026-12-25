# -*- coding: utf-8 -*-
"""One explicit, hash-checked selection installed through MO2."""
import os
import json
import shutil

import mobase

from . import PLUGIN_ID, i18n
from .reading import installed_file_rows
from .base import Domain, flag, folder_name, inside, path_key
from .archives import (ArchiveExtractor, archive_path, checked_archive, file_sha256,
                       copy_selection, in_downloads, is_config, selection_mappings, tree_files, walk_error)


class Installer(Domain):
    def __init__(self, ctx, guard):
        super().__init__(ctx, guard)
        self.archives = ArchiveExtractor(ctx.cfg)

    def install(self, body):
        def prepare():
            archive_path(body)
            folder_name(body.get('name'))
            self._require_selection(body)

        return self.change('install', lambda: self._install_native(body),
                           on_main=False, prepare=prepare)

    @staticmethod
    def _require_selection(body):
        if ('native' in body and not flag(body, 'native')) or 'mode' in body or 'paths' in body:
            raise ValueError(i18n.t('err.nativeNewOnly'))

    def selection_inputs(self, body):
        """Validate/hash explicit native inputs without manager calls or setup writes."""
        self._require_selection(body)
        name = folder_name(body.get('name'))
        files = selection_mappings(body.get('files'))
        selection = copy_selection(body.get('selection', {}))
        arc, expected = checked_archive(body)
        return arc, name, files, selection, expected

    def selection_evidence(self, arc, files, selection, expected):
        """Hash explicit original members in owned scratch; never call native installation."""
        tmp = self._unpack_selected(arc, [row['source'] for row in files])
        manifest, fomods = [], []
        try:
            for dp, dirs, names in os.walk(tmp, onerror=walk_error):
                if any(not inside(tmp, os.path.join(dp, n)) for n in dirs + names):
                    raise ValueError(i18n.t('err.installFiles'))
                for entry in names:
                    path = os.path.join(dp, entry)
                    rel = os.path.relpath(path, tmp).replace(os.sep, '/')
                    if is_config(rel):
                        fomods.append({'path': rel, 'sha256': file_sha256(path)})
            if fomods and not selection:
                raise ValueError(i18n.t('err.installSelection'))
            sources = {}
            for row in files:
                path = os.path.join(tmp, *row['source'].split('/'))
                if path not in sources:
                    if not inside(tmp, path) or not os.path.isfile(path):
                        raise ValueError(i18n.t('err.noPathInArchive', path=row['source']))
                    sources[path] = dict(sha256=file_sha256(path), bytes=os.path.getsize(path))
                manifest.append(dict(row, **sources[path]))
            if file_sha256(arc) != expected:
                raise ValueError(i18n.t('err.archiveHash'))
            return {'schemaVersion': 1, 'archive': arc, 'archiveSha256': expected,
                    'archiveBytes': os.path.getsize(arc), 'selection': selection,
                    'fomod': fomods, 'files': manifest}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @staticmethod
    def payload_inventory(target, manifest, limit):
        """One definition of an exact native payload for install and later verification."""
        wanted = {row['destination'].replace('/', os.sep).lower() for row in manifest}
        actual = tree_files(target) - {'meta.ini'}
        missing, extra = wanted - actual, actual - wanted
        limit = max(0, limit)
        return actual, dict(expectedCount=len(wanted), observedCount=len(actual),
                            missingCount=len(missing), extraCount=len(extra),
                            missing=sorted(missing)[:limit], extra=sorted(extra)[:limit])

    @staticmethod
    def payload_mismatches(target, manifest):
        """The installer can stop at the first mismatch. Audits count them all."""
        for row in manifest:
            path = os.path.join(target, *row['destination'].split('/'))
            if (not inside(target, path) or not os.path.isfile(path)
                    or os.path.getsize(path) != row['bytes'] or file_sha256(path) != row['sha256']):
                yield row['destination']

    def _guard_install(self, body, operation='op.install'):
        self.ctx.expected(body)
        if self.guard.refusal(operation):
            raise RuntimeError(i18n.t('err.installRefresh'))

    def _install_native(self, body):
        """Install the selection, then independently verify payload and native accounting.

        Refuse existing targets before MO2 can open an overwrite wizard.
        """
        from . import nativeinstall
        arc, name, files, selection, expected = self.selection_inputs(body)

        def preflight():
            self._guard_install(body)
            if not in_downloads(arc, self.o.downloadsPath()):
                raise ValueError(i18n.t('err.nativeDownloads'))
            try:
                target = nativeinstall.new_target(self.o, name)
            except nativeinstall.NativeInstallError:
                raise ValueError(i18n.t('err.nativeNewOnly')) from None
            nativeinstall.check_available(self.o)
            return target
        target = self.run_main(preflight)
        provenance = self.selection_evidence(arc, files, selection, expected)
        manifest = provenance['files']
        res = {'mod': name, 'path': target, 'created': None, 'existed': False, 'mode': 'new',
               'archive': os.path.basename(arc), 'backend': 'native',
               'files': 0, 'filesVerified': False, 'archiveInstalled': False,
               'archiveMetadataPreserved': False,
               'downloadStatusVerified': False,
               'nativeMetadataSaved': False,
               'installationComplete': False, 'provenanceSaved': False,
               'refreshRequested': False, 'undo': None,
               'checks': {key: 'not-run' for key in ('payloadInventory', 'payloadHashes',
                    'nativeMetadata', 'downloadSidecar', 'downloadModel', 'provenance')}}
        touched, owned = False, False
        original_download = {}
        stage = 'native-start'
        try:
            def perform():
                nonlocal touched
                preflight()
                if file_sha256(arc) != expected:
                    raise ValueError(i18n.t('err.archiveHash'))
                from PyQt6.QtCore import QSettings
                res['downloadBefore'] = nativeinstall.refresh_downloads(
                    self.o, arc, require_installed=False)
                if res['downloadBefore'].get('found') is not True:
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='download-not-indexed'))
                download = QSettings(arc + '.meta', QSettings.Format.IniFormat)
                if download.status() != QSettings.Status.NoError:
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='download-metadata-unreadable'))
                original_download.update({key: download.value(key) for key in download.allKeys()
                                          if key not in ('installed', 'uninstalled')})
                touched = True  # Native install may have partial effects even when it fails.
                return nativeinstall.install(self.o, arc, name, files,
                    poll_ms=int(self.cfg.get('nativeInstallPollMs')))
            mod, native_receipt = self.run_main(perform)
            stage = 'native-return'
            res['native'] = native_receipt
            if mod is None:
                raise RuntimeError(i18n.t('err.nativeInstall', reason='no-mod'))
            actual_target = self.run_main(mod.absolutePath)
            if path_key(actual_target) != path_key(target):
                raise RuntimeError(i18n.t('err.nativeInstall', reason='target-mismatch'))
            owned = True  # A confirmed native result, not a concurrent folder's existence.
            res['created'] = True
            stage = 'payload-inventory'
            _, delta = self.payload_inventory(target, manifest, self.limit())
            res['payloadInventory'] = delta
            mismatch = delta['missingCount'] or delta['extraCount']
            res['checks']['payloadInventory'] = 'mismatch' if mismatch else 'verified'
            if mismatch:
                raise RuntimeError(i18n.t('err.nativeInstall', reason='payload-inventory'))
            stage = 'payload-hash'
            res['checks']['payloadHashes'] = 'checking'
            if next(self.payload_mismatches(target, manifest), None) is not None:
                res['checks']['payloadHashes'] = 'mismatch'
                raise RuntimeError(i18n.t('err.nativeInstall', reason='payload-hash'))
            res['checks']['payloadHashes'] = 'verified'
            stage = 'archive-recheck'
            if file_sha256(arc) != expected:
                raise RuntimeError(i18n.t('err.archiveHash'))
            res.update(files=len(manifest), filesVerified=True)

            def finish():
                nonlocal stage
                stage = 'native-metadata'
                res['checks']['nativeMetadata'] = 'checking'
                self._guard_install(body)
                # Core has already added installedFiles and marked the original download.
                # Save through the model so a later native save cannot erase provenance.
                installed_from = mod.installationFile()
                if not installed_from or os.path.basename(installed_from.replace('\\', '/')) != os.path.basename(arc):
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='archive-association'))
                from PyQt6.QtCore import QSettings
                # addInstalledFile() dirties MO2's model without saving meta.ini.
                # setPluginSetting() calls saveMeta(): persist an explicitly
                # incomplete checkpoint before checking the native ID array.
                # Never write the completed provenance merely to force a save.
                checkpoint = json.dumps({'schemaVersion': 1, 'stage': 'payload-verified',
                    'installationComplete': False, 'archiveSha256': expected,
                    'files': len(manifest)}, sort_keys=True)
                if not mod.setPluginSetting(PLUGIN_ID, 'installCheckpoint', checkpoint):
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='metadata-save'))
                metadata = QSettings(os.path.join(target, 'meta.ini'), QSettings.Format.IniFormat)
                metadata.setFallbacksEnabled(False)
                metadata.sync()
                if metadata.status() != QSettings.Status.NoError:
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='metadata-unreadable'))
                if (mod.pluginSetting(PLUGIN_ID, 'installCheckpoint', '') != checkpoint or
                        metadata.value('Plugins/' + PLUGIN_ID + '/installCheckpoint', '') != checkpoint):
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='metadata-save-readback'))
                res['nativeMetadataSaved'] = True
                mod_id = original_download.get('modID', 0)
                file_id = original_download.get('fileID', 0)
                try:
                    mod_id, file_id = int(mod_id or 0), int(file_id or 0)
                except (ValueError, TypeError):
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='source-identity-invalid'))
                if mod_id > 0 and mod.nexusId() != mod_id:
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='mod-id-readback'))
                game = original_download.get('gameName')
                version = original_download.get('version')
                if game and mod.gameName() != game:
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='game-readback'))
                if version and mod.version().displayString() != mobase.VersionInfo(str(version)).displayString():
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='version-readback'))
                try:
                    rows = installed_file_rows(metadata, self.limit(), default=0)
                except OverflowError:
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='installed-file-limit')) from None
                installed_pairs = [(int(row['modId']), int(row['fileId'])) for row in rows]
                if mod_id > 0 and file_id > 0:
                    if (mod_id, file_id) not in installed_pairs:
                        raise RuntimeError(i18n.t('err.nativeInstall', reason='installed-file-identity'))
                res['checks']['nativeMetadata'] = 'verified'
                stage = 'download-sidecar'
                res['checks']['downloadSidecar'] = 'checking'
                download = QSettings(arc + '.meta', QSettings.Format.IniFormat)
                res['archiveMetadataPreserved'] = all(
                    download.contains(key) and download.value(key) == value
                    for key, value in original_download.items())
                if not res['archiveMetadataPreserved']:
                    # Never put credentials/signed URLs or their original values in replies.
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='download-metadata-changed'))
                res['archiveInstalled'] = (os.path.isfile(arc + '.meta') and
                    download.status() == QSettings.Status.NoError and
                    download.value('installed', False, type=bool) and
                    not download.value('uninstalled', False, type=bool))
                if not res['archiveInstalled']:
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='download-accounting'))
                res['checks']['downloadSidecar'] = 'verified'
                stage = 'download-model'
                res['checks']['downloadModel'] = 'checking'
                res['downloadStatus'] = nativeinstall.refresh_downloads(self.o, arc)
                res['downloadStatusVerified'] = res['downloadStatus'].get('verified') is True
                if not res['downloadStatusVerified']:
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='download-model-unverified'))
                res['checks']['downloadModel'] = 'verified'
                self._guard_install(body, 'op.refresh')
                # A historical receipt is not proof of a later ordinary Replace.
                # Bind new receipts to native metadata without promising a future
                # payload/hash check merely because this snapshot still matches.
                provenance['nativeMetadata'] = {
                    'installationFile': mod.installationFile(),
                    'version': mod.version().displayString(), 'nexusId': mod.nexusId(),
                    'gameName': mod.gameName(),
                    'installedFiles': [{'modId': m, 'fileId': f} for m, f in installed_pairs]}
                stage = 'provenance-save'
                res['checks']['provenance'] = 'checking'
                encoded = json.dumps(provenance, ensure_ascii=False, sort_keys=True)
                if not mod.setPluginSetting(PLUGIN_ID, 'installProvenance', encoded):
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='provenance-write'))
                metadata.sync()
                if (mod.pluginSetting(PLUGIN_ID, 'installProvenance', '') != encoded or
                        metadata.value('Plugins/' + PLUGIN_ID + '/installProvenance', '') != encoded or
                        metadata.status() != QSettings.Status.NoError):
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='provenance-readback'))
                res['provenanceSaved'] = True
                res['checks']['provenance'] = 'verified'
                stage = 'refresh'
                self.o.refresh(True)
                res['refreshRequested'] = True
            self.run_main(finish)
            res.update(installationComplete=True, installProvenance=provenance,
                       undo={'route': '/mods/remove', 'body': {'mod': name}})
        except Exception as exc:
            if not touched:
                raise
            res.update(applied=False, failed=True, partial=True, error=str(exc),
                       reconciliationRequired=True, failureStage=stage)
            for key, state in res['checks'].items():
                if state == 'checking':
                    res['checks'][key] = 'error'
            if getattr(exc, 'receipt', None):
                res['native'] = exc.receipt
            res['targetExists'] = os.path.isdir(target)
            res['undo'] = ({'route': '/mods/remove', 'body': {'mod': name}} if owned else None)
        return res

    def _unpack_selected(self, arc, sources):
        return self.archives.unpack_selected(arc, sources)
