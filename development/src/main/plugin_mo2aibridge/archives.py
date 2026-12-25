# -*- coding: utf-8 -*-
"""Archive paths/plans are pure; ArchiveExtractor owns 7-Zip and scratch resources.

Nothing in this module imports mobase, Qt, HTTP or the organizer. Extraction returns
an owned scratch directory to the caller only after success; all failure paths clean
up resources allocated here.
"""
import json
import os
import shutil
import subprocess
import tempfile

from . import i18n
from .base import file_sha256, path_key, valid_component


_FOMOD_CONTROL_FILES = frozenset({'moduleconfig.xml', 'info.xml', 'script.cs'})
CONFIG_LIMIT = 2_000_000


def is_config(path):
    return ('/' + path.lower()).endswith('/fomod/moduleconfig.xml')


class SelectionError(ValueError):
    """A localized mapping refusal with bounded, path-free diagnostic fields."""

    def __init__(self, reason, index=None):
        self.reason, self.index = reason, index
        super().__init__(i18n.t('err.installFiles'))


def selection_mappings(values):
    """One canonical selected-install contract for preflight and native callbacks.

    A source may be reused; destinations must be distinct regular-file paths.
    Reject file/directory collisions and MO2/installer metadata before any writes.
    """
    if not isinstance(values, list) or not values:
        raise SelectionError('invalid-files')
    result, destinations = [], set()
    for index, value in enumerate(values):
        if not isinstance(value, dict) or set(value) != {'source', 'destination'}:
            raise SelectionError('invalid-mapping', index)
        try:
            source = archive_member(value['source'])
        except ValueError:
            raise SelectionError('unsafe-source', index) from None
        try:
            destination = archive_member(value['destination'])
        except ValueError:
            raise SelectionError('unsafe-destination', index) from None
        source_parts = source.casefold().split('/')
        key = destination.casefold()
        parts = key.split('/')
        # FOMOD is also a legitimate author asset directory. Refuse its known
        # installer controls, not explicitly selected runtime payload beneath it.
        if ('meta.ini' in source_parts or source_parts[-1] == 'fomod'
                or ('fomod' in source_parts[:-1]
                    and source_parts[-1] in _FOMOD_CONTROL_FILES)):
            raise SelectionError('metadata-source', index)
        if 'meta.ini' in parts or 'fomod' in parts:
            raise SelectionError('metadata-destination', index)
        if parts[0] == 'ini tweaks':
            raise SelectionError('ini-tweaks-destination', index)
        if key in destinations:
            raise SelectionError('duplicate-destination', index)
        destinations.add(key)
        result.append({'source': source, 'destination': destination})
    for index, row in enumerate(result):
        parts = row['destination'].casefold().split('/')
        if any('/'.join(parts[:end]) in destinations for end in range(1, len(parts))):
            raise SelectionError('destination-file-directory-collision', index)
    return result


def selected_members(members, sources):
    """Resolve explicit selections and FOMOD instructions once, without IO."""
    selected = set()
    for source in sources:
        key = archive_member(source).lower()
        if key not in members:
            raise ValueError(i18n.t('err.noPathInArchive', path=source))
        selected.add(members[key])
    selected.update(path for path in members.values() if is_config(path))
    return sorted(selected)


def walk_error(error):
    raise error


def relative_files(root, on_error=walk_error, *, payload=False):
    """One walk in native order. Audits fail on errors, inventory can report partial reads."""
    for dp, _, names in os.walk(root, onerror=on_error):
        rel = os.path.relpath(dp, root)
        prefix = '' if rel == '.' else os.path.join(rel, '')
        if payload and not prefix:
            names = (n for n in names if n.lower() != 'meta.ini')
        for name in names:
            yield prefix + name


def tree_files(root):
    """Case-insensitive inventory, including metadata, for exact payload checks."""
    return {path.lower() for path in relative_files(root)}


def archive_path(body):
    path = body.get('archive')
    if not isinstance(path, str) or not os.path.isfile(path):
        raise ValueError(i18n.t('err.noArchive', archive=path))
    return path


def valid_digest(value):
    return (isinstance(value, str) and len(value) == 64
            and all(c in '0123456789abcdefABCDEF' for c in value))


def copy_selection(selection):
    if not isinstance(selection, dict):
        raise ValueError(i18n.t('err.installSelection'))
    return json.loads(json.dumps(selection, ensure_ascii=False, allow_nan=False))


def checked_archive(body, *, discover=False):
    """The initial read may discover the digest. Later steps must provide it."""
    archive = os.path.realpath(archive_path(body))
    if discover and 'archiveSha256' not in body:
        return archive, file_sha256(archive)
    expected = body.get('archiveSha256')
    if not valid_digest(expected) or file_sha256(archive) != expected.lower():
        raise ValueError(i18n.t('err.archiveHash'))
    return archive, expected.lower()


def in_downloads(archive, root):
    """Only direct children of this instance's Downloads can be installed or recycled."""
    if not root or not os.path.isabs(root) or not archive or not os.path.isabs(archive):
        return False
    return os.path.normcase(os.path.dirname(os.path.realpath(archive))) == path_key(root)


def archive_member(value):
    """A portable, unambiguous relative Windows filename, never an ADS or alias."""
    if not isinstance(value, str) or not value or '\x00' in value:
        raise ValueError(i18n.t('err.installFiles'))
    parts = value.replace('\\', '/').split('/')
    if not all(map(valid_component, parts)):
        raise ValueError(i18n.t('err.installFiles'))
    return '/'.join(parts)


