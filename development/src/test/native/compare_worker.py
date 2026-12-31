"""Run from a Developer PowerShell build. Only test fixtures are written, under target."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

exe, instance = map(lambda p: Path(p).resolve(), sys.argv[1:3])
sys.path.insert(0, str(instance / "plugins/mo2aibridge/research"))
from mo2aibridge_research import saved_profiles as ref, worker

env = dict(os.environ, PATH=str(instance) + os.pathsep + str(instance / "dlls") +
           os.pathsep + os.environ["PATH"], TEMP=str(exe.parent), TMP=str(exe.parent))


def encode(row):
    return json.dumps(row, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def invoke(job, *, reject=False):
    line = job if isinstance(job, bytes) else encode(job) + b"\n"
    p = subprocess.run([exe], input=line, capture_output=True, timeout=120, env=env)
    if p.stdout.count(b"\n") != 1 or not p.stdout.endswith(b"\n") or p.stderr:
        raise AssertionError((p.returncode, p.stderr[:200]))
    answer = json.loads(p.stdout)
    if reject:
        assert p.returncode == 1 and list(answer) == ["error"] and answer["error"]
        return
    if p.returncode or set(answer) != {"result"}:
        raise AssertionError(answer.get("error"))
    return answer["result"]


def compare(folder, **request):
    roots = ref.layout(folder)["paths"]
    job = dict(instance=str(folder), roots=roots, request=request, previous=None)
    expected = worker.analyze(**job)
    actual = invoke(job)
    if encode(actual) != encode(expected):
        raise AssertionError(f"Different {request['mode']} result in {folder.name}")
    return actual


@contextmanager
def fixture():
    with TemporaryDirectory(dir=exe.parent, prefix="native-saved-") as name:
        home = Path(name)
        root = home / "тест"
        data = home / "data"
        profiles = data / "my profiles"
        a, b = profiles / "Альфа", profiles / "Beta"
        root.mkdir()
        game = home / "game"
        for d in (game / "Data", data / "mods", data / "overwrite", a, b):
            d.mkdir(parents=True)
        ini = root / "ModOrganizer.ini"
        ini.write_text(
            "\ufeff[General]\ngameName=Skyrim VR\n"
            f"gamePath=@ByteArray({game.as_posix()})\n"
            "selected_profile=@ByteArray(\\xd0\\xa2\\xd0\\xb5\\xd1\\x81\\xd1\\x82\\x30\\x31)\n"
            f"[Settings]\nbase_directory=\"{data.as_posix()}\"\n"
            "profiles_directory=%BASE_DIR%/my profiles\n"
            "download_directory=archives\n[Private]\npassword=never-emit\n", encoding="utf-8")
        for d in (a, b):
            (d / "modlist.txt").write_text("\ufeff# header\n+Higher\n+Lower\n-Disabled\n", encoding="utf-8")
            (d / "loadorder.txt").write_bytes(b"Skyrim.esm\r\nSkyrimVR.esm\nTest.esl\n")
            (d / "plugins.txt").write_bytes(b"*Test.esl\n")
        yield root, a, b, ini


def check_mutation(root, mutate, expected):
    with subprocess.Popen([exe.with_name("recheck.exe"), root], env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as p:
        assert p.stdout.readline().strip() == b"ready"
        mutate()
        p.communicate(b"x", timeout=10)
        assert p.returncode == expected, p.returncode


def synthetic():
    with fixture() as (root, a, b, ini):
        happy = compare(root, mode="saved")
        assert happy["selectedProfile"] == "Тест01" and b"never-emit" not in encode(happy)
        job = dict(instance=str(root), roots=happy["paths"], request=dict(mode="saved"))
        for key in job["roots"]:
            invoke(dict(job, roots=dict(job["roots"], **{key: str(a)})), reject=True)
        for profile in ("Foo", "../Beta", "beta", "", None, 1):
            invoke(dict(job, request=dict(mode="saved", profile=profile)), reject=True)
        for raw in (b"", b"{}", b"bad\n", b"[]\n", b"x" * (16 * 1024**2) + b"\n"):
            invoke(raw, reject=True)
        check_mutation(root, lambda: None, 0)
        plugin = a / "plugins.txt"
        check_mutation(root, lambda: plugin.write_bytes(b"*Tost.esl\n"), 1)
        check_mutation(root, plugin.unlink, 1)
        check_mutation(root, lambda: plugin.write_bytes(b"\xff\n"), 1)
        check_mutation(root, lambda: (a.parent / "New").mkdir(), 1)
        check_mutation(root, lambda: ini.write_bytes(ini.read_bytes() + b"\n"), 1)
        (a / "modlist.txt").unlink()
        (b / "loadorder.txt").write_bytes(b"\xff\x00")
        assert not compare(root, mode="saved")["complete"]
        assert not compare(root, mode="saved", profile=a.name)["complete"]
        plugin.write_bytes(b"#" * (4 * 1024**2 + 1))
        invoke(job, reject=True)
        ini.write_text("[Settings]\nbase_directory=\\\\invalid\\share\n", encoding="utf-8")
        invoke(job, reject=True)
        ini.write_text("[Settings]\nbase_directory=\\\\?\\D:\\invalid\n", encoding="utf-8")
        invoke(job, reject=True)
    # Python can hit MAX_PATH before the worker is called. Use extended paths
    # only in fixture setup, and ordinary absolute strings on the wire.
    with TemporaryDirectory(dir="\\\\?\\" + str(exe.parent), prefix="long-") as temp:
        base = Path(temp) / ("a" * 125) / ("b" * 145)
        profile = base / "profiles" / "Test"
        profile.mkdir(parents=True)
        (base / "ModOrganizer.ini").write_bytes(b"[General]\ngameName=Skyrim VR\n")
        (profile / "plugins.txt").write_bytes(b"*Test.esp")
        normal = str(base)[4:]
        assert len(normal) > 260
        paths = dict(instance=normal, **{k: str(Path(normal) / k) for k in ("profiles","mods","overwrite")})
        result = invoke(dict(instance=normal, roots=paths, request=dict(mode="saved")))
        assert result["profiles"][0]["plugins"][0]["state"] == "starred"
    print("Long paths, malformed frames, missing documents, roots and changed inputs OK")


def saved():
    report = compare(instance, mode="saved")
    for p in report["profiles"]:
        compare(instance, mode="saved", profile=p["profile"])
    ref.recheck(report)
    print(instance.name, len(report["profiles"]), "profiles including separate requests",
          sum(len(p["plugins"]) for p in report["profiles"]), "plugin rows",
          sha256(encode(report)).hexdigest())


if __name__ == "__main__":
    saved()
    if "--fixtures" in sys.argv:
        synthetic()
