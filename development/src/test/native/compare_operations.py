"""Run a private Qt dispatcher and reconcile operations over loopback."""
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
import json
from pathlib import Path
from random import Random
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_http import pkg, request, call, runtime


def check(exe, lang):
    pkg.i18n.set_language(lang)
    with subprocess.Popen([exe, Path(pkg.__file__).parent / "locale", lang],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            port = int(proc.stdout.readline())

            def get(path):
                return call(port, request(b"GET", path.encode()))

            def post(path, data):
                return call(port, request(path=path.encode(), body=json.dumps(data, ensure_ascii=False).encode()))

            def state():
                return get("/state")[2]

            def status(record):
                return get("/operations?id=" + record["id"])[2]

            def until(func):
                deadline = time.monotonic() + 4
                while time.monotonic() < deadline:
                    item = func()
                    if item:
                        return item
                    time.sleep(0.01)
                raise TimeoutError()

            rng = Random(20261231)
            numbers = [0, -0.0, 1, 1.0, -1, 123456789012345678, 2**63 - 1, 10**26, 1e20, 1e-5,
                       1e-4, 1e15, 1e16, 5e-324, 1.7976931348623157e308, 1.0e-60, 3.501]
            numbers.extend(rng.uniform(-1.0, 1.0) * 10.0**rng.randint(-275, 275) for _ in range(180))
            for group in range(0, len(numbers), 9):
                value = {"\ue000": numbers[group:group + 9], "🦊": "fox", "русский": "𐍈\n\\,/",
                         "А": [True, False, None, {"в": "1.0,\\\"a,b", "x": 0}], "c": "\0\t\f\r\b"}
                digest = runtime.operations.fingerprint(value)
                code, access, reply = post("/hash", value)
                assert (code, access, reply) == (200, "full", {"hash": digest}), (value, digest, reply)
            invalid = [({"operationId": 23}, "err.operationField"),
                       ({"operationId": ""}, "err.operationField"),
                       ({"operationId": "a" * 201}, "err.operationField"),
                       ({"operationId": "id"}, "err.expectedBoot"),
                       ({"expectedServerBootId": "old"}, "err.bootMismatch")]
            for payload, key in invalid:
                code, access, reply = post("/apply", payload)
                assert (code, access, reply) == (400, "full", {"error": pkg.i18n.t(key, field="operationId"),
                                                              "code": "badRequest"})
            assert state()["calls"] == 0
            body = {"expectedServerBootId": "boot", "callerRunId": "проба", "idempotencyKey": "key",
                    "operationId": "one", "delay": 750, "payload": 1}
            with ThreadPoolExecutor(max_workers=8) as pool:
                replies = list(pool.map(post, repeat("/apply", 8), repeat(body, 8)))
            assert {reply[0] for reply in replies} == {202}, replies
            assert len({reply[2]["operation"]["id"] for reply in replies}) == 1
            record = replies[0][2]["operation"]
            assert state()["mutation"] == {"op": "fixture", "serverBootId": "boot"}
            assert state()["calls"] == 1
            conflict = post("/apply", dict(body, payload=1.0))
            assert conflict == (400, "full", {"error": pkg.i18n.t("err.operationConflict"), "code": "badRequest"})
            for field in ("operationId", "idempotencyKey"):
                assert post("/apply", dict(body, **{field: "other"})) == conflict
            assert post("/apply", {})[2]["operation"]["state"] == "refused"
            until(lambda: status(record)["terminal"])
            complete = status(record)
            assert complete["result"] == {"applied": True, "body": body}
            assert complete["mainThreadJob"]["state"] == "succeeded"
            assert [row["stage"] for row in complete["stages"]] == [
                "accepted", "running", "nativeQueued", "nativeRunning", "nativeFinished", "succeeded"]
            retry = post("/apply", dict(reversed(list(body.items()))))
            assert retry[0] == 200 and retry[2]["operation"]["id"] == complete["id"]
            assert state() == {"calls": 1, "observation": {"generation": 1, "active": False}, "mutation": None}
            # Queue a mutation behind a read already occupying the main thread.
            read = get("/read?delay=525")
            assert read[0] == 202 and read[2]["pending"] and read[2]["job"]["state"] == "running", read
            job = read[2]["job"]["id"]
            expired = post("/queue", body)
            assert expired[0] == 504 and expired[2]["code"] == "queueExpired", expired
            assert expired[2]["job"]["state"] == "cancelled"
            assert state()["mutation"] is None
            until(lambda: get("/operations?jobId=" + job)[2]["terminal"])
            assert get("/operations?jobId=" + job)[2]["result"] == {"ok": True}
            assert post("/queue", body) == expired
            assert state()["calls"] == 1
            assert get("/operations?id=missing")[0] == 400
            print(lang, len(numbers), "numeric fingerprints, 8 retries / 1 action, polling, expiry and lease checks")
        finally:
            proc.communicate(b"\n", timeout=5)
            assert proc.returncode == 0, proc.returncode


if __name__ == "__main__":
    for language in ("en", "ru"):
        check(Path(sys.argv[1]).resolve(), language)
