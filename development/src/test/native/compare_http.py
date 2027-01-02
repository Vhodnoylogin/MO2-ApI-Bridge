"""Compare loopback HTTP behavior with the Python reference. No live MO2 access."""
from contextlib import contextmanager
from http.client import HTTPResponse
from importlib import import_module
import json
from pathlib import Path
from select import select
import socket
import subprocess
import sys
import time
import types

TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTS))
import common

pkg = common.import_package()
qt = types.ModuleType("PyQt6.QtCore")
qt.QObject = qt.QThread = object
qt.pyqtSignal = lambda *a: None
sys.modules.setdefault("PyQt6", types.ModuleType("PyQt6"))
sys.modules.setdefault("PyQt6.QtCore", qt)
runtime = import_module(pkg.__name__ + ".runtime")
config = import_module(pkg.__name__ + ".config")
FULL, READ = b"fixture-full", b"fixture-read"
LIMITS = {"headerTimeoutSec": 0.3, "bodyTimeoutSec": 0.4, "maxBodyBytes": 64, "maxHandlers": 2}


@contextmanager
def servers(exe, lang):
    def echo(value):
        return {"body": value}

    def slow(_):
        time.sleep(0.575)
        return {"ok": True}

    pkg.i18n.set_language(lang)
    handler = runtime.make_handler(FULL.decode(), {"/read": echo, "/slow": slow},
                                   {"/echo": echo, "/observe": echo, "/slow": slow},
                                   research_token=READ.decode(), research_routes={("GET", "/read"), ("POST", "/observe")})
    server, python_port = runtime.serve(0, handler, settings=config.Config({"http": LIMITS}))
    try:
        with subprocess.Popen([exe, Path(pkg.__file__).parent / "locale", lang],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                line = proc.stdout.readline()
                assert line.strip().isdigit(), (line, proc.poll())
                yield python_port, int(line)
            finally:
                proc.communicate(b"\n", timeout=5)
                assert not proc.returncode, proc.returncode
    finally:
        server.shutdown()
        server.server_close()


def request(method=b"POST", path=b"/echo", token=FULL, extra=b"", body=b"", length=None):
    raw = method + b" " + path + b" HTTP/1.1\r\nHost: localhost\r\n"
    if token is not None:
        raw += b"X-Token: " + token + b"\r\n"
    if length is not None or body:
        raw += b"Content-Length: " + (length if length is not None else str(len(body)).encode()) + b"\r\n"
    return raw + extra + b"\r\n" + body


def connect(port):
    return socket.create_connection(("127.0.0.1", port), timeout=3)


def response(s):
    reply = HTTPResponse(s)
    reply.begin()
    body = reply.read()
    assert reply.getheader("Content-Type") == "application/json; charset=utf-8"
    assert int(reply.getheader("Content-Length")) == len(body)
    return reply.status, reply.getheader("X-Bridge-Access"), json.loads(body)


def call(port, data, half=False):
    with connect(port) as s:
        s.sendall(data)
        if half:
            s.shutdown(socket.SHUT_WR)
        return response(s)


def check(exe, lang):
    cases = [
        (request(), 200), (request(body=b"{}", length=b"00002"), 200),
        (request(body=b" " * 62 + b"{}"), 200),
        (request(body='{"ключ":"метод 🦊"}'.encode()), 200),
        (request(body=b"false"), 400), (request(body=b"[1,2]"), 400),
        (request(body=b"{"), 400), (request(body=b"\xff"), 400),
        (request(token=None), 403), (request(token=FULL + b" "), 403), (request(token=b"\xff"), 403),
        (request(extra=b"X-Token: fixture-full\r\n"), 403), (request(token=READ), 403),
        (request(path=b"/observe", token=READ), 200), (request(path=b"/unknown", token=READ), 403),
        (request(b"GET", b"/read?name=%D0%B0+%26+%2B&name=2&empty=&tag", READ), 200),
        (request(b"GET", b"/observe", READ), 403), (request(b"GET", b"/observe"), 404),
        (request(b"GET", b"/unknown"), 404), (request(path=b"/unknown"), 404),
        (request(path=b"/unknown", body=b"["), 400),
        (request(length=b"65"), 413), (request(length=b"9"*5000), 413),
        (request(extra=b"Content-Length: 1\r\n", length=b"1"), 400),
        (request(extra=b"Transfer-Encoding: chunked\r\n"), 400),
        (request(extra=b"Content-Length : 32\r\n"), 400),
        (request(extra=b"Content-Length\t: 32\r\n"), 400),
        (request(extra=b"Transfer-Encoding : chunked\r\n"), 400),
        *[(request(length=n), 400) for n in (b"-1", b"1.5", b"+1", b"2,2", b"")],
    ]
    with servers(exe, lang) as (py, native):
        for i, (data, expected) in enumerate(cases):
            a, b = call(py, data), call(native, data)
            assert a == b and b[0] == expected, (i, a, b)
        for data, half in [(request(body=b"{", length=b"4"), True),
                           (request(body=b"{", length=b"4"), False),
                           (b"GET /read HTTP/1.1\r\nX-Token:", False)]:
            a, b = call(py, data, half), call(native, data, half)
            assert a == b and b[0] == (400 if half else 408), (a, b)
        with connect(native) as a, connect(native) as b:
            for s in (a, b):
                s.sendall(request(path=b"/slow"))
            # A reader which still has its write side open must not cause
            # the next client's 503 to disappear behind a connection reset.
            with connect(native) as linger:
                linger.sendall(request())
                assert response(linger)[0] == 503
                for i in range(23):
                    busy = call(native, request())
                    assert busy == (503, None, {"code": "serverBusy", "error": pkg.i18n.t("http.capacity")}), (i, busy)
            assert response(a) == response(b) == (200, "full", {"ok": True})
        with connect(native) as fragments:
            for byte in request(body=b"{}"):
                fragments.sendall(bytes([byte]))
            assert response(fragments) == (200, "full", {"body": {}})
        for prefix in (b"GET /read HTTP/1.1\r\nX-Token: ", request(length=b"64")):
            with connect(native) as s:
                s.sendall(prefix)
                start = time.monotonic()
                while not select([s], [], [], 0.05)[0]:
                    assert time.monotonic() - start < 1
                    s.sendall(b" ")
                assert response(s)[0] == 408 and 0.25 <= time.monotonic() - start < 1
        with connect(native) as pending:
            pending.sendall(b"GET /read HTTP/1.1\r\n")
            assert call(native, request())[0] == 200
        print(lang, "HTTP parity", len(cases)+3, "capacity 23/23, deadlines, fragmented input, concurrent replies")


if __name__ == "__main__":
    for code in ("en", "ru"):
        check(Path(sys.argv[1]).resolve(), code)
