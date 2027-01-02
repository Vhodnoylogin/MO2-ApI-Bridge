"""Test the native pair from the original 7z files in disposable plugin directories."""
import argparse
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
import pack_native as pkg

PREVIOUS = {
    "mo2aibridge-2.7.0.7z": "9b371414884667e50aa36c6e96ba966a3527e903707f7640e056b1d3215cf68d",
    "mo2aibridge-research-2.7.0-windows-x64.7z": "571435080b687c737b5d270cff639b0d7189a5cf9c4d1040f5dbe1de42c7eb6d",
}
CONFIG = "mo2aibridge/mo2aibridge-config.json"
REGISTRY = "mo2aibridge/environment-resources.json"
TEST_CONFIG = b'{"port":21263, "researchPython":"unused", "otherSetting":45}\r\n'


def inventory(root):
    files = {}
    for path in root.rglob("*"):
        mode = pkg.pack.checked_mode(path)
        if stat.S_ISDIR(mode):
            continue
        assert stat.S_ISREG(mode)
        name = path.relative_to(root).as_posix()
        files[name] = pkg.sha(path.read_bytes())
    assert len(files) == len({name.casefold() for name in files})
    return files


def extract(seven, archive, destination, digest):
    assert pkg.sha(archive.read_bytes()) == digest, archive.name
    subprocess.run([seven, "x", "-bso0", "-aos", str(archive.resolve())], check=True,
                   cwd=destination, creationflags=subprocess.CREATE_NO_WINDOW)


def check_manifest(host, addon):
    assert not (host.keys() & addon.keys())
    all_paths = {**host, **addon}
    assert {k for k in all_paths if not k.startswith(pkg.DATA)} == {
        pkg.BRIDGE, pkg.INSTALLER, pkg.MENU}
    assert {k for k in all_paths if k.endswith((".exe", ".dll"))} == {
        pkg.BRIDGE, pkg.INSTALLER, pkg.MENU, pkg.RESEARCH + pkg.WORKER}
    assert all(k.endswith((".json", ".dll", ".exe", ".md", "/LICENSE")) for k in all_paths)
    assert not any("token" in k.lower() or "config" in k.lower() or "python" in k.lower() for k in all_paths)
    assert REGISTRY not in all_paths
    assert json.loads(host[pkg.DATA + "runtime-layout.json"]) == dict(
        schema="mo2-bridge/runtime/1", directory="runtime/MO2ApIBridge")
    manual = host[pkg.DATA + "API.md"].decode("utf-8")
    assert len(manual.encode()) <= 1 << 20
    for name in ("API.md", "AGENTS.md"):
        source = pkg.MAIN / "plugin_mo2aibridge" / name
        assert host[pkg.DATA + name] == source.read_bytes().replace(b"\r\n", b"\n"), name
    assert manual == pkg.native_api.manual()
    for route in ("GET /launch/status", "GET /environment", "POST /environment/prepare", "POST /environment/checkpoint",
                  "POST /environment/restore"):
        assert manual.count("| " + route + " |") == 1
    assert "environment-results" not in manual and "lease-save-pairs/1" not in manual
    for key in ("observer-mo2aibridge-token.txt", "route-operation/1", "manager-reservation/1",
                "lease-process/1", "bound-launch/1", "mo2CreationTimeText", "creationTimeText",
                "observerAccess", "X-Bridge-Access: observer", "operationNotObserved",
                "<!-- model:prepare -->", "<!-- model:run -->", "<!-- model:restore -->",
                "runtime-layout.json", "runtime/MO2ApIBridge", "environmentRequirements",
                "environmentConfigProtection", "environmentOriginalSaves", "environmentProbeCheck",
                "environmentSourceDevBench", "client-save-pairs/2", "saveReceipt", "clientReceiptAccepted",
                "environmentOwnedSaves", "environmentActivationHand", "environmentStagedPlugins",
                "environmentDevBenchConfig", "devbench-config.original", "registered-json/1",
                "environmentVrCalibration", "environmentScreenshots", "environmentResources", "fileWatchdogSort",
                "fileWatchdogRefused", "launch.fileWatchdog", "evidence.fileWatchdogRun"):
        assert key in manual
    assert not any(k.startswith(pkg.RESEARCH) for k in host)
    assert all(k == pkg.MENU or k.startswith(pkg.RESEARCH) for k in addon)
    guide = host[pkg.DATA + "AGENTS.md"].decode("utf-8")
    assert "GET /launch/status" in guide and "operationLookup" in guide
    assert guide.startswith("# MO2 API Bridge guide for AI agents\n\n## Another MO2 instance blocks launch\n")
    assert 'fileWatchdogSort="fw-sort/1"' in guide and "launch.fileWatchdog" in guide
    assert all(term in guide for term in ("standing permission", "regular play instance", "Never force termination",
                                          "expectedBirth", "expectedDownloadSeq", "expectedTickMs", "canLaunch=true"))
    assert not any("\u0400" <= c <= "\u04ff" for c in guide) and "D:\\" not in guide
    for name in ("API.md", "README.md", "README.ru.md"):
        assert b"](AGENTS.md)" in host[pkg.DATA + name]
    base = json.loads(host[pkg.DATA + "native-manifest.json"])
    research = json.loads(addon[pkg.RESEARCH + "manifest.json"])
    assert base["version"] == research["version"]
    assert base["target"] == research["target"] == "windows-x64"
    assert research["protocolVersion"] == 2 and research["worker"] == pkg.WORKER
    assert research["menu"] == {pkg.MENU: pkg.sha(addon[pkg.MENU])}
    assert base["sha256"] == {k: pkg.sha(v) for k, v in host.items() if k != pkg.DATA + "native-manifest.json"}
    assert research["sha256"] == {
        k.removeprefix(pkg.RESEARCH): pkg.sha(v) for k, v in addon.items()
        if k not in {pkg.MENU, pkg.RESEARCH + "manifest.json"}}
    assert host[pkg.DATA + "LICENSE"] == addon[pkg.RESEARCH + "LICENSE"]
    assert all(b"research.python" not in content for k, content in host.items() if "/locale/" in k)