def archive_files(listing, *, rar=False, inspect_configs=False):
    """Validate a 7-Zip technical listing without trimming empty field values.

    A final directory may end in ``Block = ``. Whitespace is part of the field
    delimiter, so stripping the output changes a valid record into malformed input.
    Only empty lines delimit records; LF and CRLF retain exactly the same values.
    """
    members, seen, fields = {}, set(), {}
    for line in listing.splitlines() + ['']:
        if line:
            key, sep, value = line.partition(' = ')
            if not sep or not key or key in fields:
                raise ValueError(i18n.t('err.installFiles'))
            fields[key] = value
            continue
        if not fields:
            continue
        directory = fields.get('Folder') == '+' or fields.get('Attributes', '').startswith('D')
        path = fields.get('Path')
        if directory and isinstance(path, str):
            path = path.rstrip('/\\')
        path = archive_member(path)
        key = path.lower()
        if key in seen:
            raise ValueError(i18n.t('err.installFiles'))
        if (any(fields.get(name) == '+' for name in
                ('Encrypted', 'Split Before', 'Split After', 'Alternate Stream'))
                or (rar and fields.get('Volume Index', '') != '')
                or any(fields.get(name, '') for name in
                       ('Symbolic Link', 'Hard Link', 'Copy Link'))):
            # The receipt pins one original archive and independent regular files.
            # Never silently consume another volume or materialize link/ADS entries.
            raise ValueError(i18n.t('err.archiveUnsupported'))
        seen.add(key)
        if not directory:
            if inspect_configs and is_config(key):
                size = fields.get('Size', '')
                if not size.isdecimal() or int(size) > CONFIG_LIMIT:
                    raise ValueError('Missing or excessive ModuleConfig size')
            members[key] = path
        fields = {}
    return members


def archive_listing(listing, *, inspect_configs=False):
    """Read archive properties as well as members; RAR4 omits member volume IDs."""
    listing = listing.replace('\r\n', '\n')
    marker = '\n----------\nPath = '
    preamble, separator, members = listing.partition(marker)
    _banner, properties_start, properties = preamble.partition('\n--\n')
    if not separator or not properties_start or marker in members:
        raise ValueError(i18n.t('err.installFiles'))
    members = 'Path = ' + members
    fields = {}
    for line in properties.splitlines():
        key, sep, value = line.partition(' = ')
        # Other properties (notably archive comments) can contain multiline text.
        # Never let a comment override an observed security property.
        if key not in ('Type', 'Multivolume', 'Volumes', 'Encrypted'):
            continue
        if not sep or key in fields:
            raise ValueError(i18n.t('err.installFiles'))
        fields[key] = value
    if ((fields.get('Type') in ('Rar', 'Rar5') and fields.get('Multivolume') != '-')
            or fields.get('Multivolume') == '+' or fields.get('Volumes', '1') != '1'
            or fields.get('Encrypted') == '+'):
        raise ValueError(i18n.t('err.archiveUnsupported'))
    return archive_files(members, rar=fields.get('Type') in ('Rar', 'Rar5'),
                         inspect_configs=inspect_configs)


class ArchiveExtractor:
    """The process/resource boundary; the installer owns a successful result only."""

    def __init__(self, cfg):
        self.cfg = cfg

    def _tool(self):
        seven = self.cfg.seven_zip()
        if not seven:
            raise RuntimeError(i18n.t('err.no7z'))
        return seven

    def _run(self, arguments):
        return subprocess.run(arguments, capture_output=True, text=True,
                              encoding='utf-8', errors='replace', stdin=subprocess.DEVNULL,
                              timeout=self.cfg.timeout('unpack'))

    def _members(self, seven, archive, *, inspect_configs=False):
        result = self._run([seven, 'l', '-slt', '-sccUTF-8', '--', archive])
        if result.returncode != 0:
            raise RuntimeError(i18n.t('err.nativeInstall', reason='archive-listing-failed'))
        return archive_listing(result.stdout, inspect_configs=inspect_configs)

    def _extract(self, seven, archive, selected):
        scratch, listing = None, None
        try:
            prefix = self.cfg.get('unpackDirName') + '-'
            scratch = tempfile.mkdtemp(prefix=prefix)
            arguments = [seven, 'x', '-spd', '-scsUTF-8', '-sccUTF-8',
                         '-o' + scratch, '-y']
            descriptor, listing = tempfile.mkstemp(prefix=prefix, suffix='.txt')
            with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as output:
                output.writelines('"' + path + '"\n' for path in selected)
            arguments.append('-i@' + listing)
            result = self._run(arguments + ['--', archive])
            if result.returncode != 0:
                tail = int(self.cfg.get('unpackErrorTail') or 300)
                raise RuntimeError(i18n.t('err.unpack', detail=(result.stdout or result.stderr)[-tail:]))
            if tree_files(scratch) != {
                    path.replace('/', os.sep).lower() for path in selected}:
                raise RuntimeError(i18n.t('err.nativeInstall', reason='selected-extraction-inventory'))
            # Remove the list before transferring scratch ownership to the caller.
            os.remove(listing)
            listing = None
            return scratch
        except BaseException:
            if scratch:
                shutil.rmtree(scratch, ignore_errors=True)
            raise
        finally:
            if listing and os.path.isfile(listing):
                os.remove(listing)

    def members(self, archive):
        return self._members(self._tool(), archive, inspect_configs=True)

    def extract_members(self, archive, paths):
        return self._extract(self._tool(), archive, paths)

    def unpack_selected(self, archive, sources):
        seven = self._tool()
        selected = selected_members(self._members(seven, archive), sources)
        return self._extract(seven, archive, selected)
