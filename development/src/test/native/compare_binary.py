"""Compare the bounded native binary readers with the installed Python readers."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from struct import pack
import subprocess
import sys
import zlib

exe, instance = map(lambda p: Path(p).resolve(), sys.argv[1:3])
sys.path.insert(0, str(instance / "plugins/mo2aibridge/research"))
from mo2aibridge_research import saved_profiles
from mo2aibridge_research.compatibility import archives, members, records


@contextmanager
def session():
    env = dict(os.environ, PATH=str(instance) + os.pathsep + str(instance / "dlls") +
               os.pathsep + os.environ["PATH"], TEMP=str(exe.parent), TMP=str(exe.parent))
    with subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as proc:
        def ask(**request):
            proc.stdin.write(json.dumps(request).encode() + b"\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline())
        try:
            yield ask
        finally:
            proc.stdin.close()
            assert proc.wait(10) == 0


def compression(ask):
    for content in (b"", bytes(range(256)) * 100, b"x" * 99999):
        expected = dict(size=len(content), sha256=sha256(content).hexdigest())
        for kind, bits in [("zlib", 15), ("deflate", -15)]:
            payload = zlib.compress(content, wbits=bits)
            assert ask(kind=kind, hex=payload.hex(), size=len(content)) == expected
            for bad in (payload[:-1], payload + b"x", payload * 2):
                assert "error" in ask(kind=kind, hex=bad.hex(), size=len(content))
            assert "error" in ask(kind=kind, hex=payload.hex(), size=len(content) + 1)
            if content:
                assert "error" in ask(kind=kind, hex=payload.hex(), size=len(content) - 1)
    def block(payload, raw=False):
        return pack("<I", len(payload) | (int(raw) << 31)) + payload
    def frame(length, blocks, flags=64):
        return pack("<IIBBB", length, 0x184D2204, flags, 64, 0) + blocks + bytes(4)
    shared = block(b"xyz", True) + block(b"\x02\x03\x00")
    for entry in (frame(9, shared), frame(9, shared, 96), frame(12, block(b"\x17a\x01\x00")),
                  frame(8, block(b"\x04\x00\x00")), frame(2, block(b"\xf0")), frame(4, block(b"\x01\x00")),
                  frame(2, block(b"\x20x")), frame(2, block(b"abc", True)), frame(0, b"") + b"trailing"):
        actual = ask(kind="member", version=105, hex=entry.hex())
        try:
            data = members.decode(entry, 105, 64 << 20)
            expected = dict(size=len(data), sha256=sha256(data).hexdigest())
        except ValueError as exc:
            expected = dict(error=str(exc))
        assert expected == actual, (expected, actual)
    print("zlib, raw DEFLATE, LZ4 blocks, overlap and invalid lengths OK", flush=True)


def file_request(path):
    stat = path.stat()
    return dict(path=str(path), size=stat.st_size, time=stat.st_mtime_ns)


def compare_archive(ask, path):
    args = file_request(path)
    report = ask(kind="archive", **args)
    with records.mapped(dict(args, modifiedNs=args["time"])) as blob:
        table = archives.index(blob)
        proof = sha256()
        for key, desc in table.items():
            proof.update((key + "\0").encode())
            for field in desc:
                proof.update((str(int(field)) + "\0").encode())
        assert report.get("count") == len(table) and report["sha256"] == proof.hexdigest(), (path, str(report)[:140])
        step = max(1, len(table) // 8)
        expected = []
        for key in list(table)[::step]:
            if table[key][1] <= 2 << 20:
                data = archives.member(blob, table[key])
                expected.append(dict(key=key, size=len(data), sha256=sha256(data).hexdigest()))
        assert expected == report["samples"], path
    return len(table), len(expected)


if __name__ == "__main__":
    with session() as ask:
        compression(ask)
        if "--archives" in sys.argv:
            data = Path(saved_profiles.layout(instance)["paths"]["game"]) / "Data"
            total = names = samples = 0
            for path in sorted(data.glob("*.bsa")):
                n, m = compare_archive(ask, path)
                total += 1
                names += n
                samples += m
            assert total and names and samples
            print(data.name, total, "BSA", names, "member descriptors", samples, "SHA-256 samples OK", flush=True)
