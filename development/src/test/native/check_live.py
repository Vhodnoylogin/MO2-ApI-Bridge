"""Check the native test driver's report while its temporary instance is still reserved.

The reference reads its own profile and replays recorded responses. It has
no active Bridge credential and never contacts a live server.
"""
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch


def _order_hash(rows):
    return sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()


def verify(instance, base, report):
    from mo2aibridge_research import saved_profiles, worker

    r = report["research"]
    if "error" in r:
        raise AssertionError(r["error"])
    assert r["ticks"] > 0
    profile = "Bridge Native"
    assert base.name.startswith("native-test-") and Path(report["base"]) == base
    paths = ["BridgeNative/" + f for f in ("тест.txt", "removed.txt", "absent.txt", "override.txt")]
    known = {0: base / "mods/Higher" / paths[0], 3: base / "overwrite" / paths[3]}
    pins = [dict(path=path, real=str(known[i]), sha256=sha256(known[i].read_bytes()).hexdigest())
            if i in known else dict(path=path, absent=True) for i, path in enumerate(paths)]
    reads = iter(r["reads"])

    def replay(port, route, body=None, **kwargs):
        row = next(reads)
        assert (row["route"], row["body"]) == (route, body)
        return row["answer"]

    expected_roots = saved_profiles.layout(instance)["paths"]
    assert Path(expected_roots["base"]) == base
    requests = {
        "saved": {},
        "project": dict(paths=["Data/" + p for p in paths], view="vfs"),
        "downloads": {},
        "observe": dict(paths=paths),
        "verify": dict(pins=pins),
        "generators": {},
        "compatibility": {},
    }
    with patch.object(worker, "native_read", replay):
        for kind, options in requests.items():
            mode = "observe" if kind == "verify" else kind
            expected = worker.analyze(instance=str(instance), roots=expected_roots,
                                      previous=None if kind == "saved" else r["saved"],
                                      request=dict(mode=mode, profile=profile, **options),
                                      endpoint=dict(token="private-fixture", port=3210))
            normalized = json.loads(json.dumps(expected, ensure_ascii=False))
            assert normalized == r[kind], f"Different {kind} report"
            if kind == "compatibility":
                assert r[kind]["source"] == "saved" and r[kind]["liveVerified"] is False
                record, = r[kind]["profiles"]
                assert record["profile"] == profile and record["observed"]["active"] > 0
                assert r[kind]["readComplete"] and not r[kind]["projectionIssues"]
            elif kind == "generators":
                assert r[kind]["readComplete"] and r[kind]["alternativesComplete"]
            else:
                assert r[kind]["complete"] is True, f"Incomplete {kind} report"
    assert next(reads, None) is None
    assert r["downloads"]["archives"] == []
    project, = r["project"]["profiles"]
    assert project["profile"] == profile and project["layers"] == 4
    for index, (path, row) in enumerate(zip(paths, r["observe"]["files"], strict=True)):
        prediction = project["selected"]["Data/" + path]
        assert row["path"] == path
        if index in known:
            assert row["status"] == "loose-file" and Path(row["real"]) == known[index]
            assert Path(prediction["providers"][0]["path"]) == known[index]
            assert row["origins"] == prediction["expectedOrigins"]
        else:
            assert prediction is None and row["status"] == "not-found" and row["origins"] == []
    proof, = r["verify"]["verification"]
    assert not proof["byteLimitedObservation"]["complete"] and len(proof["batches"]) == 2
    before = proof["byteLimitedObservation"]["snapshot"]["observations"]["before"]
    snapshot = r["verify"]["snapshot"]
    assert snapshot == r["observe"]["snapshot"]
    assert snapshot["profile"] == profile and snapshot["instanceId"] == report["instance"]
    assert before["serverBootId"] == report["boot"]
    mods = [[row[k] for k in ("mod", "active", "essential", "priority")] for row in snapshot["mods"]]
    plugins = sorted([row[k] for k in ("plugin", "active", "priority", "loadOrder")] for row in snapshot["plugins"])
    assert _order_hash(mods) == before["modOrderSha256"] and before["modCount"] == len(mods)
    assert _order_hash(plugins) == before["pluginOrderSha256"] and before["pluginCount"] == len(plugins)
    assert not r["observe"]["activationDifferences"]["mods"]
    assert all(item["observation"] == item["recheck"] for item in proof["batches"])
    print("Research: 7/7, Qt ticks", r["ticks"], "read calls", len(r["reads"]),
          "max tick gap (ms)", r.get("maxTickGapMs", "unmeasured"),
          "order", len(mods), len(plugins), "activation differences", r["observe"]["activationDifferences"],
          "project vs lookup 4/4, split proof 2/2 with rechecks", flush=True)


if __name__ == "__main__":
    instance, base = map(lambda arg: Path(arg).resolve(), sys.argv[1:3])
    sys.path.insert(0, str(instance / "plugins/mo2aibridge/research"))
    verify(instance, base, json.loads((base / "result.json").read_bytes()))
