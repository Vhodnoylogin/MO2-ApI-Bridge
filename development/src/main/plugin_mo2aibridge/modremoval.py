"""One native mod removal, with evidence captured before each irreversible step."""
import base64
import os

from . import i18n, nativeui, winapi
from .archives import copy_selection, in_downloads, selection_mappings, valid_digest
from .base import flag, safe
from .jsonio import compact
from .reading import mod_card_fields, mod_receipt, mod_target, read_provenance, require_mod
from .vfsverify import file_stamp, redirected


def _archive_identity(path, downloads):
    """A stale or redirected installationFile must not select another file for recycling."""
    if not in_downloads(path, downloads):
        raise ValueError(i18n.t('err.removeArchive'))
    info = os.lstat(path)
    if redirected(info) or not os.path.isfile(path):
        raise ValueError(i18n.t('err.removeArchive'))
    return file_stamp(info)


def receipt_evidence(raw):
    """Detach native receipt values into lossless JSON evidence before removal."""
    if raw is None or isinstance(raw, str):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        native_type = 'bytearray' if isinstance(raw, bytearray) else 'bytes'
    else:
        try:
            from PyQt6.QtCore import QByteArray
        except ImportError:
            QByteArray = None
        if QByteArray is None or not isinstance(raw, QByteArray):
            # Never stringify a foreign native wrapper or silently discard its value.
            raise ValueError(i18n.t('err.receiptEncoding'))
        native_type, raw = 'QByteArray', bytes(raw)
    return {'nativeType': native_type, 'encoding': 'base64',
            'data': base64.b64encode(raw).decode('ascii')}


def removal_reversal(card, archive_kept=True):
    """Describe retained evidence; a historical selection is never a payload backup."""
    evidence = {'complete': False, 'scope': 'historical-installation',
                'archiveOnlyUndoRestoresSelection': False,
                'archiveHashVerified': False, 'payloadHashesVerified': False,
                'diskAtomic': False,
                'nativeReinstall': None, 'reasons': []}
    record = card.get('installProvenance')
    if not archive_kept or not card.get('archivePath'):
        evidence['reasons'].append('archive-unavailable')
    if card.get('installProvenanceStatus', {}).get('state') != 'metadata-match':
        evidence['reasons'].append('historical-metadata-not-current')
    try:
        if (not isinstance(record, dict) or type(record.get('schemaVersion')) is not int
                or record['schemaVersion'] != 1):
            raise ValueError()
        digest = record.get('archiveSha256')
        if not valid_digest(digest):
            raise ValueError()
        rows = record.get('files')
        if not isinstance(rows, list) or not rows:
            raise ValueError()
        files = selection_mappings([{'source': row['source'], 'destination': row['destination']}
                                    for row in rows])
        selection = copy_selection(record.get('selection'))
        fomod = record.get('fomod')
        if not isinstance(fomod, list) or (fomod and not selection):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        evidence['reasons'].append('explicit-selection-inputs-incomplete')
    if not evidence['reasons']:
        evidence['nativeReinstall'] = {
            'route': '/install',
            'body': {'archive': card['archivePath'], 'name': card['mod'], 'native': True,
                     'archiveSha256': digest.lower(), 'files': files, 'selection': selection},
            'scope': 'recorded-selection', 'requiresRevalidation': True,
            'restoresCurrentPayload': False}
    # Reinstallation does not restore later payload edits, profile state or every metadata field.
    return evidence


def removal_card(ops, m, ml):
    """Snapshot native reversal evidence before removal, on the main thread."""
    name = m.name()
    card = mod_card_fields(name, m, mod_target(ml, name, m), ops.nexus_url)
    arc = card['installationFile']
    arc_path = ''
    if arc:
        cand = os.path.join(safe(ops.o.downloadsPath, '') or '', arc)
        arc_path = cand if os.path.isfile(cand) else ''
    raw, available = mod_receipt(m)
    # Removal historically reports MO2 comments as notes. Keep that contract.
    return dict(card, notes=safe(m.comments, '') or '', archivePath=arc_path,
                archiveOnDisk=bool(arc_path), installProvenanceRaw=receipt_evidence(raw),
                installProvenanceSettingAvailable=available)


