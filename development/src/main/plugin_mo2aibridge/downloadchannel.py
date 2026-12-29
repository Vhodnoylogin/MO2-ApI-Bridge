"""Local notification for Launch Queue. No files, subprocesses or queue database."""
import ctypes
import json
import mmap
import os
import struct
import time
import zlib
from ctypes import wintypes

SCHEMA = 'mo2-download-state/1'
PAGE = 2048


def ticks():
    if os.name != 'nt':
        return int(time.monotonic() * 1000)
    return _kernel.GetTickCount64()


if os.name == 'nt':
    _kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    _kernel.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    _kernel.GetTickCount64.restype = ctypes.c_ulonglong
    _kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel.CreateEventW.restype = wintypes.HANDLE
    _kernel.SetEvent.argtypes = [wintypes.HANDLE]
    _kernel.CloseHandle.argtypes = [wintypes.HANDLE]


class Publisher:
    """One volatile snapshot per process lifetime and a wake-up hint, never a grant."""

    def __init__(self):
        pid = os.getpid()
        times = [wintypes.FILETIME() for _ in range(4)]
        if not _kernel.GetProcessTimes(_kernel.GetCurrentProcess(), *times):
            raise ctypes.WinError(ctypes.get_last_error())
        self.birth = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        self.name = f'Local\\MO2Bridge.Downloads.1.{pid}.{self.birth}'
        self.view = mmap.mmap(-1, PAGE, tagname=self.name, access=mmap.ACCESS_WRITE)
        self.changed = None

    def _wake(self):
        if self.changed:
            _kernel.SetEvent(self.changed)
            _kernel.CloseHandle(self.changed)
            self.changed = None

    def send(self, status, changed):
        # A reader racing this copy must reject a torn frame. The checksum only
        # detects incomplete copies. Queue ownership is checked separately.
        raw = json.dumps(status, separators=(',', ':')).encode('ascii')
        if len(raw) > PAGE - 8:
            raise ValueError('Download status too long')
        # A manual-reset event belongs to one observation. Install the next
        # event before publishing its frame, then wake ALL previous readers.
        # A heartbeat neither consumes a signal nor changes the subscription.
        successor = None
        if changed or not self.changed:
            name = f"{self.name}.{status['serverBootId']}.{status['seq']}.changed"
            successor = _kernel.CreateEventW(None, True, False, name)
            if not successor:
                raise ctypes.WinError(ctypes.get_last_error())
        try:
            self.view[:8] = b'\0' * 8
            self.view[8:8 + len(raw)] = raw
            self.view[:8] = struct.pack('<II', len(raw), zlib.crc32(raw))
        finally:
            if successor:
                self._wake()
                self.changed = successor

    def close(self):
        self.view[:8] = b'\0' * 8
        self._wake()
        self.view.close()
