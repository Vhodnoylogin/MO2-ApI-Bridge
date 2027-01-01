"""Stage the two native packages from verified Windows x64 build outputs only."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import native_api
import pack

ROOT = Path(pack.ROOT)
MAIN = ROOT / "development/src/main"
DOCS = ROOT / "development/docs/native"
HOST = ROOT / "target/native"
ADDON = ROOT / "target/native-research"
DATA = "mo2aibridge/"
RESEARCH = DATA + "research/"
BRIDGE = "mo2aibridge-native.dll"
INSTALLER = "mo2aibridge-installer.dll"
MENU = "mo2aibridge-research.dll"
WORKER = "research_worker.exe"
LOCALES = ("en", "ru")
CATALOGS = ("diagnostics", "errors", "http", "lifecycle", "modremove",
            "nativeinstall", "operations", "order", "plugin", "research", "updates")


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def image(path):
    raw = pack.source_bytes(path)
    if len(raw) >= 512 and len(raw) <= 64 << 20 and raw[:2] == b"MZ":
        offset, = struct.unpack_from("<I", raw, 60)
        if offset >= 64 and offset + 26 <= len(raw) and raw[offset:offset + 6] == b"PE\0\0d\x86":
            flags, kind = struct.unpack_from("<HH", raw, offset + 22)
            if kind == 0x20B and (flags & 2) and bool(flags & 0x2000) == (path.suffix == ".dll"):
                return raw
    raise ValueError("Expected a Windows x64 image of the requested type: " + path.name)


def catalogs():
    """Never walk a user's installed translations or include Python setup hints."""
    files, english = {}, {}
    for language in LOCALES:
        for name in CATALOGS:
            leaf = f"locale/{language}/{name}.json"
            values = json.loads(pack.text(MAIN / "plugin_mo2aibridge" / leaf))
            values.pop("research.python", None)
            if not all(isinstance(text, str) for text in values.values()):
                raise ValueError("Invalid catalog " + leaf)
            keys = {key for key in values if not key.startswith("#")}
            if keys != english.setdefault(name, keys):
                raise ValueError("Missing translation in " + leaf)
            files[DATA + leaf] = json_bytes(values)
    return files


def inventory(paths):
    return {name: sha(value) for name, value in sorted(paths.items())}


def build():
    host = {name: image(HOST / name) for name in (BRIDGE, INSTALLER)}
    host.update(catalogs())
    for name in ("README.md", "README.ru.md"):
        host[DATA + name] = pack.text(DOCS / name)
    manual = native_api.manual().encode()
    if manual != pack.text(HOST / "API.md"):
        raise ValueError("Outdated native API manual. Rebuild the native host.")
    version = manual.partition(b"\n")[0].removeprefix(b"# MO2 API Bridge ").decode("ascii")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-z0-9.-]+)?", version):
        raise ValueError("Invalid build version")
    host[DATA + "API.md"] = manual
    host[DATA + "runtime-layout.json"] = pack.text(MAIN / "native/runtime-layout.json")
    host[DATA + "AGENTS.md"] = pack.text(MAIN / "plugin_mo2aibridge/AGENTS.md")
    research = {MENU: image(HOST / MENU), RESEARCH + WORKER: image(ADDON / WORKER),
                RESEARCH + "README.md": pack.text(DOCS / "RESEARCH.md")}
    for files, folder in ((host, DATA), (research, RESEARCH)):
        files[folder + "LICENSE"] = pack.text(ROOT / "LICENSE")
        files[folder + "NOTICE.md"] = pack.text(DOCS / "NOTICE.md")
    # Keep worker paths relative to its own directory. A separate table
    # describes the optional Qt menu plugin at the top of plugins/.
    digest = inventory(research)
    manifest = dict(extension="research", protocolVersion=2, version=version,
                    target="windows-x64", worker=WORKER, menu={MENU: digest.pop(MENU)},
                    sha256={name.removeprefix(RESEARCH): value for name, value in digest.items()})
    research[RESEARCH + "manifest.json"] = json_bytes(manifest)
    host[DATA + "native-manifest.json"] = json_bytes(dict(
        component="bridge", version=version, target="windows-x64", sha256=inventory(host)))
    return {f"mo2aibridge-{version}-windows-x64.7z": host,
            f"mo2aibridge-research-{version}-windows-x64.7z": research}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seven-zip", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "target/native-packages")
    args = parser.parse_args()
    seven = args.seven_zip.resolve(strict=True)
    if not stat.S_ISREG(pack.checked_mode(seven)) or seven.name.casefold() != "7z.exe":
        raise ValueError("Provide a trusted 7z.exe")
    packages = build()
    directory = args.output.resolve()
    directory.mkdir(exist_ok=True, parents=True)
    for name, content in packages.items():
        archive = pack.write_7z(directory, name, "", content, str(seven))
        print(sha(archive.read_bytes()), archive.name, len(content), "files")


if __name__ == "__main__":
    main()
