"""Check the real queue reader against a native publisher, without entering the queue."""
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path

exe, dashboard = map(Path, sys.argv[1:])
sys.path.insert(0, str(dashboard))
from skyrim_autotest import mo2_downloads as queue

with subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as p:
    def publish(status):
        print(status, file=p.stdin, flush=True)
        birth, seq = map(int, p.stdout.readline().split())
        assert birth == queue.native.identity(p.pid)["birth"]
        return dict(pid=p.pid, birth=birth), seq

    ident, seq = publish("busy")
    first = queue._read(ident)
    assert first["state"] == "busy" and first["seq"] == seq == 1, first
    assert first["serverBootId"] == "b" * 32 and first["instanceId"] == "a" * 64
    name = queue._name(ident) + "." + first["serverBootId"] + ".1.changed"
    with ExitStack() as handles:
        readers = []
        for i in range(5):
            handle = queue.K.OpenEventW(queue.native.SYNCHRONIZE, False, name)
            assert handle
            handles.callback(queue.K.CloseHandle, handle)
            readers.append(handle)
        assert publish("busy") == (ident, 1)
        assert all(queue.K.WaitForSingleObject(h, 0) == queue.native.WAIT_TIMEOUT for h in readers)
        assert publish("clear") == (ident, 2)
        assert all(queue.K.WaitForSingleObject(h, 100) == 0 for h in readers)
    assert queue._read(ident)["state"] == "settling"
    publish("overflow")
    assert queue._read(ident)["closeBlocked"]
    p.stdin.close()
    assert p.wait(timeout=5) == 0
print("Download state, PID and FILETIME, frame, heartbeat, broadcast 5/5, invalidation OK")