def check(directory, seven, previous=None):
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    packages = pkg.build()
    (primary, host), (optional, addon) = packages.items()
    check_manifest(host, addon)
    with tempfile.TemporaryDirectory(dir=pkg.ROOT / "target", prefix="native-check-") as work:
        root = Path(work)
        plugins = root / "plugins"
        plugins.mkdir()
        original = {}
        if previous is not None:
            for name, sha in PREVIOUS.items():
                extract(seven, previous / name, plugins, sha)
            assert (plugins / pkg.DATA / "__init__.py").is_file()
            assert (plugins / pkg.RESEARCH / "manifest.json").is_file()
            (plugins / CONFIG).write_bytes(TEST_CONFIG)
            original = inventory(plugins)
            (plugins / pkg.DATA).rename(root / "previous")
            assert inventory(plugins) == {}
        runtime = root / "runtime/MO2ApIBridge"
        runtime.mkdir(parents=True)
        hashes = {}
        for name, files in packages.items():
            rebuilt = pkg.pack.write_7z(root, name, "", files, str(seven))
            hashes[name] = pkg.sha(rebuilt.read_bytes())
            extract(seven, directory / name, plugins, hashes[name])
            if name == primary:
                assert inventory(plugins) == pkg.inventory(host)
                (runtime / Path(CONFIG).name).write_bytes((root / "previous" / Path(CONFIG).name).read_bytes()
                                               if previous else TEST_CONFIG)
            print(name, hashes[name], "reproducible", len(files))
        config = b'{"schema":"mo2-environment-resources/1","entries":[]}\r\n'
        (runtime / Path(REGISTRY).name).write_bytes(config)
        settings = {Path(CONFIG).name: pkg.sha(TEST_CONFIG), Path(REGISTRY).name: pkg.sha(config)}
        assert inventory(runtime) == settings
        assert inventory(plugins) == {**pkg.inventory(host), **pkg.inventory(addon)}
        (plugins / pkg.RESEARCH).rename(root / "addon")
        (plugins / pkg.MENU).rename(root / "menu")
        assert inventory(plugins) == pkg.inventory(host)
        extract(seven, directory / optional, plugins, hashes[optional])
        assert inventory(plugins) == {**pkg.inventory(host), **pkg.inventory(addon)}
        # Model an edition switch with the main archive installed in a clean
        # plugin directory. Mutable files survive outside the replaced tree.
        plugins.rename(root / "prior-native")
        plugins.mkdir()
        extract(seven, directory / primary, plugins, hashes[primary])
        extract(seven, directory / optional, plugins, hashes[optional])
        assert inventory(runtime) == settings
        assert inventory(plugins) == {**pkg.inventory(host), **pkg.inventory(addon)}
        if original:
            plugins.rename(root / "native")
            plugins.mkdir()
            (root / "previous").rename(plugins / pkg.DATA)
            assert inventory(plugins) == original
            print("2.7.0 upgrade and rollback", len(original), "original files unchanged")
        print("main only, add, remove and reinstall Research, clean native switch, preserved settings and registry")
    return hashes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seven-zip", type=Path, required=True)
    parser.add_argument("--packages", type=Path, default=pkg.ROOT / "target/native-packages")
    parser.add_argument("--previous", type=Path, help="Original pair of 2.7.0 archives")
    args = parser.parse_args()
    check(args.packages.resolve(strict=True), args.seven_zip.resolve(strict=True), args.previous)
