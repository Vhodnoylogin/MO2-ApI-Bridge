"""Observe activation only for the isolated organizer under test.

No global focus manipulation and no window titles or other applications'
data. Only WinEvent notifications delivered to this process are recorded.
"""
import ctypes as c
from ctypes import wintypes as w
from threading import Thread,Event
from time import sleep
from contextlib import contextmanager


def foreground_process():
    ui = c.WinDLL('user32')
    ui.GetForegroundWindow.restype = w.HWND
    ui.GetWindowThreadProcessId.argtypes = [w.HWND,c.POINTER(w.DWORD)]
    owner = w.DWORD()
    ui.GetWindowThreadProcessId(ui.GetForegroundWindow(),c.byref(owner))
    return owner.value


def background_organizer(pid):
    """Minimize only our active test window. Do not choose the next app."""
    ui = c.WinDLL('user32')
    ui.GetForegroundWindow.restype = w.HWND
    ui.GetWindowThreadProcessId.argtypes = [w.HWND,c.POINTER(w.DWORD)]
    ui.GetClassNameW.argtypes = [w.HWND,w.LPWSTR,c.c_int]
    ui.ShowWindowAsync.argtypes = [w.HWND,c.c_int]
    hwnd = ui.GetForegroundWindow()
    owner = w.DWORD()
    ui.GetWindowThreadProcessId(hwnd,c.byref(owner))
    if owner.value == pid:
        name = c.create_unicode_buffer(160)
        ui.GetClassNameW(hwnd,name,len(name))
        text = c.create_unicode_buffer(512)
        ui.GetWindowTextW.argtypes = [w.HWND,w.LPWSTR,c.c_int]
        ui.GetWindowTextW(hwnd,text,len(text))
        assert 'MainWindow' in name.value or (name.value.startswith('Qt') and 'Mod Organizer' in text.value),name.value
        assert hwnd == ui.GetForegroundWindow()
        assert ui.ShowWindowAsync(hwnd,6)
        sleep(.5)
    for _ in range(40):
        previous = foreground_process()
        if previous not in (0,pid):
            sleep(.15)
            if previous == foreground_process():
                return True
        sleep(.1)
    print('Foreground control', 'none' if foreground_process() == 0 else 'same process',flush=True)
    return False


@contextmanager
def foreground(pid):
    ready, stop = Event(),Event()
    observed, errors = [],[]
    def watch():
        api = c.WinDLL('user32',use_last_error=True)
        cbtype = c.WINFUNCTYPE(None,w.HANDLE,w.DWORD,w.HWND,w.LONG,w.LONG,w.DWORD,w.DWORD)
        api.SetWinEventHook.restype = w.HANDLE
        api.SetWinEventHook.argtypes = [w.DWORD,w.DWORD,w.HMODULE,cbtype,w.DWORD,w.DWORD,w.DWORD]
        api.UnhookWinEvent.argtypes = [w.HANDLE]
        api.PeekMessageW.argtypes = [c.POINTER(w.MSG),w.HWND,w.UINT,w.UINT,w.UINT]
        api.DispatchMessageW.argtypes = [c.POINTER(w.MSG)]
        api.GetWindowThreadProcessId.argtypes = [w.HWND,c.POINTER(w.DWORD)]
        api.GetClassNameW.argtypes = [w.HWND,w.LPWSTR,c.c_int]
        @cbtype
        def event(hook,code,hwnd,obj,child,tid,tick):
            if code == 3:
                cls = c.create_unicode_buffer(160)
                api.GetClassNameW(hwnd,cls,len(cls))
                owner = w.DWORD()
                thread_id = api.GetWindowThreadProcessId(hwnd,c.byref(owner))
                observed.append((int(tick),cls.value,owner.value,thread_id,tid))
        handle = api.SetWinEventHook(3,3,None,event,pid,0,0)
        if not handle:
            errors.append(c.get_last_error())
            return ready.set()
        try:
            ready.set()
            msg = w.MSG()
            while True:
                while api.PeekMessageW(c.byref(msg),None,0,0,1):
                    api.DispatchMessageW(c.byref(msg))
                if stop.wait(.005):break
        finally:
            if not api.UnhookWinEvent(handle):errors.append(c.get_last_error())
    thread = Thread(target=watch,daemon=True)
    thread.start()
    try:
        assert ready.wait(4) and not errors,errors
        yield observed
        sleep(.15)
        assert thread.is_alive()
    finally:
        stop.set()
        thread.join(4)
        assert not errors and not thread.is_alive(),errors


@contextmanager
def test_window(pid):
    """Create a one-pixel foreground witness only when our own instance is active."""
    import os
    import threading
    import time
    stop = threading.Event()
    ready = threading.Event()
    def loop():
        api = c.WinDLL('user32',use_last_error=True)
        api.CreateWindowExW.argtypes = [w.DWORD,w.LPCWSTR,w.LPCWSTR,w.DWORD,c.c_int,c.c_int,c.c_int,c.c_int,w.HWND,w.HMENU,w.HINSTANCE,c.c_void_p]
        api.CreateWindowExW.restype=w.HWND
        api.ShowWindow.argtypes=[w.HWND,w.INT]
        api.DestroyWindow.argtypes = [w.HWND]
        api.PeekMessageW.argtypes=[c.POINTER(w.MSG),w.HWND,w.UINT,w.UINT,w.UINT]
        api.DispatchMessageW.argtypes=[c.POINTER(w.MSG)]
        wnd=api.CreateWindowExW(0x00000080,'STATIC','Bridge focus probe',0x80000000,0,0,1,1,None,None,None,None)
        if not wnd:
            print('Probe unavailable',c.get_last_error(),flush=True)
            return
        try:
            # Place focus only when our disposable MO2 is the current foreground.
            if foreground_process()==pid:
                api.ShowWindow(wnd,5)
            ready.set()
            msg=w.MSG()
            while not stop.wait(.01):
                while api.PeekMessageW(c.byref(msg),None,0,0,1):
                    api.DispatchMessageW(c.byref(msg))
        finally:api.DestroyWindow(wnd)
    worker=threading.Thread(target=loop,daemon=True)
    worker.start()
    try:
        assert ready.wait(4)
        time.sleep(.35)
        print('Before run outside MO2',foreground_process() not in (0,pid),'observer owns foreground',foreground_process()==os.getpid(),flush=True)
        yield
    finally:
        stop.set()
        worker.join(4)
