"""Compare the entire public compatibility/1 object with installed Research.

No results are written, and only the native worker subprocess is launched.
Supply a specific saved profile or omit it to compare the ordered multi-profile job.
"""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_generators import difference
from compare_worker import encode, env, exe, fixture, instance, invoke, ref, worker


def peak_memory(process):
    """Read retained Windows peak counters from the same process handle, even after exit."""
    import ctypes as ct
    from ctypes.wintypes import BOOL, DWORD, HANDLE

    class Counters(ct.Structure):
        _fields_ = [("size", DWORD), ("faults", DWORD), ("working_peak", ct.c_size_t),
                    ("other", ct.c_size_t * 6), ("commit_peak", ct.c_size_t)]

    read = ct.WinDLL("kernel32", use_last_error=True).K32GetProcessMemoryInfo
    read.argtypes = HANDLE, ct.POINTER(Counters), DWORD
    read.restype = BOOL
    data = Counters()
    if not read(int(process._handle), ct.byref(data), ct.sizeof(data)):
        raise ct.WinError(ct.get_last_error())
    assert data.working_peak and data.commit_peak
    return data.working_peak, data.commit_peak


def compatibility(message, *, reference=False):
    command = [sys.executable, "-I", "-B", "-S", "-X", "utf8", worker.__file__] if reference else [exe]
    start = perf_counter()
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) as p:
        try:
            stdout, stderr = p.communicate(encode(message) + b"\n", timeout=1800)
        except BaseException:
            p.kill()
            p.wait()
            raise
        elapsed = perf_counter() - start
        if "--benchmark" in sys.argv:
            ram, commit = peak_memory(p)
            print("python" if reference else "native", f"{elapsed:.3f}s",
                  "peak working set", ram, "peak commit", commit, flush=True)
    frames = stdout.splitlines(keepends=True)
    if p.returncode or stderr or len(frames) < 2:
        raise AssertionError((p.returncode, stderr[:256], stdout[-512:]))
    assert len(stdout) <= 64 << 20
    reports = []
    for index, line in enumerate(frames):
        assert len(line) <= 16 << 20 and line.endswith(b"\n")
        decoded = json.loads(line)
        if index + 1 == len(frames):
            assert list(decoded) == ["result"]
            result = decoded["result"]
        else:
            assert list(decoded) == ["profile"]
            reports.append(decoded["profile"])
    assert result["profiles"] == [r["profile"] for r in reports]
    assert len(set(result["profiles"])) == len(reports)
    result["profiles"] = reports
    return result


def identical(expected, actual):
    expected = json.loads(encode(expected))
    if encode(expected) == encode(actual):
        return
    for k in set(expected) | set(actual):
        if k != "profiles" and expected.get(k) != actual.get(k):
            print(difference(expected.get(k), actual.get(k), k), flush=True)
    for a, b in zip(expected["profiles"], actual["profiles"]):
        if a == b:
            continue
        print(a["profile"], flush=True)
        for k, value in a.items():
            if value != b.get(k):
                print(difference(value, b.get(k), k), flush=True)
        if a["findings"] != b["findings"]:
            for left, right in [(a, b), (b, a)]:
                delta = Counter(map(encode, left["findings"])) - Counter(map(encode, right["findings"]))
                print("unmatched", Counter(json.loads(row)["rule"] for row in delta), list(delta)[:1][0][:300]
                      if delta else "order only", flush=True)
    raise AssertionError("Different compatibility evidence")


def check(folder, profile=None, previous=None):
    request = dict(mode="compatibility")
    if profile:
        request["profile"] = profile
    msg = dict(instance=str(folder), roots=ref.layout(folder)["paths"], request=request, previous=previous)
    start = perf_counter()
    report = compatibility(msg)
    middle = perf_counter()
    proof = encode(report)
    print(folder.name, f"native {middle-start:.2f}s", report["readComplete"], len(proof),
          sha256(proof).hexdigest(), flush=True)
    for row in report["profiles"]:
        stats = row["observed"]
        print(row["profile"], stats["active"], stats["masters"], row["counts"], flush=True)
    expected = compatibility(msg, reference=True) if "--benchmark" in sys.argv else worker.analyze(**msg)
    print(folder.name, f"reference {perf_counter()-middle:.2f}s", sha256(encode(expected)).hexdigest(), flush=True)
    identical(expected, report)
    print("Full compatibility parity", len(report["profiles"]), flush=True)
    return report


def fixtures():
    with fixture() as (root, first, second, ini):
        paths = ref.layout(root)["paths"]
        mods, downloads = map(Path, (paths["mods"], paths["downloads"]))
        for layer in ("Higher", "Lower", "Disabled"):
            (mods / layer).mkdir()
        downloads.mkdir()
        (mods / "Lower/meta.ini").write_bytes(b"[General]\ninstallationFile=example.zip\nversion=1\n")
        with ZipFile(downloads / "example.zip", "w", ZIP_DEFLATED) as z:
            z.writestr("Example/fomod/ModuleConfig.xml",
                       '<config><requiredInstallFiles><folder source="base" destination=""/>'
                       '</requiredInstallFiles></config>')
            z.writestr("Example/base/meshes/expected.nif", b"mesh")
        xml = mods / "Higher/meshes/physics.xml"
        xml.parent.mkdir()
        xml.with_name("skeleton.xml").write_bytes(b'<?xml version="1.0" encoding="ascii"?>\n<hkpackfile/>')
        xml.write_bytes(b"<doc>\r\n<!--\r\n\t<!--\r\nend-->\r\n</doc>")
        saved = ref.export(root)
        report = check(root, previous=saved)
        assert not report["readComplete"] and len(report["profiles"]) == 2
        only = check(root, first.name, saved)
        assert only["profiles"] == [r for r in report["profiles"] if r["profile"] == first.name]
        rules = {r["rule"]: r for r in only["profiles"][0]["findings"]}
        assert rules["xml_not_well_formed"]["examples"][0]["reason"].endswith("line 3, column 5")
        assert rules["required_install_file_unresolved"]["paths"] == ["meshes/expected.nif"]
        msg = dict(instance=str(root), roots=saved["paths"], previous=ref.export(root, profiles=[first.name]),
                   request=dict(mode="compatibility", profile=second.name))
        invoke(msg, reject=True)
        ini.write_bytes(ini.read_bytes() + b"\n; inputs changed")
        msg.update(previous=saved)
        invoke(msg, reject=True)


if __name__ == "__main__":
    if "--fixtures" in sys.argv:
        fixtures()
    else:
        check(instance, *(v for v in sys.argv[3:] if v != "--benchmark"))
