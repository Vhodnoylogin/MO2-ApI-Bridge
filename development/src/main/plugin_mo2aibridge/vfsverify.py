# -*- coding: utf-8 -*-
"""Collect MO2 VFS mappings and verify bounded loose-file observations."""
from collections import defaultdict
import hashlib
import os
import stat
import time

from . import i18n
from .archives import archive_member


if os.name == 'nt':
    import ctypes
    from ctypes import wintypes
    import msvcrt

    _kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    _create_file = _kernel.CreateFileW
    _create_file.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                             wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    _create_file.restype = wintypes.HANDLE
    _close_handle = _kernel.CloseHandle
    _close_handle.argtypes = (wintypes.HANDLE,)
    _close_handle.restype = wintypes.BOOL
    _invalid_handle = wintypes.HANDLE(-1).value


def _open_shared_read(path):
    if os.name != 'nt':
        return open(path, 'rb', buffering=0)
    # GENERIC_READ, share read/write/delete, OPEN_EXISTING, FILE_FLAG_SEQUENTIAL_SCAN.
    # In particular, permit MO2 to rename a file while the hash holds a handle.
    handle = _create_file(os.fspath(path), 0x80000000, 7, None, 3, 0x08000000, None)
    if handle == _invalid_handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        _close_handle(handle)
        raise
    try:
        return os.fdopen(descriptor, 'rb', buffering=0)
    except BaseException:
        os.close(descriptor)
        raise


def requested_paths(body, limit):
    if not limit:
        raise ValueError(i18n.t('err.vfsVerifyDisabled'))
    values = body.get('paths') if isinstance(body, dict) else None
    if not isinstance(values, list) or not 1 <= len(values) <= limit:
        raise ValueError(i18n.t('err.vfsVerifyPaths', limit=limit))
    paths = []
    for index, value in enumerate(values):
        try:
            path = archive_member(value)
            if len(path.encode('utf-8')) > 1024:
                raise ValueError()
        except ValueError:
            raise ValueError(i18n.t('err.vfsVerifyPath', index=index)) from None
        paths.append(path)
    return paths


class PathBatch:
    """Validate once, sample each distinct path once per pass, then restore caller order."""
    def __init__(self, body, limit):
        self.paths = requested_paths(body, limit)
        self.distinct = tuple(dict.fromkeys(self.paths))

    def origins(self, organizer):
        return {path: origin_row(organizer, path) for path in self.distinct}

    def lookup(self, organizer):
        return native_rows(organizer, self.distinct)

    def result(self, rows, **fields):
        return dict(count=len(self.paths), files=[rows[path] for path in self.paths], **fields)


def providers(organizer, path):
    """MO2 supplies the winner first. A failed native call is never an empty list."""
    return list(organizer.getFileOrigins(path))


def origin_row(organizer, path):
    try:
        origins = providers(organizer, path)
    except Exception:
        return dict(path=path, status='native-unavailable', origins=None, winner=None)
    return dict(path=path, status='found' if origins else 'not-found',
                origins=origins, winner=origins[0] if origins else None)


def identity_allowed(found, exact, readable):
    """Native identity checks: 1 only when every flag is exactly 1, else 0."""
    if found == 1 and exact == 1 and readable == 1:
        return 1
    return 0


def disk_path(path):
    """Use extended Windows paths for IO only. Keep MO2's own names in API replies."""
    if os.name != 'nt':
        return path
    # A walk may encounter long children even when its root is short. The
    # embedded interpreter inherits MAX_PATH from the manager's manifest.
    value = os.path.normpath(path)
    if value.startswith(('\\\\?\\', '\\\\.\\')):
        return value
    if value.startswith('\\\\'):
        return '\\\\?\\UNC\\' + value[2:]
    if value[1:3] == ':\\':
        return '\\\\?\\' + value
    return path


def loose_member(root, path):
    """Stat a validated relative path. An inaccessible mod root is not an empty mod."""
    if not root or not os.path.isabs(root):
        return None
    try:
        root = disk_path(root)
        entry = os.lstat(root)
        for part in path.split('/'):
            if not stat.S_ISDIR(entry.st_mode) or redirected(entry):
                return None
            root = os.path.join(root, part)
            try:
                entry = os.lstat(root)
            except FileNotFoundError:
                return False
        return None if redirected(entry) else stat.S_ISREG(entry.st_mode)
    except (OSError, ValueError):
        return None


