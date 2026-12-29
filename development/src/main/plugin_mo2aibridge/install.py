# -*- coding: utf-8 -*-
"""One explicit, hash-checked selection installed through MO2."""
from contextlib import contextmanager
import os
import json
import shutil

import mobase

from . import PLUGIN_ID, i18n
from .mo2settings import download_flags, ini, installed_file_rows
from .base import Domain, flag, folder_name, inside, path_key
from .archives import (ArchiveExtractor, archive_path, checked_archive, file_sha256,
                       copy_selection, in_downloads, is_config, selection_mappings, tree_files, walk_error)


def _require(condition, reason):
    if not condition:
        raise RuntimeError(i18n.t('err.nativeInstall', reason=reason))


class NativeReceipt:
    """A single installation's progress and durable, read-back evidence."""

    def __init__(self, arc, name, target):
        self.arc = arc
        self.stage = 'native-start'
        self.result = dict(mod=name, path=target, created=None, existed=False, mode='new',
                           archive=os.path.basename(arc), backend='native', files=0,
                           filesVerified=False, archiveInstalled=False, archiveMetadataPreserved=False,
                           downloadStatusVerified=False, nativeMetadataSaved=False,
                           installationComplete=False, provenanceSaved=False, refreshRequested=False,
                           undo=None, checks=dict.fromkeys(('payloadInventory', 'payloadHashes',
                               'nativeMetadata', 'downloadSidecar', 'downloadModel', 'provenance'), 'not-run'))

    @contextmanager
    def check(self, key, stage):
        self.stage = stage
        checks = self.result['checks']
        checks[key] = 'checking'
        try:
            yield
        except Exception:
            if checks[key] == 'checking':
                checks[key] = 'error'
            raise
        checks[key] = 'verified'

    def fail(self, exc):
        self.result.update(applied=False, failed=True, partial=True, error=str(exc),
                           reconciliationRequired=True, failureStage=self.stage,
                           targetExists=os.path.isdir(self.result['path']))
        if getattr(exc, 'receipt', None):
            self.result['native'] = exc.receipt

    def _save(self, mod, key, value, write_error, read_error):
        _require(mod.setPluginSetting(PLUGIN_ID, key, value), write_error)
        metadata = ini(os.path.join(self.result['path'], 'meta.ini'))
        metadata.sync()
        _require(metadata.status() == metadata.Status.NoError, 'metadata-unreadable')
        _require(mod.pluginSetting(PLUGIN_ID, key, '') == value and
                 metadata.value('Plugins/' + PLUGIN_ID + '/' + key, '') == value and
                 metadata.status() == metadata.Status.NoError, read_error)
        return metadata

    def checkpoint(self, mod, original, expected, limit):
        """A checkpoint forces saveMeta() before reading MO2's otherwise dirty ID array."""
        installed_from = mod.installationFile()
        _require(installed_from and os.path.basename(installed_from.replace('\\', '/')) ==
                 self.result['archive'], 'archive-association')
        checkpoint = json.dumps(dict(schemaVersion=1, stage='payload-verified', installationComplete=False,
                                     archiveSha256=expected, files=self.result['files']), sort_keys=True)
        metadata = self._save(mod, 'installCheckpoint', checkpoint, 'metadata-save', 'metadata-save-readback')
        self.result['nativeMetadataSaved'] = True
        try:
            mod_id, file_id = (int(original.get(key) or 0) for key in ('modID', 'fileID'))
        except (ValueError, TypeError):
            raise RuntimeError(i18n.t('err.nativeInstall', reason='source-identity-invalid')) from None
        if mod_id > 0:
            _require(mod.nexusId() == mod_id, 'mod-id-readback')
        game, version = original.get('gameName'), original.get('version')
        if game:
            _require(mod.gameName() == game, 'game-readback')
        if version:
            _require(mod.version().displayString() == mobase.VersionInfo(str(version)).displayString(),
                     'version-readback')
        try:
            rows = installed_file_rows(metadata, limit, default=0)
        except OverflowError:
            raise RuntimeError(i18n.t('err.nativeInstall', reason='installed-file-limit')) from None
        pairs = [(int(row['modId']), int(row['fileId'])) for row in rows]
        if mod_id > 0 and file_id > 0:
            _require((mod_id, file_id) in pairs, 'installed-file-identity')
        return [dict(modId=m, fileId=f) for m, f in pairs]

    def verify_download(self, original):
        # Never include private download fields or their values in a reply.
        path = self.arc + '.meta'
        download = ini(path)
        self.result['archiveMetadataPreserved'] = all(
            download.contains(key) and download.value(key) == value for key, value in original.items())
        _require(self.result['archiveMetadataPreserved'], 'download-metadata-changed')
        self.result['archiveInstalled'] = (os.path.isfile(path) and download_flags(download) == (True, False)
                                           and download.status() == download.Status.NoError)
        _require(self.result['archiveInstalled'], 'download-accounting')

    def persist(self, mod, provenance, installed):
        provenance['nativeMetadata'] = dict(installationFile=mod.installationFile(),
            version=mod.version().displayString(), nexusId=mod.nexusId(), gameName=mod.gameName(),
            installedFiles=installed)
        encoded = json.dumps(provenance, ensure_ascii=False, sort_keys=True)
        self._save(mod, 'installProvenance', encoded, 'provenance-write', 'provenance-readback')
        self.result['provenanceSaved'] = True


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
        receipt = NativeReceipt(arc, name, target)
        res = receipt.result
        touched = False
        original_download = {}
        try:
            def perform():
                nonlocal touched
                preflight()
                if file_sha256(arc) != expected:
                    raise ValueError(i18n.t('err.archiveHash'))
                res['downloadBefore'] = nativeinstall.refresh_downloads(
                    self.o, arc, require_installed=False)
                _require(res['downloadBefore'].get('found') is True, 'download-not-indexed')
                download = ini(arc + '.meta')
                _require(download.status() == download.Status.NoError, 'download-metadata-unreadable')
                original_download.update({key: download.value(key) for key in download.allKeys()
                                          if key not in ('installed', 'uninstalled')})
                touched = True  # Native install may have partial effects even when it fails.
                return nativeinstall.install(self.o, arc, name, files,
                    poll_ms=int(self.cfg.get('nativeInstallPollMs')))
            mod, native_receipt = self.run_main(perform)
            receipt.stage = 'native-return'
            res['native'] = native_receipt
            _require(mod is not None, 'no-mod')
            _require(path_key(self.run_main(mod.absolutePath)) == path_key(target), 'target-mismatch')
            # Offer undo only for the directory proven to belong to this invocation.
            res.update(created=True, undo={'route': '/mods/remove', 'body': {'mod': name}})
            with receipt.check('payloadInventory', 'payload-inventory'):
                _, delta = self.payload_inventory(target, manifest, self.limit())
                res['payloadInventory'] = delta
                if delta['missingCount'] or delta['extraCount']:
                    res['checks']['payloadInventory'] = 'mismatch'
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='payload-inventory'))
            with receipt.check('payloadHashes', 'payload-hash'):
                if next(self.payload_mismatches(target, manifest), None) is not None:
                    res['checks']['payloadHashes'] = 'mismatch'
                    raise RuntimeError(i18n.t('err.nativeInstall', reason='payload-hash'))
            receipt.stage = 'archive-recheck'
            if file_sha256(arc) != expected:
                raise RuntimeError(i18n.t('err.archiveHash'))
            res.update(files=len(manifest), filesVerified=True)

            def finish():
                with receipt.check('nativeMetadata', 'native-metadata'):
                    self._guard_install(body)
                    installed = receipt.checkpoint(mod, original_download, expected, self.limit())
                with receipt.check('downloadSidecar', 'download-sidecar'):
                    receipt.verify_download(original_download)
                with receipt.check('downloadModel', 'download-model'):
                    res['downloadStatus'] = nativeinstall.refresh_downloads(self.o, arc)
                    res['downloadStatusVerified'] = res['downloadStatus'].get('verified') is True
                    _require(res['downloadStatusVerified'], 'download-model-unverified')
                self._guard_install(body, 'op.refresh')
                with receipt.check('provenance', 'provenance-save'):
                    receipt.persist(mod, provenance, installed)
                receipt.stage = 'refresh'
                self.o.refresh(True)
                res['refreshRequested'] = True

            self.run_main(finish)
            res.update(installationComplete=True, installProvenance=provenance)
        except Exception as exc:
            if not touched:
                raise
            receipt.fail(exc)
        return res

    def _unpack_selected(self, arc, sources):
        return self.archives.unpack_selected(arc, sources)
