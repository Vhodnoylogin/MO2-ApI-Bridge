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
    doc = doc.replace("each server start issues a second,\nindependent token", "each server start also issues an\nindependent token")
    doc = doc.replace("as `research` or `full`. Normal shutdown removes both files.",
                      "as `research`, `observer` or `full`. Normal shutdown removes the issued files.")
    doc = doc.replace("Both credentials keep their existing scopes.", "Credential scopes apply to the combined result.")
    doc = doc.replace("If the Qt check times out, the combined response retains the instance\nidentity and sets `ping.ok=false`.",
                      "A timeout or missing health response leaves readiness unknown.")
    doc = doc.replace("| GET /operations |",
                      "| GET /launch/status | R | operationId, expectedInstance, expectedServerBootId, "
                      "expectedProfile, leaseId | [active leased launch](#read-only-queue-observation) |\n"
                      "| GET /operations |")
    doc = doc.replace("id or jobId | tracked operation",
                      "id, jobId or [bound client lookup](#a-post-reply-was-lost) | tracked operation")
    start = doc.index("For `pythonUnavailable`")
    end = doc.index("extension. Check ", start)
    doc = doc[:start] + (
        "The native Research worker runs as a separate Windows x64 process. "
        "Install the matching native files with MO2 closed. Keep one edition of each "
        "plugin. A missing or incompatible add-on leaves the base API available.\n"
        "`version` and `manifestSha256` identify the installed\n"
    ) + doc[end:]
    old = next(line for line in doc.splitlines() if line.startswith("The profile file and its backup"))
    doc = doc.replace(old, "The native writer keeps one verified copy in "
                      "`runtime/MO2ApIBridge/order-recovery`. `file.backup` points to that copy. "
                      "Keep it until you have checked the resulting profile. "
                      "Bridge does not replace MO2's own .bak file.")
    location = """The immutable `plugins/mo2aibridge/runtime-layout.json` describes this layout.
For `mo2-bridge/runtime/1`, use `<MO2>/runtime/MO2ApIBridge/` beside `plugins`.
This directory contains `mo2aibridge-config.json`, private connection files
and the optional resource registry. The token suffix is `-<port>` only
when the bound port differs from the requested one. Use the MO2 setting
if it is nonzero, otherwise the JSON port. Never copy or log tokens.
Scratch extraction uses `scratch`. The default export destination is
`vfs-export`. Keep explicit exports outside game and manager content.
Game-test results belong to the requesting client in its own run directory.

"""
    doc = doc.replace("Connect to `127.0.0.1`", location + "Connect to `127.0.0.1`", 1)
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