def redirected(entry):
    return (stat.S_ISLNK(entry.st_mode) or
            getattr(entry, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def path_observation(path, name, origins, member, reason=None):
    """Absence is known. A changed snapshot invalidates both independent channels."""
    if reason:
        origins = member = None
    known = origins is not None and member is not None
    return {'path': path, 'status': reason or ('ok' if known else 'unknown'),
            'looseMember': member, 'origins': origins,
            'provider': name in origins if origins is not None else None,
            'winner': origins[0] if origins else None}


def file_row(path, status):
    return {'path': path, 'status': status, 'winner': None, 'origins': None,
            'real': None, 'archive': None, 'sha256': None}


def native_rows(organizer, paths):
    """Run on Qt. Use the same winners and resolution as /origins and /resolve."""
    rows, directories = {}, defaultdict(list)
    for path in paths:
        row = rows[path] = origin_row(organizer, path)
        origins = row['origins']
        row.update(status='native-unavailable', real=None, archive=None, sha256=None)
        if origins is None:
            continue
        try:
            real = organizer.resolvePath(path)
        except Exception:
            continue
        if not origins and not real:
            row['status'] = 'not-found'
        elif (origins and real and os.path.isabs(real)
                    and (os.name != 'nt' or os.path.splitdrive(real)[0])):
            directories[path.rpartition('/')[0] or '.'].append((row, real))
    # resolvePath can return a synthetic path for an archive member. Check the
    # archive flag before opening anything, even if a loose lookalike exists.
    # In MO2, both APIs return the same FileEntry::getFullPath() string, and
    # findFileInfos('.') explicitly enumerates the virtual Data root.
    for directory, entries in directories.items():
        wanted = {real for _, real in entries}
        matches = {}
        try:
            for info in organizer.findFileInfos(
                    directory, lambda item: item.filePath in wanted):
                key = info.filePath
                if key in wanted:
                    matches[key] = None if key in matches else (list(info.origins), info.archive)
        except Exception:
            continue
        for row, real in entries:
            match = matches.get(real)
            if match is None or match[0] != row['origins'] or not isinstance(match[1], str):
                continue
            archive = match[1]
            if archive:
                row.update(status='archive-member', archive=archive)
            else:
                row.update(status='loose-file', real=real)
    return rows


def file_stamp(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _hash_file(path, budget, deadline, capture=None):
    """Read at most the observed size, and retain only an unchanged file handle."""
    read = 0
    try:
        path = disk_path(path)
        observed = os.stat(path)
        if not stat.S_ISREG(observed.st_mode):
            return 'not-regular-file', None, None, read
        size = observed.st_size
        if size > budget:
            return 'byte-limit', None, None, read
        stamp = file_stamp(observed)
        digest = hashlib.sha256()
        with _open_shared_read(path) as stream:
            opened = file_stamp(os.fstat(stream.fileno()))
            # Windows path-stat and handle-stat can report different ctime values.
            # Compare ctime only within the same stat method.
            if opened[:-1] != stamp[:-1]:
                return 'file-changed', None, None, read
            while read < size:
                if time.monotonic() >= deadline:
                    return 'time-limit', None, None, read
                chunk = stream.read(min(1024 * 1024, size - read))
                if not chunk:
                    return 'file-changed', None, None, read
                digest.update(chunk)
                if capture is not None:
                    capture.extend(chunk)
                read += len(chunk)
            if file_stamp(os.fstat(stream.fileno())) != opened:
                return 'file-changed', None, None, read
    except FileNotFoundError:
        return 'file-missing', None, None, read
    except OSError:
        return 'file-unreadable', None, None, read
    if time.monotonic() >= deadline:
        return 'time-limit', None, None, read
    return 'verified', digest.hexdigest(), stamp, read


def hash_rows(native, budget, seconds, capture=None):
    """Hash distinct loose physical paths off Qt, within a shared budget."""
    if capture is not None and (capture or len(native) != 1):
        raise ValueError('Content capture requires one path and an empty buffer')
    rows, observed = {}, {}
    deadline = time.monotonic() + seconds
    for path, mapping in native.items():
        row = rows[path] = dict(mapping)
        if row['status'] != 'loose-file':
            continue
        real = row['real']
        if real not in observed:
            if time.monotonic() >= deadline:
                observed[real] = 'time-limit', None, None, 0
            else:
                observed[real] = _hash_file(real, budget, deadline, capture)
                budget -= observed[real][3]
        row['status'], row['sha256'], _, _ = observed[real]
    return rows, {key: state[2] for key, state in observed.items() if state[2] is not None}


def recheck_files(rows, stamps):
    """Invalidate earlier hashes when the corresponding path now refers to a different file."""
    same = {}
    for row in rows.values():
        if row['status'] != 'verified':
            continue
        real = row['real']
        if real not in same:
            try:
                same[real] = file_stamp(os.stat(disk_path(real))) == stamps[real]
            except OSError:
                same[real] = False
        if not same[real]:
            row.update(status='file-changed', sha256=None)
