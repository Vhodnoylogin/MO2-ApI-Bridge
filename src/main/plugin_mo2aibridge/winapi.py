# -*- coding: utf-8 -*-
"""The operating-system layer: windows and buttons.

Below every other layer. It knows nothing of MO2 or of HTTP - only of Windows. So it can be
exercised on its own, with neither the manager nor the server running.
"""
import ctypes
import os
from typing import NamedTuple

from . import i18n

# The load is wrapped deliberately. A WinDLL at module level brings the whole import down,
# and the entire plugin with it - meaning two window routes would take the other twenty-two
# along. Here the failure stays local: windows are unavailable, everything else works.
try:
    from ctypes import wintypes
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    shell32 = ctypes.WinDLL('shell32', use_last_error=True)
    advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)
except Exception:
    wintypes = None
    user32 = None
    kernel32 = None
    shell32 = None
    advapi32 = None

WM_CLOSE = 0x0010
BM_CLICK = 0x00F5
TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE = ctypes.c_void_p(-1).value
ERROR_NO_MORE_FILES = 18


def available():
    return user32 is not None


def _require():
    if user32 is None:
        raise RuntimeError(i18n.t('err.windowsOnly'))


def window_text(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ''
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def class_name(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def children(hwnd):
    out = []

    def cb(h, _):
        out.append({'hwnd': int(h), 'class': class_name(h), 'text': window_text(h)})
        return True
    user32.EnumChildWindows(hwnd, WNDENUMPROC(cb), 0)
    return out


def window_pid(hwnd):
    """Current owner of a window; callers separately validate process identity."""
    _require()
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def windows_of(pid):
    """A process's top-level windows together with the captions of their buttons.

    Qt windows are marked separately. Qt draws its widgets itself and has no native child
    windows, so an empty button list there means "cannot see", not "there are none" - a
    material difference: such a window says nothing about whether there is anything to press.
    """
    _require()
    found = []

    def cb(hwnd, _):
        wpid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value == pid:
            kids = children(hwnd)
            btns = [k for k in kids if k['class'].lower().startswith('button') and k['text']]
            cn = class_name(hwnd)
            rec = {'hwnd': int(hwnd), 'title': window_text(hwnd), 'class': cn,
                   'visible': bool(user32.IsWindowVisible(hwnd)),
                   'children': len(kids), 'buttons': btns}
            if not kids and cn.startswith('Qt'):
                rec['qtWindow'] = True
            found.append(rec)
        return True
    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def main_window(pid):
    """A process's main visible window, without reading its title.

    Materially different from windows_of: GetWindowTextW is never called here. It sends
    WM_GETTEXT to the window and waits for ITS thread to answer, so it hangs when that thread
    is busy. For our own process that is a deadlock: the server thread waits on the UI
    thread, which at that very moment is not dispatching anything.

    GetClassNameW, IsWindowVisible and IsWindowEnabled read the window structure and wait for
    nobody.
    """
    _require()
    found = []

    def visit(hwnd, _l):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            if class_name(hwnd).startswith('Qt'):
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(WNDENUMPROC(visit), 0)
    return found[0] if found else 0


def is_enabled(hwnd):
    """Does the window accept input. A disabled top-level window means a modal sits over it.

    This is how MO2's own lock becomes visible: while it waits for a launched program its
    window is disabled. Qt draws its widgets inside a single HWND, but being enabled is a
    property of the window itself, and unlike the buttons it can be read from outside.
    """
    _require()
    return bool(user32.IsWindowEnabled(hwnd))


def is_window(hwnd):
    _require()
    return bool(user32.IsWindow(hwnd))


def close(hwnd, before_post=None):
    if before_post is not None:
        before_post(hwnd)
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def click_by_caption(hwnd, caption, before_post=None):
    """Press a button by its caption. Returns the caption pressed, or None.

    By text only and never by coordinates or order: in generator dialogs such as DynDOLOD the
    option buttons sit side by side, and a miss silently ruins the result.
    """
    want = (caption or '').strip().lower()
    if not want:
        return None
    for k in children(hwnd):
        if k['class'].lower().startswith('button') and \
                k['text'].replace('&', '').strip().lower() == want:
            if before_post is not None:
                before_post(k['hwnd'])
            user32.PostMessageW(k['hwnd'], BM_CLICK, 0, 0)
            return k['text']
    return None


# ---------------------------------------------------------------- call signatures
if wintypes is not None:
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [('hwnd', wintypes.HWND),
                    ('wFunc', wintypes.UINT),
                    ('pFrom', wintypes.LPCWSTR),
                    ('pTo', wintypes.LPCWSTR),
                    ('fFlags', ctypes.c_uint16),
                    ('fAnyOperationsAborted', wintypes.BOOL),
                    ('hNameMappings', ctypes.c_void_p),
                    ('lpszProgressTitle', wintypes.LPCWSTR)]

    def _declare():
        """Declare what the arguments and results actually are.

        The ctypes default is a 32-bit int for everything, while a handle on x64 is eight
        bytes. As long as the high bytes are zero this goes unpunished; when they are not, a
        truncated value is handed to another process. Declaring is cheaper than working that
        out later.
        """
        H, D, B, I = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.c_int
        HWND, LP = wintypes.HWND, wintypes.LPARAM
        for lib, name, args, ret in (
                (user32, 'GetWindowTextLengthW', (HWND,), I),
                (user32, 'GetWindowTextW', (HWND, wintypes.LPWSTR, I), I),
                (user32, 'GetClassNameW', (HWND, wintypes.LPWSTR, I), I),
                (user32, 'EnumWindows', (WNDENUMPROC, LP), B),
                (user32, 'EnumChildWindows', (HWND, WNDENUMPROC, LP), B),
                (user32, 'GetWindowThreadProcessId', (HWND, ctypes.POINTER(D)), D),
                (user32, 'IsWindowVisible', (HWND,), B),
                (user32, 'IsWindowEnabled', (HWND,), B),
                (user32, 'IsWindow', (HWND,), B),
                (user32, 'PostMessageW', (HWND, wintypes.UINT, wintypes.WPARAM, LP), B),
                (kernel32, 'CreateToolhelp32Snapshot', (D, D), H),
                (kernel32, 'Process32FirstW', (H, ctypes.c_void_p), B),
                (kernel32, 'Process32NextW', (H, ctypes.c_void_p), B),
                (kernel32, 'CloseHandle', (H,), B),
                (kernel32, 'CreateFileW', (wintypes.LPCWSTR, D, D, ctypes.c_void_p,
                                          D, D, H), H),
                (kernel32, 'GetCurrentProcess', (), H),
                (kernel32, 'DuplicateHandle', (H, H, H, ctypes.POINTER(H), D, B, D), B),
                (kernel32, 'WaitForSingleObject', (H, D), D),
                (kernel32, 'GetExitCodeProcess', (H, ctypes.POINTER(D)), B),
                (kernel32, 'GetProcessId', (H,), D),
                (kernel32, 'OpenProcess', (D, B, D), H),
                (kernel32, 'GetProcessTimes', (H, ctypes.c_void_p, ctypes.c_void_p,
                                             ctypes.c_void_p, ctypes.c_void_p), B),
                (kernel32, 'QueryFullProcessImageNameW', (H, D, wintypes.LPWSTR,
                                                         ctypes.POINTER(D)), B),
                (shell32, 'SHFileOperationW', (ctypes.c_void_p,), I),
                (advapi32, 'CredReadW', (wintypes.LPCWSTR, D, D, ctypes.c_void_p), B),
                (advapi32, 'CredFree', (ctypes.c_void_p,), None)):
            fn = getattr(lib, name)
            fn.argtypes = list(args)
            fn.restype = ret

    _declare()


def check_file_replaceable(path):
    """Probe existing-file write/delete access without changing bytes or timestamps.

    Native MO2 SafeWriteFile uses a Shell deletion before renaming its draft.
    A known sharing/access failure must be refused before entering that UI path.
    The handle is closed immediately: this is not a reservation and another
    writer may still win the race after the check.
    """
    if kernel32 is None:
        if os.name == 'nt':
            raise OSError(i18n.t('err.fileReplaceProbe'))
        descriptor = os.open(path, os.O_RDWR)
        os.close(descriptor)
        return
    handle = kernel32.CreateFileW(os.fspath(path), 0x40000000 | 0x00010000,
                                  1 | 2 | 4, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    kernel32.CloseHandle(handle)


# ---------------------------------------------------------------- processes
if wintypes is not None:
    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD),
                    ('cntUsage', wintypes.DWORD),
                    ('th32ProcessID', wintypes.DWORD),
                    ('th32DefaultHeapID', ctypes.POINTER(ctypes.c_ulong)),
                    ('th32ModuleID', wintypes.DWORD),
                    ('cntThreads', wintypes.DWORD),
                    ('th32ParentProcessID', wintypes.DWORD),
                    ('pcPriClassBase', ctypes.c_long),
                    ('dwFlags', wintypes.DWORD),
                    ('szExeFile', ctypes.c_wchar * 260)]


WAIT_TIMEOUT = 0x00000102
INFINITE = 0xFFFFFFFF
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000


def valid_process_handle(handle):
    # MO2's Python binding exposes INVALID_HANDLE_VALUE as an unsigned integer.
    # Both forms of -1 become the current-process pseudo-handle in Win32 calls.
    return bool(handle and int(handle) not in (-1, INVALID_HANDLE))


def process_id(handle):
    """A process id from its handle. 0 when it cannot be determined.

    GetProcessId lives in kernel32, not in user32 - calling it through user32 silently came
    back as zero, and /run reported pid 0 the whole way along.
    """
    if kernel32 is None or not valid_process_handle(handle):
        return 0
    try:
        return int(kernel32.GetProcessId(wintypes.HANDLE(int(handle))))
    except Exception:
        return 0


def duplicate_process_handle(handle):
    """Own a copy; MO2 may close the borrowed handle after startApplication returns."""
    if kernel32 is None or not valid_process_handle(handle):
        return None
    current = kernel32.GetCurrentProcess()
    target = wintypes.HANDLE()
    if not kernel32.DuplicateHandle(current, wintypes.HANDLE(int(handle)), current,
                                    ctypes.byref(target), 0, False, 2):
        return None
    return int(target.value)


def close_process_handle(handle):
    if kernel32 is not None and valid_process_handle(handle):
        kernel32.CloseHandle(wintypes.HANDLE(int(handle)))


def process_running(handle):
    """True/False after a zero-time wait, or None when the handle cannot be waited."""
    if kernel32 is None or not valid_process_handle(handle):
        return None
    result = kernel32.WaitForSingleObject(wintypes.HANDLE(int(handle)), 0)
    return True if result == WAIT_TIMEOUT else False if result == 0 else None


def process_identity(handle, known_path=None):
    """Read identity from the original handle, which cannot be reused as another PID."""
    if kernel32 is None or not valid_process_handle(handle):
        return None
    h = wintypes.HANDLE(int(handle))
    # GetProcessTimes only defines the exit timestamp once the process has exited.
    exited = process_running(handle) is False
    times = [wintypes.FILETIME() for _ in range(4)]
    if not kernel32.GetProcessTimes(h, *(ctypes.byref(t) for t in times)):
        return None
    stamp = lambda t: (int(t.dwHighDateTime) << 32) | int(t.dwLowDateTime)
    size = wintypes.DWORD(32768)
    path = ctypes.create_unicode_buffer(size.value)
    queried = kernel32.QueryFullProcessImageNameW(h, 0, path, ctypes.byref(size))
    pid, creation = process_id(handle), stamp(times[0])
    if not pid or not creation or (not queried and not known_path):
        return None
    return {'pid': pid, 'creationTime': creation, 'exitTime': (stamp(times[1]) or None) if exited else None,
            'path': path.value if queried else known_path}


def _open_process(pid):
    if kernel32 is None:
        return None
    access = PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE
    return kernel32.OpenProcess(access, False, int(pid))


def identity_by_pid(pid):
    handle = _open_process(pid)
    if not handle:
        return None
    try:
        return process_identity(handle)
    finally:
        close_process_handle(handle)


def same_process(first, second):
    return bool(first and second and first['pid'] == second['pid']
                and first['creationTime'] == second['creationTime']
                and first['path'].casefold() == second['path'].casefold())


def identity_alive(identity):
    handle = _open_process(identity['pid'])
    if not handle:
        return False
    try:
        return same_process(identity, process_identity(handle)) and process_running(handle) is True
    finally:
        close_process_handle(handle)


def _process_rows():
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE:
        return {}
    rows = {}
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        more = kernel32.Process32FirstW(snap, ctypes.byref(e))
        while more:
            rows[int(e.th32ProcessID)] = (int(e.th32ParentProcessID), e.szExeFile.casefold())
            more = kernel32.Process32NextW(snap, ctypes.byref(e))
    finally:
        kernel32.CloseHandle(snap)
    return rows


def _candidate_pids(rows, anchors, names):
    """Potential ancestor paths for the requested images only."""
    candidates = set()
    for pid, (_, name) in rows.items():
        if pid in anchors or name not in names:
            continue
        chain = set()
        while pid in rows and pid not in anchors and pid not in chain:
            chain.add(pid)
            pid = rows[pid][0]
        if pid in anchors:
            candidates.update(chain)
    return candidates


def _verified_descendants(rows, anchors, candidates):
    """Walk only edges present in a snapshot taken while both endpoints are pinned."""
    ancestry, found = dict(anchors), {}
    while True:
        added = False
        for pid, child in candidates.items():
            ppid, name = rows.get(pid, (None, ''))
            if pid in ancestry or ppid not in ancestry or not child:
                continue
            prior = ancestry[ppid]
            if (child['pid'] != pid or child['creationTime'] < prior['creationTime']
                    or (prior['exitTime'] and child['creationTime'] > prior['exitTime'])
                    or os.path.basename(child['path']).casefold() != name):
                continue
            ancestry[pid] = child
            found[pid] = dict(child, parentPid=ppid, evidence='parentChain')
            added = True
        if not added:
            return found


def open_process_descendants(parents, names, limit=None, include=None):
    """Return (owned handle, identity) pairs descended from pinned process handles.

    The first snapshot discovers candidates. Recheck their edges in a second
    snapshot after opening handles; a PID may have been recycled before OpenProcess.
    Neither endpoint's PID can be recycled while its verified handle is held. A
    vanished intermediate leaves the relationship unverified.
    """
    if kernel32 is None or not parents or not names or (limit is not None and limit <= 0):
        return []
    names = {name.casefold() for name in names}
    anchors = {}
    for handle, expected in parents:
        current = process_identity(handle, expected['path'])
        if same_process(expected, current):
            anchors[current['pid']] = current
    if not anchors:
        return []
    handles = {}
    try:
        for pid in sorted(_candidate_pids(_process_rows(), anchors, names)):
            handle = _open_process(pid)
            if handle:
                handles[pid] = handle
        if not handles:
            return []
        rows = _process_rows()
        candidates = {pid: process_identity(handle) for pid, handle in handles.items()}
        verified = _verified_descendants(rows, anchors, candidates)
        found = [(pid, identity) for pid, identity in verified.items()
                 if rows[pid][1] in names and (include is None or include(identity['path']))]
        return [(handles.pop(pid), identity) for pid, identity in found[:limit]]
    finally:
        for handle in handles.values():
            close_process_handle(handle)


def game_descendants(parent, game_exe):
    """Read-only compatibility view of causal game descendants without retaining handles."""
    if not parent or not game_exe:
        return []
    root_handle = _open_process(parent['pid'])
    if not root_handle:
        return []
    found = []
    try:
        found = open_process_descendants([(root_handle, parent)], {game_exe})
        return [dict(identity, role='game') for _, identity in found]
    finally:
        close_process_handle(root_handle)
        for handle, _ in found:
            close_process_handle(handle)


def wait_process(handle, timeout_sec=None):
    """Wait for a process to end, by handle. The exit code, or None once the time is up.

    We wait here rather than through IOrganizer.waitForApplication, deliberately. That call
    goes into C++ and never releases the GIL, so the whole embedded interpreter stops along
    with MO2's main thread: the HTTP server stops accepting even /ping. Observed in practice -
    the bridge went quiet for exactly as long as the tool ran, and came back the second it
    closed.
    """
    if kernel32 is None:
        _require()
    ms = INFINITE if timeout_sec is None else max(0, int(float(timeout_sec) * 1000))
    r = kernel32.WaitForSingleObject(wintypes.HANDLE(int(handle)), wintypes.DWORD(ms))
    if r == WAIT_TIMEOUT:
        return None
    if r != 0:
        raise RuntimeError(i18n.t('err.processWait', code=ctypes.get_last_error()))
    code = wintypes.DWORD()
    if not kernel32.GetExitCodeProcess(wintypes.HANDLE(int(handle)), ctypes.byref(code)):
        raise RuntimeError(i18n.t('err.processWait', code=ctypes.get_last_error()))
    return int(code.value)


FO_DELETE = 0x0003
FOF_ALLOWUNDO = 0x0040
FOF_NOCONFIRMATION = 0x0010
FOF_SILENT = 0x0004
FOF_NOERRORUI = 0x0400


def recycle(path):
    """Send a file to the Recycle Bin. True if it worked.

    To the Bin and not past it: deleting an archive is the one thing the bridge does to a
    file irrevocably, so let the person keep a way to change their mind. The path is
    terminated with a double null - SHFileOperation separates its list of paths with nulls
    and ends it with one more.
    """
    if shell32 is None:
        _require()
    op = SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    op.pFrom = path + chr(0) + chr(0)
    # FOF_NOERRORUI is mandatory: FOF_SILENT only hides the progress window, the error window
    # stays - and pops up modal, without an owner, on Qt's main thread. A file in use (an
    # archive open in 7-Zip, being read by an antivirus, sitting on a dropped network drive)
    # hung the whole of MO2 that way until a button was pressed, and the window could well be
    # behind MO2's own. With this flag the failure comes back as a code, not as a window.
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    return shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not op.fAnyOperationsAborted


class ProcessScan(NamedTuple):
    pids: dict
    complete: bool


def pids_by_exe(names):
    """Matching PIDs and whether the process snapshot was traversed to its end."""
    want = {str(n).lower() for n in names if n}
    if not want:
        return ProcessScan({}, True)
    if kernel32 is None:
        return ProcessScan({}, False)
    found = {}
    try:
        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == INVALID_HANDLE:
            return ProcessScan(found, False)
        try:
            e = PROCESSENTRY32W()
            e.dwSize = ctypes.sizeof(e)
            entry = ctypes.byref(e)
            # TH32CS_SNAPPROCESS includes at least the caller. A failed first
            # read (even ERROR_NO_MORE_FILES) can mean no process information.
            if not kernel32.Process32FirstW(snap, entry):
                return ProcessScan(found, False)
            next_row = kernel32.Process32NextW
            while True:
                if e.szExeFile.lower() in want:
                    found[int(e.th32ProcessID)] = e.szExeFile
                ctypes.set_last_error(0)
                if not next_row(snap, entry):
                    return ProcessScan(found, ctypes.get_last_error() == ERROR_NO_MORE_FILES)
        finally:
            kernel32.CloseHandle(snap)
    except Exception:
        return ProcessScan(found, False)


# ---------------------------------------------------------------- credential store
CRED_TYPE_GENERIC = 1

if wintypes is not None:
    class CREDENTIALW(ctypes.Structure):
        _fields_ = [('Flags', wintypes.DWORD),
                    ('Type', wintypes.DWORD),
                    ('TargetName', wintypes.LPWSTR),
                    ('Comment', wintypes.LPWSTR),
                    ('LastWritten', wintypes.FILETIME),
                    ('CredentialBlobSize', wintypes.DWORD),
                    ('CredentialBlob', ctypes.POINTER(ctypes.c_ubyte)),
                    ('Persist', wintypes.DWORD),
                    ('AttributeCount', wintypes.DWORD),
                    ('Attributes', ctypes.c_void_p),
                    ('TargetAlias', wintypes.LPWSTR),
                    ('UserName', wintypes.LPWSTR)]


def read_generic_credential(target):
    """A secret from the Windows credential store by entry name, or None.

    It reads the entry of the same user the process runs as - that is, exactly what the
    owning program put there. The string returned is never logged anywhere: that is the
    caller's concern, this is a read and nothing else. MO2 stores the key as UTF-16, but
    UTF-8 is accepted just in case.
    """
    if advapi32 is None or not target:
        return None
    pcred = ctypes.c_void_p()
    if not advapi32.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(pcred)):
        return None
    try:
        cred = ctypes.cast(pcred, ctypes.POINTER(CREDENTIALW)).contents
        n = int(cred.CredentialBlobSize)
        raw = bytes(bytearray(cred.CredentialBlob[i] for i in range(n))) if n else b''
    finally:
        advapi32.CredFree(pcred)
    for enc in ('utf-16-le', 'utf-8'):
        try:
            text = raw.decode(enc).strip('\x00').strip()
        except UnicodeDecodeError:
            continue
        if text and all(32 <= ord(ch) < 127 for ch in text):
            return text
    return None