def assess_removal_card(card, limit):
    """Decode receipts and read bounded disk evidence off Qt, before deleting anything."""
    card['files'] = safe(lambda: sum(len(fs) for _, _, fs in os.walk(card['path'])), -1)
    current = {key: card[key] for key in ('nexusId', 'gameName', 'version', 'installationFile')}
    raw = card['installProvenanceRaw']
    if isinstance(raw, dict):
        raw = base64.b64decode(raw['data'])
    card['installProvenance'], card['installProvenanceStatus'] = read_provenance(
        raw, current, card['path'], limit,
        unavailable=not card['installProvenanceSettingAvailable'])
    # Prove the complete pre-delete evidence survives the actual wire encoding.
    # In particular, a foreign native value must never leave deletion successful
    # but its operation result impossible to return or poll.
    try:
        compact(card, allow_nan=False)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(i18n.t('err.receiptEncoding')) from None


def _choices(snapshot):
    return {key: snapshot[key] for key in ('order', 'states')}


def _confirmation_only(running):
    # nativeui must first validate the exact confirmation. A running process
    # or an unresolved launch still takes precedence over that dialog.
    return (running.get('windowLocked') is True and running.get('app', False) is None
            and running.get('pids') == [] and running.get('mo2Run') == []
            and running.get('viaMO2') is False and running.get('isGame') is False
            and running.get('heldByUnknown') is True)


