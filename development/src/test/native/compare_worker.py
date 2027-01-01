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


def invoke(job, *, reject=False, timeout=120):
    line = job if isinstance(job, bytes) else encode(job) + b"\n"
    p = subprocess.run([exe], input=line, capture_output=True, timeout=timeout, env=env)
    if p.stdout.count(b"\n") != 1 or not p.stdout.endswith(b"\n") or p.stderr:
        raise AssertionError((p.returncode, p.stderr[:200]))
    answer = json.loads(p.stdout)
    if reject:
        assert p.returncode == 1 and list(answer) == ["error"] and answer["error"]
        return answer["error"]
    if p.returncode or set(answer) != {"result"}:
        raise AssertionError(answer.get("error"))
    return answer["result"]


def compare(folder, *, previous=None, **request):
    roots = ref.layout(folder)["paths"]
    job = dict(instance=str(folder), roots=roots, request=request, previous=previous)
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


def check_mutation(root, mutate, expected, *, index=False, pins=False):
    args = [exe.with_name("recheck.exe"), root] + (["index"] if index else ["pins"] if pins else [])
    with subprocess.Popen(args, env=env,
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


def game_fixtures():
    # These markers exercise profile parsing and loose priority only. No game
    # binary, archive decoder or live GamePlugins writer is involved.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from check_games import GAMES
    for plugin, (name, binary, master, _) in GAMES.items():
        modern_skyrim = plugin in ("game_skyrimse", "game_skyrimvr")
        suffix = "ba2" if plugin in ("game_starfield", "game_fallout4") else "bsa"
        with fixture() as (root, a, b, ini):
            cfg = ini.read_text(encoding="utf-8").replace("gameName=Skyrim VR", f"gameName={name}")
            ini.write_text(cfg, encoding="utf-8")
            paths = ref.layout(root)["paths"]
            data, mods = Path(paths["game"]) / "Data", Path(paths["mods"])
            asset = "textures/Test.dds"
            archive = "Sample - Main." + suffix
            for folder in (data, mods / "Higher", mods / "Lower", mods / "Disabled"):
                (folder / "textures").mkdir(parents=True)
                (folder / asset).write_bytes(folder.name.encode())
            (data / master).write_bytes(b"fixture")
            (mods / "Lower" / archive).write_bytes(b"filename marker")
            (mods / "Disabled" / "Only.esp").write_bytes(b"inactive")
            (a / "loadorder.txt").write_text(master + "\nTest.esp\nOff.esp\n", encoding="utf-8")
            (a / "plugins.txt").write_bytes(b"*Test.esp\nOff.esp\n")
            saved_row = compare(root, mode="saved", profile=a.name)
            assert saved_row["game"] == name
            plugins = saved_row["profiles"][0]["plugins"]
            assert [r["plugin"] for r in plugins] == [master, "Test.esp", "Off.esp"]
            assert [r["state"] for r in plugins] == [
                "implicit" if modern_skyrim else "unknown", "starred",
                "unstarred" if modern_skyrim else "unknown"]
            requested = ["Data/" + member for member in (master, archive, asset, "Only.esp", binary)]
            view = compare(root, mode="project", view="vfs", paths=requested, previous=saved_row)
            rows = view["profiles"][0]["selected"]
            assert rows[requested[0]]["expectedOrigins"] == ["data"]
            assert rows[requested[1]]["expectedOrigins"] == ["Lower"]
            assert rows[requested[2]]["expectedOrigins"] == ["Higher", "data", "Lower"]
            assert rows[requested[3]] is None and rows[requested[4]] is None
            if not modern_skyrim:
                message = invoke(dict(instance=str(root), roots=paths,
                                      request=dict(mode="compatibility", profile=a.name)), reject=True)
                assert "Only Skyrim SE and Skyrim VR" in message, message
    print("Eight game identities, synthetic saved order, loose priorities, archive names and six compatibility refusals OK")


def saved():
    report = compare(instance, mode="saved")
    for p in report["profiles"]:
        compare(instance, mode="saved", profile=p["profile"])
    ref.recheck(report)
    print(instance.name, len(report["profiles"]), "profiles including separate requests",
          sum(len(p["plugins"]) for p in report["profiles"]), "plugin rows",
          sha256(encode(report)).hexdigest())


def project_fixtures():
    with fixture() as (root, a, b, ini):
        paths = ref.layout(root)["paths"]
        mods = Path(paths["mods"])
        lower, higher, disabled = (mods / name for name in ("Lower", "Higher", "Disabled"))
        data, overwrite = Path(paths["game"]) / "Data", Path(paths["overwrite"])
        for d in (data, lower, higher, disabled, overwrite, mods / "Unused"):
            for f in ("test.esl", "meta.ini", "readme.txt", "fomod/ModuleConfig.xml",
                      "textures/тест.dds", "Root/d3d11.dll", "1.mohidden/2.esp", "3.esl.mohidden"):
                (d / f).parent.mkdir(exist_ok=True)
                (d / f).write_bytes(str(d).encode())
        (lower / "Root/Straße.dll").write_bytes(b"a")
        (disabled / "only.esl").write_bytes(b"disabled")
        (data / "Dawnguard.esm").write_bytes(b"dlc")
        (a / "modlist.txt").write_text("*DLC: Dawnguard\n+HIGHER\n+lower\n-Disabled\n"
                                      "-Empty_separator\n-Missing\n", encoding="utf-8")
        (b / "modlist.txt").write_bytes(b"+Disabled\n-Lower\n-Higher\n+Missing\n")
        happy = compare(root, mode="saved")
        requested = ["Data/Test.esl", "Data/only.esl", "Data/Dawnguard.esm", "Data/Root/d3d11.dll",
                     r"Data\TEXTURES\ТЕСТ.dds", "Data/meta.ini", "Data/textures/тест.dds",
                     "Data/readme.txt", "Data/fomod/ModuleConfig.xml", "Data/3.esl.mohidden",
                     "Data/1.mohidden/2.esp", "Data/not-found"]
        physical = compare(root, mode="project", previous=happy,
                           paths=requested + ["Root/d3d11.dll", "Root/strasse.dll"])
        assert not physical["complete"] and not physical["alternativesComplete"]
        beta, alpha = physical["profiles"]
        assert alpha["complete"] and not alpha["alternativesComplete"]
        assert not beta["complete"] and beta["alternativesComplete"]
        assert alpha["selected"]["Root/strasse.dll"]["path"] == "Straße.dll"
        assert alpha["selected"]["Data/only.esl"] is None
        native = compare(root, mode="project", previous=happy, profile=a.name, paths=requested, view="vfs")
        rows = native["profiles"][0]["selected"]
        assert rows["Data/Test.esl"]["expectedOrigins"] == ["Overwrite", "data", "Lower", "Higher"]
        assert rows["Data/Dawnguard.esm"]["expectedOrigins"] == ["DLC: Dawnguard"]
        assert rows["Data/1.mohidden/2.esp"] and not rows["Data/fomod/ModuleConfig.xml"]
        compare(root, mode="project", paths=[f"Data/test/{i}.nif" for i in range(256)])
        job = dict(instance=str(root), roots=paths, request=dict(mode="project", profile=a.name))
        wrong = dict(happy, paths=dict(paths, game=paths["profiles"]))
        invoke(dict(job, previous=wrong), reject=True)
        invoke(dict(job, previous=compare(root, mode="saved", profile=b.name)), reject=True)
        for bad in (None, "Data/a", [], ["Root/../x"], ["Data/con.txt"], ["Data/\t"],
                    ["Data/" + "я" * 512], ["Data/x"] * 257, ["Data/"], ["data/a"], ["Data/x."]):
            invoke(dict(job, request=dict(mode="project", paths=bad)), reject=True)
        for view in ("vfs", "bad", ""):
            invoke(dict(job, request=dict(mode="project", view=view, paths=["Root/a"])), reject=True)
        check_mutation(root, lambda: None, 0, index=True)
        check_mutation(root, lambda: (higher / "test.esl").write_bytes(b"changed"), 1, index=True)
        check_mutation(root, lambda: (disabled / "only.esl").unlink(), 1, index=True)
        check_mutation(root, lambda: (mods / "New").mkdir(), 1, index=True)
        def replace():
            (mods / "New").rename(root / "Old")
            (mods / "New").mkdir()
        check_mutation(root, replace, 1, index=True)
        (a / "plugins.txt").unlink()
        invoke(dict(job, previous=happy), reject=True)
        assert not compare(root, mode="project", profile=a.name)["complete"]
        (lower / "Root/STRASSE.DLL").write_bytes(b"two casefold identities")
        invoke(job, reject=True)
        (lower / "Root/STRASSE.DLL").unlink()
        ini.write_text(ini.read_text(encoding="utf-8") + f"\n[Settings]\noverwrite_directory={mods.as_posix()}\n",
                       encoding="utf-8")
        invoke(dict(job, roots=dict(paths, overwrite=str(mods))), reject=True)
    print("Projection views, aliases, inventory changes, previous reports and path bounds OK")


def downloads_fixtures():
    with fixture() as (root, a, b, _):
        paths = ref.layout(root)["paths"]
        mods, downloads = map(Path, (paths["mods"], paths["downloads"]))
        downloads.mkdir()
        (b / "modlist.txt").write_bytes(b"-Higher\n+Lower\n")
        name = "Особый архив.zip"
        exact = downloads / name
        payload = bytes(range(256)) * 2049
        exact.write_bytes(payload)
        archive = downloads / "archive.zip"
        archive.write_bytes(payload)
        meta = downloads / (name + ".meta")
        installed = mods / "Higher" / "meta.ini"
        installed.parent.mkdir()
        general = "\ufeff[General]\nmodID=12\nfileID=11\ninstalled=true\nuninstalled=true\nremoved=true\n"
        identity = f'[General]\ninstallationFile="d:\\else\\{name}"\nmodid=12\n[installedFiles]\n1\\modid=12\n'
        meta.write_text(general + "paused=true\nurl=do-not-emit\n", encoding="utf-8")
        for trailing in ("size=1\n", "1\\fileid=11\n", "size=999999999\n"):
            installed.write_text(identity + trailing, encoding="utf-8")
            result = compare(root, mode="downloads")
            assert result["incompleteIdentities"] == ["Higher"] and b"do-not-emit" not in encode(result)
            row = result["archives"][-1]
            assert row["downloadState"] == "paused" and row["hidden"] and row["statusMismatch"] is None
            assert row["matches"][0]["enabled"] == {a.name: True, b.name: False}
        other = mods / "Lower"
        other.mkdir()
        (other / "meta.ini").write_text(identity.replace(name, "other.7z") + "size=1\n1\\fileid=11\n",
                                        encoding="utf-8")
        installed.write_text(identity + "size=1\n1\\fileid=25\n", encoding="utf-8")
        meta.write_text(general, encoding="utf-8")
        result = compare(root, mode="downloads", archives=[name.upper(), "archive.zip", "no.rar"])
        assert result["identicalArchives"] == [[name, "archive.zip"]]
        assert result["issues"] == [{"archive": "no.rar", "reason": "not-found"}]
        assert result["archives"][0]["sha256"] == sha256(payload).hexdigest()
        assert [i["evidence"] for i in result["archives"][0]["matches"]] == ["conflict", "idsOnly"]
        installed.write_text(identity + "size=1\n1\\fileid=11\n", encoding="utf-8")
        row = compare(root, mode="downloads", archives=[name])["archives"][0]
        assert row["matches"][0]["evidence"] == "nameAndIds" and row["statusMismatch"]
        meta.write_text(general + "paused=invalid\n", encoding="utf-8")
        assert not compare(root, mode="downloads")["complete"]
        meta.write_bytes(b"gameName=\xff")
        assert compare(root, mode="downloads")["issues"][0]["reason"] == "metadata-unreadable"
        job = dict(instance=str(root), roots=paths)
        for invalid in ([], ["..\\A.zip"], ["a.7z", "A.7Z"], ["video.exe"], ["CON.7z"], [1]):
            invoke(dict(job, request=dict(mode="downloads", archives=invalid)), reject=True)
        check_mutation(root, lambda: None, 0, pins=True)
        check_mutation(root, lambda: archive.write_bytes(payload[::-1]), 1, pins=True)
        check_mutation(root, lambda: (downloads / "archive.zip.meta").write_bytes(b"new"), 1, pins=True)
    print("Download identity, incomplete IDs, state, privacy, streamed hashes and pin changes OK")


def downloads():
    saved = compare(instance, mode="saved")
    result = compare(instance, mode="downloads", previous=saved)
    names = [r["archive"] for r in result["archives"] if r["bytes"] < 500000][:128]
    if names:
        compare(instance, mode="downloads", archives=names)
    print(instance.name, len(result["archives"]), "archives", len(names), "payload hashes",
          sha256(encode(result)).hexdigest(), flush=True)


def project():
    report = compare(instance, mode="saved")
    for view in ("physical", "vfs"):
        paths = ["Data/Skyrim.esm", "Data/UPDATE.esm", "Data/Dawnguard.esm", r"Data\Update.esm",
                 "Data/SkyrimVR.esm", "Data/SKSE/plugins/activeragdoll.dll",
                 "Data/meshes/actors/character/behaviors/0_master.hkx",
                 "Data/Root/OpenVR_API.dll" if view == "vfs" else "Root/openvr_api.dll"]
        projection = compare(instance, mode="project", paths=paths, previous=report, view=view)
        print(instance.name, view, len(projection["profiles"]), "profiles", projection["sources"], "layers",
              projection["physicalFiles"], "files", sha256(encode(projection)).hexdigest(), flush=True)


if __name__ == "__main__":
    if "--fixtures-only" not in sys.argv:
        saved()
    if "--fixtures" in sys.argv or "--fixtures-only" in sys.argv:
        synthetic()
        game_fixtures()
        project_fixtures()
        downloads_fixtures()
    if "--project" in sys.argv:
        project()
    if "--downloads" in sys.argv:
        downloads()
