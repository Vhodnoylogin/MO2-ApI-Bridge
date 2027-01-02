"""Check native Research HTTP with a stock client, controlled roots and no MO2."""
from contextlib import contextmanager
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path
from secrets import token_hex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_worker import encode, env, exe, fixture, instance, ref, worker
from compare_http import call, request, pkg
import model_fixture

reference = import_module(pkg.__name__ + ".research_jobs")
server = exe.parent.parent / "native/session_server.exe"


def api(port, token, route, data=None, expect=200):
    raw = request(b"GET" if data is None else b"POST", route.encode("ascii"), token.encode("ascii"),
                  body=b"" if data is None else encode(data))
    status, access, reply = call(port, raw)
    assert status == expect, (status, expect, str(reply)[:270])
    if expect == 200:
        assert access == "research"
    return reply


def wait(port, token, job, expected="done"):
    end = monotonic() + 1805
    while monotonic() < end:
        item = api(port, token, "/research/status?id=" + job["id"] + "&select=summary")
        if item["terminal"]:
            assert item["state"] == expected, str(item)[:500]
            return item
        sleep(.04)
    raise TimeoutError()


@contextmanager
def running(root, profile, edition, stage):
    token, read = token_hex(16), token_hex(16)
    inputs = dict(paths=ref.layout(root)["paths"], profile=profile, token=token, read=read,
                  game="SkyrimVR" if edition == "vr" else "SkyrimSE")
    with subprocess.Popen([server, Path(pkg.__file__).parent / "locale", stage],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as p:
        try:
            p.stdin.write(encode(inputs) + b"\n")
            p.stdin.flush()
            port = int(p.stdout.readline())
            yield port, read, p, token
        finally:
            p.communicate(b"quit\n", timeout=8)
            assert p.returncode == 0, p.returncode


def column(api_call, job, **query):
    return api_call("/research/status?" + urlencode(dict(id=job["id"], **query)))


def check_session(port, token, profile):
    session = api(port, token, "/session?include=ping")
    assert session["ping"]["profile"] == api(port, token, "/ping")["profile"]
    assert session["ping"]["profile"] == profile
    assert session["ping"]["researchActive"] is False
    assert int(session["mo2CreationTimeText"]) > 0
    assert "ping" not in api(port, token, "/session")
    assert session["mutation"] is None and not session["mo2ClosePending"]
    assert api(port, token, "/events?after=0")["lost"]
    last = api(port, token, "/events?after=257")
    assert last["cursor"] == 258 and last["profileCursor"] == 257 and len(last["events"]) == 1
    assert api(port, token, "/events?serverBootId=old")["lost"]
    api(port, token, "/operations", expect=403)
    assert api(port, token, "/research/status") == {"state": "idle", "terminal": True}
    return session


def guarded_close(port, full_token, process, session, read):
    """The fixture only counts requests to close. It has no window."""
    def command(name):
        process.stdin.write(name.encode() + b"\n")
        process.stdin.flush()
        assert process.stdout.readline().strip() == b"changed"

    def full(path, data=None, status=200):
        code, access, result = call(port, request(b"GET" if data is None else b"POST",
                                                path.encode(), full_token.encode(),
                                                body=encode(data) if data else b""))
        assert (code, access) == (status, "full"), result
        return result

    def body():
        ping = read("/ping")
        row = ping["downloadActivity"]
        return dict(target="mo2", action="close", expectedServerBootId=session["serverBootId"],
                    expectedProfile=ping["profile"], expectedInstance=session["instanceId"],
                    expectedPid=row["pid"], expectedBirth=row["birth"], expectedTickMs=row["updatedTickMs"],
                    expectedDownloadSeq=row["seq"], operationId=token_hex(16),
                    iUnderstandTheRisk="yes-I-read-the-docs-and-accept-irreversible-changes")

    def final(reply):
        deadline = monotonic() + 3
        while read("/session")["mo2ClosePending"]:
            assert monotonic() < deadline
            sleep(0.01)
        return full("/operations?id=" + reply["operation"]["id"])

    # A concurrent monitor can arrive before the new process has a handle.
    # Absence from the list at that point must not enable a close.
    read("/procs", expect=403)
    command("begin-run")
    assert read("/help?topic=agents") == full("/help?topic=agents")
    starting = full("/procs")
    assert starting["procs"] == [] and starting["running"] == 0
    assert starting["mutation"] == dict(op="run", serverBootId=session["serverBootId"])
    full("/windows", status=400)
    full("/window", body(), 400)
    assert read("/ping")["closeCalls"] == 0
    command("end-run")
    for conflict in ("earlier-run", "other-mutation"):
        command(conflict)
        full("/procs", status=400)
        full("/window", body(), 400)
        command("end-run")
    assert "mutation" not in full("/procs")
    assert read("/ping")["closeCalls"] == 0

    change = {k: v for k, v in body().items() if k in
              ("expectedServerBootId", "expectedInstance", "expectedProfile", "operationId", "iUnderstandTheRisk")}
    read("/profiles/select", change, 403)
    full("/profiles/select", dict(change, expectedProfile="wrong", operationId=token_hex(16)), 400)
    refused = full("/profiles/select", dict(change, iUnderstandTheRisk=False))
    assert not refused["applied"] and refused["reason"] == "danger"
    assert session["capabilities"]["operationLookup"] == "route-operation/1"
    lookup = dict(route="/profiles/select", operationId=change["operationId"],
                  expectedInstance=session["instanceId"], expectedServerBootId=session["serverBootId"])
    def locate(**fields):
        return "/operations?" + urlencode({**lookup, **fields})
    read(locate(), expect=403)
    snapshot = full(locate())
    assert snapshot == full("/operations?" + urlencode(dict(id=refused["operation"]["id"])))
    assert snapshot["state"] == "refused" and snapshot["operationId"] == change["operationId"]
    for fields in (dict(route="/window"), dict(operationId=token_hex(16))):
        assert full(locate(**fields), status=404)["code"] == "operationNotObserved"
    for fields in (dict(expectedInstance="other"), dict(expectedServerBootId="other"),
                   dict(operationId="x"*201), dict(id=snapshot["id"]), dict(route="/session")):
        full(locate(**fields), status=400)
    for field in lookup:
        full(locate() + "&" + urlencode({field: lookup[field]}), status=400)
        full(locate() + "&" + field + "=", status=400)
    full("/profiles/select", change, status=400)  # same ID, different body
    change["operationId"] = token_hex(16)
    read("/window", body(), 403)
    for bad in (dict(expectedBirth=1), dict(expectedDownloadSeq=True), dict(expectedPid=0),
                dict(expectedProfile="not-current"), dict(iUnderstandTheRisk=False),
                dict(expectedTickMs=0), dict(hwnd=0), dict(expectedInstance="other")):
        full("/window", {**body(), **bad}, 400)
    before = body()
    command("busy")
    deferred = full("/window", before)
    assert deferred["requested"] is False and deferred["operation"]["mo2Close"]["phase"] == "beforeSchedule"
    full("/window", body(), 400)
    command("idle")
    pending = full("/window", body())
    status = read("/session")
    assert status["mo2ClosePending"] and status["mutation"]["op"] == "mo2Close"
    command("busy")
    conflict = full("/profiles/select", dict(change, operationId=token_hex(16)))
    assert not conflict["applied"] and conflict["reason"] == "mutationBusy"
    assert conflict["mutation"] == status["mutation"]
    read("/research/start", {"mode": "saved"}, 400)
    evidence = final(pending)
    assert evidence["mo2Close"]["phase"] == "beforeQtClose" and not evidence["mo2Close"]["closeAttempted"]
    assert evidence["stages"][-1]["stage"] == "mo2CloseDeferredForDownloads"
    assert read("/ping")["closeCalls"] == 0
    command("idle")
    action = full("/profiles/select", change)
    assert action["applied"] and action["accepted"] == 1 and action["op"] == "profileSelect"
    assert full("/profiles/select", change)["operation"]["id"] == action["operation"]["id"]
    assert full("/profiles/select", dict(change, operationId=token_hex(16)))["accepted"] == 2
    assert not read("/session")["mutation"]
    accepted = body()
    reply = full("/window", accepted)
    assert reply["requested"] and not reply["shutdownObserved"]
    assert "mo2Close" not in final(reply)
    assert full("/window", accepted)["operation"]["id"] == reply["operation"]["id"]
    assert read("/ping")["closeCalls"] == 1
    print("Guarded shutdown: busy, stale, late arrival, research exclusion and retry passed", flush=True)


def exercise(root, first, second, stage, manifest):
    with running(root, first.name, "vr", stage) as (port, token, process, full_token):
        def http(path, data=None, expect=200):
            return api(port, token, path, data, expect)

        session = check_session(port, token, first.name)
        caps = session["capabilities"]
        assert caps["agentHelp"] == "/help?topic=agents" and caps["apiHelp"] == "/help"
        assert http("/help") == http("/help?topic=api")
        assert http("/help")["markdown"] == (stage / "API.md").read_text(encoding="utf-8")
        guide = stage / "AGENTS.md"
        route = caps["agentHelp"]
        content = guide.read_bytes()
        assert http(route) == {"version": session["bridgeVersion"], "markdown": content.decode()}
        for query in ("topic=unknown", "topic=agents&topic=api", "topic=..%2fLICENSE", "path=API.md"):
            http("/help?" + query, expect=400)
        for invalid in (None, b"private text", content + b"\xff", content + b"x" * (1 << 20)):
            if invalid is None:
                guide.unlink()
            else:
                guide.write_bytes(invalid)
            assert "private text" not in str(http(route, expect=500))
        guide.write_bytes(content)
        assert http(route)["markdown"] == content.decode()
        assert session["capabilities"]["research"]["pgDifferenceFilters"] == ["q"]
        invalid = http("/test/async", {}, 400)
        assert invalid["error"] == "Invalid snapshot rows"
        assert "private" not in str(http("/test/async", {"unexpected": True}, 500))
        guarded_close(port, full_token, process, session, http)
        for body in [
            {}, {"mode": "saved", "instance": "C:/"},
            {"mode": "saved", "profile": "CONOUT$"}, {"mode": "saved", "profile": "com¹.esm"},
            {"mode": "compatibility", "previous": {}}, {"mode": "observe", "profile": second.name},
            {"mode": "project", "paths": ["Root/test"], "view": "vfs"},
            {"mode": "project", "paths": ["Data/a"] * 257}, {"mode": "project", "paths": ["Data/../x"]},
            {"mode": "observe", "pins": []}, {"mode": "observe", "pins": [{}]},
            {"mode": "downloads", "archives": ["Straße.7z", "STRASSE.7z"]},
            {"mode": "downloads", "archives": [r"..\Archive.7z"]},
            {"mode": "generators", "savedId": "old"},
        ]:
            http("/research/start", body, 400)
        http("/research/status?id=a&id=b", expect=400)
        http("/research/cancel", {}, 400)
        for key in ("expectedInstance", "expectedServerBootId", "expectedProfile"):
            http("/research/start", {"mode": "saved", key: "mismatch"}, 400)
        saved = http("/research/start", {"mode": "saved"})
        wait(port, token, saved)
        previous = column(http, saved)["result"]
        reference_saved = ref.export(root)
        assert previous == json.loads(encode(reference_saved))
        expected_summary = dict(mode="saved", result=reference_saved)
        reference._select(expected_summary, dict(select="summary"))
        assert column(http, saved, select="summary")["summary"] == expected_summary["summary"]
        for mode, options in (
                ("project", dict(paths=["Data/test"] * 256)),
                ("generators", {}), ("downloads", {}), ("compatibility", {})):
            if mode in ("downloads", "compatibility"):
                saved = http("/research/start", {"mode": "saved"})
                wait(port, token, saved)
            body = dict(mode=mode, profile=first.name, savedId=saved["id"], **options)
            job = http("/research/start", body)
            wait(port, token, job)
            report = column(http, job)
            result = report["result"]
            expected = worker.analyze(instance=str(root), roots=previous["paths"], request=body, previous=previous)
            assert encode(result) == encode(expected), mode
            if mode in ("generators", "compatibility"):
                def fetch(suffix, status):
                    return http("/research/status?id=" + job["id"] + suffix, expect=status)
                model_fixture.check(fetch, mode, result)
            expected_summary = dict(mode=mode, result=expected)
            reference._select(expected_summary, dict(select="summary"))
            actual = column(http, job, select="summary")["summary"]
            assert actual == expected_summary["summary"], (mode, actual, expected_summary)
        for q in (dict(select="/profiles/0/findings", offset="1", limit="2"),
                  dict(select="/profiles/0/findings", q="SKYRIM", limit="1"),
                  dict(select="/profiles/0/findings", level="gap"), dict(select="/profiles/0/counts")):
            filtered = dict(mode=mode, result=expected)
            reference._select(filtered, q)
            answer = column(http, job, **q)
            assert encode(filtered) == encode({k: answer[k] for k in filtered}), q
        for pointer in ("bad", "/profiles/01", "/profiles/-1", "/profiles/0/~3"):
            http("/research/status?" + urlencode(dict(id=job["id"], select=pointer)), expect=400)
        http("/research/status?id=" + previous["iniSha256"], expect=400)
        http("/research/start", dict(mode="compatibility", savedId=job["id"]), 400)
        # Reject changed input for a prior saved result without trusting its paths.
        old = (first / "plugins.txt").read_bytes()
        (first / "plugins.txt").write_bytes(old + b"\n# test")
        stale = http("/research/start", body)
        wait(port, token, stale, "failed")
        (first / "plugins.txt").write_bytes(old)
        saved = http("/research/start", {"mode": "saved"})
        wait(port, token, saved)
        original = manifest.read_bytes()
        manifest.write_bytes(original + b"\n")
        http("/research/start", {"mode": "project", "savedId": saved["id"]}, 400)
        manifest.write_bytes(original)
        # A changed worker must never start successfully.
        image = stage / "research" / exe.name
        with image.open("ab") as f:
            f.write(b"!")
        invalid = http("/research/start", {"mode": "saved"})
        wait(port, token, invalid, "failed")
        shutil.copyfile(exe, image)
        print("HTTP, lifecycle, bounded history, selection, input and package checks passed", flush=True)


def full(root, stage, client_root, edition, profile=None):
    sys.path.insert(0, str(client_root.resolve()))
    from skyrim_autotest import research
    saved = ref.export(root)
    selected = saved["profiles"][0]["profile"]
    with running(root, selected, edition, stage) as (port, read, process, full_token):
        details = check_session(port, read, selected)
        connection = dict(port=port, token=read, profiles_path=Path(saved["paths"]["profiles"]), edition=edition,
                          expected_instance=details["instanceId"], expected_boot_id=details["serverBootId"],
                          expected_profile=selected)
        client = research.Client(**connection)
        client.start(profile=profile)
        response = client.cancel()
        assert response["state"] in ("cancelling", "cancelled")
        wait(port, read, response, "cancelled")
        collision = api(port, read, "/research/start", {"mode": "compatibility"})
        api(port, read, "/research/start", {"mode": "saved"}, expect=400)
        process.stdin.write(b"change\n")
        process.stdin.flush()
        assert process.stdout.readline().strip() == b"changed"
        failed = wait(port, read, collision, "failed")
        assert "state changed" in failed["error"], failed
        baseline = api(port, read, "/research/start", {"mode": "saved"})
        wait(port, read, baseline)
        report = research.compatibility(**connection, profile=profile, saved_id=baseline["id"])
        print("Autotest", root.name, len(report["profiles"]), "readComplete", report["readComplete"],
              sha256(encode(report)).hexdigest(), flush=True)
        expected = worker.analyze(instance=str(root), roots=saved["paths"],
                                  request=dict(mode="compatibility", profile=profile), previous=saved)
        assert encode(report) == encode(expected)
        print("Full native HTTP and Python worker match", flush=True)


if __name__ == "__main__":
    with TemporaryDirectory(dir=exe.parent, prefix="session-test-") as temp:
        directory = Path(temp)
        shutil.copyfile(server.parent / "API.md", directory / "API.md")
        agent_doc = (Path(pkg.__file__).parent / "AGENTS.md").read_text(encoding="utf-8")
        (directory / "AGENTS.md").write_bytes(agent_doc.encode())
        if sys.argv[3:] == ["--fixtures"]:
            with fixture() as (root, a, b, _), running(root, a.name, "vr", directory) as (port, key, _, _):
                caps = check_session(port, key, a.name)["capabilities"]
                assert not caps["research"]["installed"] and caps["research"]["reason"] == "notInstalled"
                assert api(port, key, caps["agentHelp"])["markdown"] == agent_doc
                api(port, key, "/window", {"target": "mo2", "action": "close"}, expect=403)
                assert not (directory / "research").exists()
                print("Base-only agent help readable with the limited token, window access refused")
        plugin = directory / "research"
        plugin.mkdir()
        shutil.copyfile(exe, plugin / exe.name)
        manifest = plugin / "manifest.json"
        header = (directory / "API.md").read_text(encoding="utf-8").splitlines()[0]
        assert header.startswith("# MO2 API Bridge ")
        version = header.removeprefix("# MO2 API Bridge ")
        manifest.write_bytes(encode(dict(extension="research", target="windows-x64", version=version,
                                         protocolVersion=2, worker=exe.name, sha256={exe.name: sha256(exe.read_bytes()).hexdigest()})))
        if sys.argv[3:] == ["--fixtures"]:
            with fixture() as (root, a, b, _):
                paths = ref.layout(root)["paths"]
                for name in ("mods", "overwrite", "downloads"):
                    Path(paths[name]).mkdir(exist_ok=True)
                for mod in ("Lower", "Higher", "Disabled"):
                    (Path(paths["mods"]) / mod).mkdir(exist_ok=True)
                model_fixture.seed(Path(paths['mods']))
                exercise(root, a, b, directory, manifest)
        else:
            full(instance, directory, Path(sys.argv[3]), *sys.argv[4:])
