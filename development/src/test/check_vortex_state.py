"""Set up, then re-open, a disposable Vortex 2.9.1 settings store.

Only Vortex's own --get/--set modes are used. This is a fixture builder,
not a launcher or an extension. No deployment, manager UI or game session.
"""
from argparse import ArgumentParser
from hashlib import file_digest
import json
import os
from pathlib import Path
import stat
import subprocess
import winreg


VERSION = "2.9.1"
IMAGES = {
    "Vortex.exe": "d93fbf17b44afd6b9ae721b95deb7372e0cab59e19d60f7f64d7b41d3251adbe",
    "resources/app.asar": "ec3a29d58ea65a1ca84e456742c894a19efe96920a6710063d221d451a26d59a",
}
SUBDIRS = ("state", "roaming", "local", "home", "temp", "downloads",
           "staging/skyrimse", "staging/skyrimvr")


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def reparse(path):
    return bool(path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def isolated_tree(root):
    require(root.is_dir() and root.resolve(strict=True) == root and not reparse(root),
            "Expected a private physical directory")
    for entry in root.rglob("*"):
        require(not reparse(entry), "Linked objects are not allowed in the fixture")
        if entry.is_file():
            require(entry.stat().st_nlink == 1, "Unexpected hard link in fixture")


def no_vortex():
    listing = subprocess.check_output(
        [Path(os.environ["SystemRoot"]) / "System32/tasklist.exe",
         "/FO", "CSV", "/NH"],
        timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    require(b'"vortex.exe",' not in listing.lower() and f',"{os.getpid()}",'.encode() in listing,
            "Cannot establish that all other Vortex sessions are closed")


def associations():
    rows = []
    for root, prefix in ((winreg.HKEY_CLASSES_ROOT, ""),
                         (winreg.HKEY_CURRENT_USER, "Software\\Classes\\")):
        for scheme in ("nxm", "nxm-protocol"):
            try:
                with winreg.OpenKey(root, prefix + scheme + r"\shell\open\command") as key:
                    rows.append(winreg.QueryValueEx(key, None))
            except FileNotFoundError:
                rows.append(None)
    return rows


def observe(game_roots):
    """Keep evidence in memory only. Never traverse links in a personal tree."""
    home = Path(os.environ["USERPROFILE"])
    local = Path(os.environ["LOCALAPPDATA"])
    stores = [Path(os.environ[v]) / "Vortex" for v in ("APPDATA", "LOCALAPPDATA", "ProgramData")]
    documents = [p / name for p in (home / "Documents/My Games", local)
                 for name in ("Skyrim Special Edition", "Skyrim VR")]
    files = {}
    def collect(path, recurse=False, hash_contents=False):
        if not path.exists():
            files[path] = None
            return
        if reparse(path):
            files[path] = path.lstat().st_mtime_ns
            return
        if path.is_file():
            st = path.stat()
            files[path] = (st.st_ino, st.st_mtime_ns, st.st_size, digest(path) if hash_contents else None)
        elif path.is_dir():
            files[path] = sorted(x.name for x in path.iterdir())
            for child in path.iterdir():
                if recurse or (not reparse(child) and child.is_file()):
                    collect(child, recurse, hash_contents)
    for store in stores:
        collect(store, hash_contents=True)
        collect(store / "state.v2", True, True)
        for game in ("skyrimse", "skyrimvr"):
            collect(store / game / "profiles", True, True)
    for folder in documents:
        collect(folder, hash_contents=True)
        collect(folder / "Saves", True)
    for game in game_roots:
        collect(game, True)
    return associations(), files


def configuration(root):
    return {
        "settings.nexus.associateNXM": False,
        "settings.update.channel": "none",
        "settings.downloads.path": str(root / "downloads"),
        "settings.mods.installPath.skyrimse": str(root / "staging/skyrimse"),
        "settings.mods.installPath.skyrimvr": str(root / "staging/skyrimvr"),
    }


def invoke(exe, root, arguments):
    # Vortex's main.ts reads these before setting up its own logs. The
    # explicit --user-data also selects the CLI state store.
    isolated_tree(root)
    no_vortex()
    env = dict(os.environ, VORTEX_E2E="1", VORTEX_E2E_HEADLESS="1",
               ELECTRON_USERDATA=str(root / "state"), ELECTRON_APPDATA=str(root / "roaming"),
               APPDATA=str(root / "roaming"), LOCALAPPDATA=str(root / "local"),
               TEMP=str(root / "temp"), TMP=str(root / "temp"),
               HOME=str(root / "home"), USERPROFILE=str(root / "home"))
    proc = subprocess.run([exe, "--user-data", str(root / "state"), *arguments],
                          env=env, cwd=root, timeout=45, capture_output=True,
                          creationflags=subprocess.CREATE_NO_WINDOW,
                          startupinfo=subprocess.STARTUPINFO(
                              dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=subprocess.SW_HIDE))
    require(proc.returncode == 0, f"Private Vortex CLI exit {proc.returncode}")
    isolated_tree(root)
    no_vortex()
    return proc.stdout.decode("utf-8", errors="strict").splitlines()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("create", "verify"))
    parser.add_argument("application", type=Path, help="Directory containing Vortex.exe")
    parser.add_argument("instance", type=Path, help="New directory within a private test workspace")
    parser.add_argument("--observe-game", type=Path, action="append", default=[],
                        help="Optional real game directory to check for changes, never passed to Vortex")
    args = parser.parse_args()
    app = args.application.resolve(strict=True)
    exe = app / "Vortex.exe"
    for filename, expected in IMAGES.items():
        require(digest(app / filename) == expected, "Vortex build changed. Review isolation first.")
    game_roots = [game.resolve(strict=True) for game in args.observe_game]
    root = args.instance.absolute()
    require(root.parent.is_dir() and root.parent.resolve(strict=True) == root.parent,
            "Create a physical workspace parent first")
    forbidden = [app, *game_roots]
    forbidden += [Path(os.environ[name]).resolve() for name in ("APPDATA", "LOCALAPPDATA", "ProgramData")]
    require(not any(root.is_relative_to(folder) or folder.is_relative_to(root) for folder in forbidden),
            "Use a separate test workspace")
    marker = root / "bridge-lab.json"
    identity = {"purpose": "bridge-vortex-settings/1", "version": VERSION, "instance": str(root)}
    settings = configuration(root)
    no_vortex()
    before = observe(game_roots)
    try:
        if args.mode == "create":
            root.mkdir(exist_ok=False)
            for sub in SUBDIRS:
                (root / sub).mkdir(parents=True, exist_ok=False)
            # Vortex 2.9.1 on Windows can exit before app initialization
            # when several quoted paths are passed to the same --set call.
            for key, value in settings.items():
                arguments = ["--set", key + "=" + json.dumps(value)]
                require("changed" in invoke(exe, root, arguments), f"Failed to initialize {key}")
        else:
            isolated_tree(root)
            require(json.loads(marker.read_bytes()) == identity, "Wrong instance")
        require((root / "state/state.v2/CURRENT").is_file(), "Expected an independent Vortex state store")
        require(all((root / name).is_dir() for name in SUBDIRS), "Fixture directory missing")
        arguments = []
        for key in settings:
            arguments.extend(["--get", key])
        values = {}
        for line in invoke(exe, root, arguments):
            key, sep, value = line.partition(" = ")
            if sep and key in settings:
                require(key not in values, "Ambiguous Vortex response")
                values[key] = json.loads(value)
        require(values == settings and values.get("settings.nexus.associateNXM") is False,
                "Unexpected Vortex settings or paths")
    finally:
        after = observe(game_roots)
        require(before[0] == after[0], "NXM association changed. Inspect before continuing.")
        require(before[1] == after[1], "A monitored file changed. Inspect before continuing.")
    if args.mode == "create":
        with marker.open("x", encoding="utf-8") as stream:
            json.dump(identity, stream, indent=2, ensure_ascii=False)
    print(f"Vortex {VERSION} {args.mode} OK, {len(settings)} settings verified, "
          f"{len(after[1])} filesystem observations and NXM handlers unchanged")


if __name__ == "__main__":
    main()
