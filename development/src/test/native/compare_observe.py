"""Run the same private read conversation through both versions of Research."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
from secrets import token_hex
import subprocess
import sys
from threading import Timer
from unittest.mock import patch
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).parent))
from compare_worker import encode, env, exe, fixture, ref, worker

HASH = "a" * 64
PORT = 7777


def native(job, read):
    with subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env) as child:
        timer = Timer(12, child.kill)
        timer.start()
        try:
            payload = job
            for _ in range(2048):
                child.stdin.write(encode(payload) + b"\n")
                child.stdin.flush()
                line = child.stdout.readline()
                if not line:
                    raise AssertionError("Observation pipe closed or timed out")
                msg = json.loads(line)
                if "read" in msg:
                    assert set(msg) == {"read", "body", "key", "port"}
                    payload = read(msg["port"], msg["read"], msg["body"], token=msg["key"], timeout=1)
                    continue
                status = child.wait(timeout=3)
                assert child.stderr.read() == child.stdout.read() == b""
                assert job["endpoint"]["token"].encode() not in line
                if status == 1:
                    assert list(msg) == ["error"] and msg["error"]
                    return None
                assert status == 0 and list(msg) == ["result"]
                return msg["result"]
            raise AssertionError("Read count exceeded")
        finally:
            timer.cancel()
            if child.poll() is None:
                child.kill()


def compare(root, name, fault="", *, split=False, limit=256, reject=False, **selection):
    saved = ref.export(root)
    paths = saved["paths"]
    token = token_hex(32)
    job = dict(instance=str(root), roots=paths, previous=saved, endpoint=dict(token=token, port=PORT),
               request=dict(mode="observe", profile=name, **selection))
    target = dict(expectedServerBootId="boot+1", expectedInstance="instance & /", expectedProfile=name)
    session = dict(serverBootId="boot+1", instanceId="instance & /", profilesPath=paths["profiles"],
                   capabilities=dict(vfsBatchVerification=True, vfsBatchPathLimit=limit))
    snapshot = dict(profile=name, instanceId=session["instanceId"],
                    mods=[dict(mod="higher", active=True), dict(mod="LOWER", active=False)],
                    plugins=[dict(plugin="Test.esl", active=False)])
    state = dict(serverBootId="boot+1", instanceId=session["instanceId"], profile=name,
                 profilePath=str(Path(paths["profiles"]) / name), modCount=3, pluginCount=3,
                 modOrderSha256=HASH, pluginOrderSha256=HASH, bridgeMutation=dict(generation=2, active=False))
    counts = Counter()
    trace = []

    def read(port, route, body=None, **kwargs):
        assert port == PORT and kwargs["token"] == token and kwargs["timeout"] > 0
        counts[route] += 1
        n = counts[route]
        trace.append((route, body))
        if route == "session":
            assert body is None
            return dict(session, profilesPath=str(root) if fault == "instance" else paths["profiles"])
        if route == "ping":
            return dict(ok=True, busyKnown=fault != "busy", busy=None, profile=name, game="SkyrimVR",
                        modsPath=paths["mods"], overwrite=paths["overwrite"])
        if route == "events":
            return dict(serverBootId="boot+1", mutation=dict(active=fault == "mutating"), cursor=n,
                        profileCursor=n if fault == "cursor" else 1, downloadActivity=dict(seq=n))
        if route.startswith("snapshot?"):
            assert route == "snapshot?" + urlencode(target)
            return dict(snapshot, changed=n if fault == "changed" else 0)
        assert route in ("vfs/lookup", "vfs/verify")
        assert body == dict(target, paths=body["paths"])
        batch = body["paths"]
        assert 1 <= len(batch) <= limit
        if route == "vfs/lookup":
            files = [dict(path=p, status="loose-file" if p.startswith("found/") else "not-found")
                     for p in batch]
            return dict(profile=name, files=files[::-1] if fault == "reordered" else files,
                        count=len(files), mappingRechecked=fault == "rechecked", complete=fault != "partial")
        before = deepcopy(state)
        if fault == "generation" and n > 1:
            before["bridgeMutation"]["generation"] += 1
        if fault == "boot":
            before["serverBootId"] = "other"
        after = deepcopy(before)
        if fault == "order":
            after["pluginOrderSha256"] = "b" * 64
        evidence = dict(state="no-observed-divergence", nativeAtomic=fault == "atomic", diskAtomic=False,
                        externalWritersTracked=False, unobservedIntermediateChangesPossible=True,
                        mappingRechecked=True, observations=dict(before=before, after=after))
        files = []
        for path in batch:
            if path.startswith("missing/") and fault != "unexpected":
                files.append(dict(path=path, status="not-found", origins=[], real=None,
                                  archive=None, winner=None, sha256=None))
                continue
            limited = (split and len(batch) > 1) or fault == "refused"
            winner = "Lower" if fault == "mapping" and n > 1 else "Higher"
            origins = [winner, "Data"] if fault == "origins" and n > 1 else [winner]
            row = dict(path=path, status="byte-limit" if limited else "verified", winner=winner,
                       real="D:/files/" + path, archive=None, origins=origins,
                       sha256=None if limited else "0" * 64 if fault == "hash" else HASH)
            if fault == "extra":
                row["flag"] = True
            if fault == "overflow":
                row["origins"] += ["я" * 800] * 300
            files.append(row)
        complete = all(x["status"] != "byte-limit" for x in files)
        return dict(profile=name, count=len(files), files=files, snapshot=evidence,
                    complete=not complete if fault == "contradiction" else complete)

    with patch.object(worker, "native_read", read):
        try:
            expected = worker.analyze(**deepcopy(job))
        except (ValueError, RuntimeError):
            if not reject:
                raise
            expected = None
    oracle = trace.copy()
    counts.clear()
    trace.clear()
    result = native(job, read)
    assert (expected is None) == reject, fault
    assert encode(result) == encode(expected), fault
    assert trace == oracle, (fault, [r for r, _ in trace], [r for r, _ in oracle])
    return result


def main():
    with fixture() as (root, a, b, _):
        a = a.rename(a.with_name("Альфа + тест"))
        pins = [dict(path="found/тест %d.nif" % i, real=r"D:\files\found\тест %d.nif" % i, sha256=HASH)
                for i in range(4)]
        pins += [dict(path="missing/A.txt", absent=True)]
        checks = 0

        def check(*args, **kwargs):
            nonlocal checks
            result = compare(root, a.name, *args, **kwargs)
            checks += 1
            return result

        assert check()["activationDifferences"]["mods"] == [
            dict(mod="Lower", saved=True, observed=False), dict(mod="Disabled", saved=False, observed=None)]
        paths = ["found/file", "FOUND\\file", "missing/a"]
        assert len(check(paths=paths)["files"]) == 2
        assert not check("partial", paths=paths)["complete"]
        assert len(check(limit=1, pins=pins)["verification"]) == 5
        assert len(check(pins=pins, split=True)["verification"][0]["batches"]) >= 2
        assert len(check(paths=[f"missing/{i}" for i in range(256)])["files"]) == 256
        for fault in ("busy", "instance", "mutating", "cursor", "changed", "reordered", "rechecked"):
            check(fault, reject=True, paths=paths)
        for fault in ("unexpected", "boot", "hash", "order", "atomic", "extra", "overflow",
                      "refused", "contradiction", "generation", "mapping", "origins"):
            check(fault, pins=pins, split=True, reject=True)
        for selection in (dict(pins=pins * 2), dict(pins=pins, paths=paths), dict(pins=[{}]),
                          dict(paths=["../escape"]), dict(paths=[]), dict(pins=[dict(path="x", absent=False)]),
                          dict(limit=257, pins=pins), dict(limit=0, paths=paths),
                          dict(pins=[dict(pins[0], real="D:/unsafe/../test.nif")])):
            check(**selection, reject=True)
        bad = dict(instance=str(root), roots=ref.layout(root)["paths"],
                   request=dict(mode="observe", profile=a.name, paths=[str(i) for i in range(257)]),
                   endpoint=dict(token=token_hex(32), port=PORT))
        assert native(bad, None) is None
        bad["request"].pop("paths")
        bad["endpoint"].update(port=0)
        assert native(bad, None) is None
        print(checks, "matched read conversations, 257 paths and invalid endpoint rejected before first read")


if __name__ == "__main__":
    main()
