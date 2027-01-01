"""Build the native edition's HTTP manual and its pinned UIBase member list."""
from hashlib import sha256
from pathlib import Path
import re
import sys

BASE = Path(__file__).resolve().parents[1]
SRC = BASE / "src" / "main"
# UIBase 2.5.2. Hash UTF-8 source with LF newlines, ignoring an optional BOM.
# A changed header needs a new inspection before describing its ABI.
HEADERS = {
    "IOrganizer": ("imoinfo", "73d029bc848758ee15ccf3b346b722e5153b4c06183e3448bf43fcd76043796a"),
    "IModList": ("imodlist", "e5d711c42f9a12dc09e056a913970370cb48760830ed1e21971ab412683e1362"),
    "IPluginList": ("ipluginlist", "056c4a25556280a48a34d4ce38bf7843ac2ee4538daa2cf3fd40db7252b69adb"),
    "IProfile": ("iprofile", "9d3b68742363cfa071f0dc923b76570ce3b5c5d29bdf94526bc66979e8fd4bca"),
}


def declarations(folder):
    rows = []
    for interface, (file, digest) in HEADERS.items():
        code = (folder / (file + ".h")).read_text(encoding="utf-8-sig")
        if sha256(code.encode()).hexdigest() != digest:
            raise ValueError("Review changed UIBase declarations for " + interface)
        functions = re.findall(r"^\s*virtual\s+([^;(){}~]+?)\(", code, re.M)
        names = sorted({re.search(r"(\w+)$", f.strip())[1] for f in functions})
        if not names:
            raise ValueError("Missing virtual methods for " + interface)
        rows.append('{"%s", QJsonArray{"%s"}},' % (interface, '","'.join(names)))
    return "\n".join(rows) + "\n"


def manual():
    """Keep shared route semantics in one place while both editions are built."""
    config = (SRC / "native" / "host_config.h").read_text(encoding="utf-8")
    version = re.search(r'NativeVersion = "([^"]+)"', config)[1]
    doc = (SRC / "plugin_mo2aibridge" / "API.md").read_text(encoding="utf-8")
    doc = "# MO2 API Bridge " + version + "\n" + doc.partition("\n")[2]
    start = doc.index("For `pythonUnavailable`")
    end = doc.index("extension. Check ", start)
    doc = doc[:start] + (
        "The native Research worker runs as a separate Windows x64 process. "
        "Install the matching native files with MO2 closed. Keep one edition of each "
        "plugin. A missing or incompatible add-on leaves the base API available.\n"
        "`version` and `manifestSha256` identify the installed\n"
    ) + doc[end:]
    previous = "live mobase interface members, not HTTP commands"
    if doc.count(previous) != 1:
        raise ValueError("Check the interface discovery route")
    doc = doc.replace(previous, "C++ virtual method names from the pinned SDK for currently available interfaces")
    appendix = (BASE / "docs" / "native-api.md").read_text(encoding="utf-8")
    return doc.rstrip() + "\n\n" + appendix.strip() + "\n"


if __name__ == "__main__":
    sdk, output = map(Path, sys.argv[1:])
    index = declarations(sdk)
    document = manual()
    (output / "native_interfaces.inc").write_text(index, encoding="ascii", newline="\n")
    (output / "API.md").write_text(document, encoding="utf-8", newline="\n")
