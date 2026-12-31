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
from mo2aibridge_research import saved_profiles, profile_layers
from mo2aibridge_research.compatibility import archives, declarations, members, records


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


def summarize(plugin):
    h = sha256()

    def token(value):
        data = value if isinstance(value, bytes) else str(value).encode()
        h.update(pack("<I", len(data)))
        h.update(data)

    def ref(key):
        name, local = key or ("", 0)
        token(name)
        token(local)

    for key, tag in sorted(plugin.own.items()):
        token(key)
        token(int.from_bytes(tag or b"", "little"))
    for key, tag in sorted(plugin.overrides.items()):
        ref(key)
        token(int.from_bytes(tag or b"", "little"))
    ids = h.hexdigest()
    h = sha256()
    scripts = properties = 0
    for key, entry in plugin.entries.items():
        ref(key)
        token(entry.kind)
        token(int(entry.deleted))
        token(int(entry.attachments is not None))
        token(entry.editor)
        if entry.npc:
            for target in entry.npc[:3]:
                ref(target)
            token(-1 if entry.npc[3] is None else int(entry.npc[3]))
        token(len(entry.models))
        for field, path in entry.models:
            token(field)
            token(path)
        links = entry.links if entry.kind == "ARMO" else ()
        token(len(links))
        for target in links:
            ref(target)
        token(len(entry.bindings))
        for binding in entry.bindings:
            scripts += 1
            token(binding.scope)
            token(binding.name)
            token(binding.function)
            token(len(binding.properties))
            for prop in binding.properties:
                properties += 1
                token(prop.name)
                token(prop.kind)
                token(len(prop.values))
                if prop.kind in (1, 11):
                    for target, alias in prop.values:
                        ref(target)
                        token(alias)
                else:
                    for raw in prop.values:
                        token(raw)
    return dict(version=plugin.version, masters=list(plugin.masters), light=plugin.light, bad=plugin.bad_ids,
                entries=len(plugin.entries), gaps=len(plugin.gaps), partial=len(plugin.partial), scripts=scripts,
                properties=properties, ids=ids, data=h.hexdigest())


def plugins(ask):
    saved = saved_profiles.export(instance)
    index = profile_layers.build(saved)
    inputs = list(index.plugin_sources(saved["profiles"][0]["profile"]))
    entries = scripts = properties = invalid = 0
    for row in inputs:
        args = file_request(Path(row["path"]))
        actual = ask(kind="plugin", **args)
        try:
            with records.mapped(row) as blob:
                expected = summarize(records.parse(blob, row["plugin"]))
        except ValueError as exc:
            expected = {"error": str(exc)}
            invalid += 1
        if actual != expected:
            raise AssertionError((row["plugin"], {k: (v, actual.get(k)) for k, v in expected.items()
                                                  if v != actual.get(k)}))
        if actual.get("bad"):
            print(row["plugin"], "overflow", len(actual["bad"]), flush=True)
        entries += actual.get("entries", 0)
        scripts += actual.get("scripts", 0)
        properties += actual.get("properties", 0)
    index.recheck()
    print(instance.name, len(inputs), "plugins", invalid, "refusals", entries, "entries", scripts,
          "bindings", properties, "properties", flush=True)


def scripts(ask):
    saved = saved_profiles.export(instance)
    index = profile_layers.build(saved)
    files = methods = calls = alternate = 0
    for layer in index.sources(saved["profiles"][0]["profile"]):
        for (namespace, key), relative in index.entries(layer):
            if namespace != "Data" or not key.startswith("scripts/") or not key.endswith(".pex"):
                continue
            path = Path(layer["path"]) / relative
            raw = path.read_bytes()
            actual = ask(kind="pex", name=path.stem, **file_request(path))
            try:
                row = declarations.decode(raw)
                expected = dict(name=row.name, parent=row.parent, version=row.version,
                                properties=row.properties, functions=sorted(row.functions),
                                calls=sorted(map(list, row.calls)))
                methods += len(row.functions)
                calls += len(row.calls)
            except (ValueError, IndexError) as exc:
                expected = dict(error=str(exc))
            try:
                expected["layout"] = declarations.pex_layout(raw, path.stem)
                alternate += expected["layout"] != "standard"
            except (ValueError, IndexError) as exc:
                expected["layoutError"] = str(exc)
            if actual != expected:
                raise AssertionError((path, str({k: (v, actual.get(k)) for k, v in expected.items()
                                                 if v != actual.get(k)})[:300]))
            files += 1
    index.recheck()
    print(instance.name, files, "PEX", methods, "functions", calls, "call targets",
          alternate, "payload-only lengths", flush=True)


if __name__ == "__main__":
    with session() as ask:
        compression(ask)
        if "--plugins" in sys.argv:
            plugins(ask)
        if "--pex" in sys.argv:
            scripts(ask)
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