class ModRemoval:
    """Request-local state. Native model access stays on Qt, waiting and hashing stay off it."""

    def __init__(self, ops, body):
        self.ops = ops
        self.ctx = ops.ctx
        self.body = body
        self.mod = body.get('mod')
        self.preservation_started = False
        self.archive = None

    def prepare(self):
        if not isinstance(self.mod, str) or not self.mod:
            raise ValueError(i18n.t('err.needMod'))
        self.with_archive = flag(self.body, 'withArchive')

    def _inspect(self):
        self.ctx.expected(self.body)
        stop = self.ops.busy_refusal('remove')
        if stop:
            return stop
        ml = self.ops.o.modList()
        self.card = removal_card(self.ops, require_mod(ml, self.mod), ml)
        stop = self.ops.danger(self.body, 'remove')
        if stop:
            stop.update(mod=self.mod, card=self.card, withArchive=self.with_archive)
            return stop
        if self.with_archive and self.card['archivePath']:
            self.archive = _archive_identity(self.card['archivePath'], self.ops.o.downloadsPath())
        self.setup = self.ops._setup()
        self.plugins = _choices(self.ops.plugin_snapshot())
        pl = self.ops.o.pluginList()
        self.keep = [name for name in self.plugins['order'] if pl.origin(name) != self.mod]

    def _check(self, *, confirmation=False):
        self.ctx.expected(self.body)
        if self.ops._setup() != self.setup:
            raise RuntimeError(i18n.t('err.removeState'))
        snapshot = self.ops.plugin_snapshot()
        if _choices(snapshot) != self.plugins:
            raise RuntimeError(i18n.t('err.removeState'))
        if not snapshot['persisted'] or not self.ops._modlist_persisted(self.setup):
            raise RuntimeError(i18n.t('err.removePending'))
        stop = self.ops.guard.refusal('op.remove')
        if stop and not (confirmation and _confirmation_only(stop.get('running') or {})):
            raise RuntimeError(i18n.t('err.removeState'))

    def _refresh(self, before):
        def preflight():
            if before:
                self._check()
                winapi.check_file_replaceable(os.path.join(self.setup[0], 'modlist.txt'))
            else:
                self.ctx.expected(self.body)
                if (os.path.realpath(self.ops.o.profile().absolutePath()) != self.setup[0]
                        or self.ops.guard.refusal('op.refresh')):
                    raise RuntimeError(i18n.t('err.removeState'))

        def mark():
            self.preservation_started = True

        status = self.ops.refresh_tracker.cycle(self.ctx, preflight, mark,
            self.ops.timeout('modRemoveRefresh'), 'err.removeRefresh')
        if status != 'observed':
            raise RuntimeError(i18n.t('err.removeRefresh'))

    def _remove(self):
        self._check()
        return self.ops.remove_native(self.ops.o, self.mod, self.card['path'],
            timeout=self.ops.timeout('modRemoveConfirm'),
            poll_ms=int(self.ops.cfg.get('modRemovalPollMs')),
            before_confirm=lambda: self._check(confirmation=True))

    def _readback(self, out):
        self.ctx.expected(self.body)
        setup = self.ops._setup()
        snapshot = self.ops.plugin_snapshot()
        retained = set(self.keep)
        unchanged = setup == self.expected
        checks = dict(
            modelRemoved=self.ops.o.modList().getMod(self.mod) is None,
            filesystemRemoved=not os.path.lexists(self.card['path']),
            otherModsPreserved=unchanged,
            profilePersisted=unchanged and self.ops._modlist_persisted(setup, absent=self.mod),
            pluginsPersisted=snapshot['persisted'],
            otherPluginsPreserved=(
                [n for n in snapshot['order'] if n in retained] == self.keep
                and all(snapshot['states'].get(n) == self.plugins['states'][n] for n in self.keep)
                and set(snapshot['order']) <= set(self.plugins['order'])))
        out.update(checks)
        if out['nativeRemoval'].get('removed') is not True or not all(checks.values()):
            raise RuntimeError(i18n.t('err.removeFailed', mod=self.mod))
        out.update(applied=True, removalComplete=True)
        # Stay in the same Qt callback. Never recycle between two queued model events.
        if self.archive is not None:
            self.phase = 'archive'
            if self.ops.guard.refusal('op.remove'):
                raise RuntimeError(i18n.t('err.removeState'))
            path = self.card['archivePath']
            if (_archive_identity(path, self.ops.o.downloadsPath()) != self.archive
                    or not winapi.recycle(path)):
                raise RuntimeError(i18n.t('err.removeArchive'))
            out.update(archiveKept=False, archiveRecycled=True)

    def run(self):
        if self.ctx.on_qt_thread():
            raise RuntimeError(i18n.t('err.removeThread'))
        stop = self.ops.run_main(self._inspect)
        card = stop.get('card') if stop else self.card
        if card is not None:
            assess_removal_card(card, self.ops.limit())
        if stop:
            if card is not None:
                stop['reversal'] = removal_reversal(card)
            return stop
        profile, mods = self.setup
        self.expected = profile, [row for row in mods if row[0] != self.mod]
        out = dict(applied=False, mod=self.mod, path=card['path'], card=card,
                   archiveKept=True, archiveRecycled=False, setupBefore=dict(profile=profile, mods=mods),
                   pluginsBefore=self.plugins, removalComplete=False, undo=None,
                   reversal=removal_reversal(card))
        try:
            # Native removeRows cancels the pending writer and reloads modlist.txt.
            self.phase = 'preserve'
            self._refresh(before=True)
            self.phase = 'native-remove'
            out['nativeRemoval'] = self.ops.run_main(self._remove)
            self.phase = 'refresh'
            self._refresh(before=False)
            self.phase = 'readback'
            self.ops.run_main(lambda: self._readback(out))
        except Exception as exc:
            receipt = getattr(exc, 'receipt', None)
            if receipt is not None:
                out['nativeRemoval'] = receipt
            error = (i18n.t('err.nativeRemove', reason=exc.code)
                     if isinstance(exc, nativeui.NativeRemovalError) else str(exc))
            out.update(applied=False, failed=True, partial=self.preservation_started,
                       preservationStarted=self.preservation_started, reason='removal',
                       phase=self.phase, error=error, reconciliationRequired=True)
        if out['removalComplete']:
            if out['archiveRecycled']:
                out['reversal'] = removal_reversal(card, archive_kept=False)
            out['undo'] = out['reversal']['nativeReinstall']
        return out
