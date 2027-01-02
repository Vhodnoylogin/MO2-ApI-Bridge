"""Build a self-contained Vortex extension from an explicit set of inputs."""
import argparse
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pack import text, checked_mode
from pack_native import image, inventory, json_bytes, sha, ROOT, MAIN

APP = ROOT / "target/vortex"
EXT = MAIN / "vortex/extension"
GUIDES = ROOT / "development/docs/vortex"
QT = "qtbase-everywhere-src-6.7.1"
SOURCE_SHA = "b7338da1bdccb4d861e714efffaa83f174dfe37e194916bfd7ec82279a6ace19"
CORE_SHA = "009c9ec26dcf18236a9213e76c7ea51c51197b943b061387e415d8651ef2ec8a"


def qt_notices(raw):
    # Take the Qt Core attribution records and their texts from the pinned
    # distribution. Do not extract the source tree into the installed plugin.
    records, licenses = {}, {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r|xz") as archive:
        for entry in archive:
            name = entry.name.removeprefix(QT + "/")
            if name.startswith("tests/"):
                break
            if not entry.isfile() or not name.startswith(("LICENSES/", "src/corelib/", "src/3rdparty/")):
                continue
            file = PurePosixPath(name)
            if file.name == "qt_attribution.json":
                data = json.loads(archive.extractfile(entry).read(), strict=False)
                for item in data if isinstance(data, list) else [data]:
                    if item.get("QDocModule") == "qtcore":
                        records[item["Id"]] = file.parent, item
            elif any(token in file.name.upper() for token in ("LICEN", "COPYING")) or name.startswith("LICENSES/"):
                licenses[name] = archive.extractfile(entry).read()
    notices = []
    for key, (parent, item) in sorted(records.items()):
        if key in ("android-gradle-wrapper", "qeventdispatcher_cf", "forkfd"):
            continue
        if "LicenseFile" in item:
            license_path = str(parent / item["LicenseFile"])
        else:
            license_path = "LICENSES/" + item["LicenseId"] + ".txt"
        notice = item.get("Copyright", "")
        if isinstance(notice, list):
            notice = "\n".join(notice)
        body = b"" if key == "sha1" else licenses[license_path]
        notices.append(f"{item['Name']} ({item['License']})\n{notice}\n".encode() + body)
    if len(notices) != 16:
        raise ValueError("Review Qt Core attributions")
    return {"LICENSES/LGPL-3.0-only.txt": licenses["LICENSES/LGPL-3.0-only.txt"],
            "LICENSES/GPL-3.0-only.txt": licenses["LICENSES/GPL-3.0-only.txt"],
            "LICENSES/QtCore-ThirdParty.txt": b"\n\n".join(notices)}


def content(raw):
    files = {"LICENSE": text(ROOT / "LICENSE"), **qt_notices(raw)}
    for name in ("index.js", "snapshot.js", "info.json"):
        files[name] = text(EXT / name)
    for name in ("README.md", "README.ru.md", "AGENTS.md", "API.md", "NOTICE.md"):
        files[name] = text(GUIDES / name)
    version = json.loads(files["info.json"])["version"]
    exe = APP / "vortex-bridge.exe"
    for name in (exe.name, "Qt6Core.dll"):
        files["bin/" + name] = image(APP / name)
    if sha(files["bin/Qt6Core.dll"]) != CORE_SHA:
        raise ValueError("Review changed Qt runtime")
    first = f"Vortex Bridge {version}".encode()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version) or files["API.md"].splitlines()[0] != b"# " + first:
        raise ValueError("Vortex manual version mismatch")
    if subprocess.check_output([exe, "--help"], timeout=10).splitlines()[0] != first:
        raise ValueError("Rebuild the Vortex executable")
    files["manifest.json"] = json_bytes(dict(component="vortex-bridge", version=version,
                                              target="windows-x64", sha256=inventory(files)))
    return f"vortex-bridge-{version}-windows-x64.zip", files


def package(dest, files):
    with zipfile.ZipFile(dest, "w") as output:
        for name, data in sorted(files.items()):
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 0
            output.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(dest) as unpack:
        if unpack.namelist() != sorted(files) or any(unpack.read(k) != v for k, v in files.items()):
            raise ValueError("Unexpected archive contents")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qt_source", type=Path)
    args = parser.parse_args()
    source = args.qt_source
    checked_mode(source)
    if source.name != QT + ".tar.xz" or source.stat().st_size != 49324536:
        raise ValueError("Provide the original Qt Base 6.7.1 source archive")
    raw = source.read_bytes()
    if sha(raw) != SOURCE_SHA:
        raise ValueError("Review changed Qt source")
    name, files = content(raw)
    out = ROOT / "target/vortex-packages"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        first = Path(temp) / name
        second = Path(temp) / "repeated.zip"
        package(first, files)
        package(second, files)
        digest = sha(first.read_bytes())
        if sha(second.read_bytes()) != digest:
            raise ValueError("Archive is not reproducible")
        companion = Path(temp) / source.name
        companion.write_bytes(raw)
        if sha(companion.read_bytes()) != SOURCE_SHA:
            raise ValueError("Qt source copy failed")
        companion.replace(out / source.name)
        print(SOURCE_SHA, source.name, "redistributable source, keep beside the extension")
        first.replace(out / name)
    print(digest, name, len(files), "files, repeated build and independent reads agree")


if __name__ == "__main__":
    main()
