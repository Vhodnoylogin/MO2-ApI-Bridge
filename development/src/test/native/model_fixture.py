"""Private fixture for the same ParallaxGen queries through the API and the UI."""
import json
from struct import pack
from urllib.parse import urlencode
from zlib import crc32

FILES = ("meshes/bridgeproof/alpha.nif", "meshes/bridgeproof/тест.nif")


def empty_model(author):
    # Distinct parseable SE headers with no geometry or texture obligations.
    return (b"Gamebryo File Format, Version 20.2.0.7\n" + pack("<IBIIIB", 0x14020007, 1, 12, 0, 100, len(author))
            + author + bytes(2 + 2 + 12 + 4))


def seed(mods):
    assert mods.name == "mods" and mods.parent.name in ("native-test-se", "native-test-vr", "data")
    assert "target" in mods.resolve().parts
    manifest = {}
    for name in FILES:
        raw = name.encode("utf-8")
        original, output = empty_model(b"original:" + raw), empty_model(b"output:" + raw)
        for layer, data in (("Disabled", original), ("Lower", output)):
            path = mods / layer / name
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("xb") as f:
                f.write(data)
        manifest[name] = dict(crc32original=crc32(original), crc32patched=crc32(output))
    with (mods / "Lower/ParallaxGen_Diff.json").open("x", encoding="utf-8") as f:
        json.dump(manifest, f)


def check(fetch, mode, report):
    scoped = mode == "compatibility"
    profile = report["profiles"][0] if scoped else report
    generators = profile["generators"] if scoped else profile
    items = generators["pg"]["manifests"][0]["differences"]
    route = ("/profiles/0/generators" if scoped else "") + "/pg/manifests/0/differences"

    def query(pointer, expected=200, **kwargs):
        return fetch("&" + urlencode(dict(select=pointer, **kwargs)), expected)

    assert sorted(row["path"] for row in items) == list(FILES)
    assert query(route, q="disabled", offset=1, limit=1)["sourceIndices"] == [1]
    query(route, 400, level="review")
    for i, row in enumerate(items):
        assert row["inputProvider"] is None and row["winnerProvider"]["source"] == "Lower"
        match, = row["originalMatches"]
        assert match["relation"] == "disabled" and match["source"] == "Disabled"
        assert match["crc32"] == crc32(empty_model(b"original:" + row["path"].encode("utf-8")))
        crc = f'{match["crc32"]:08X}'
        for value in (row["path"].upper().replace("/", "\\"), crc, str(match["crc32"])):
            page = query(route, q=value)
            assert page["unfilteredTotal"] == 2 and page["sourceIndices"] == [i]
            assert page["result"] == [row]
            if scoped:
                page = query("/profiles/0/findings", q=value)
                assert page["total"] == 1, (value, [x["rule"] for x in page["result"]])
                index, = page["sourceIndices"]
                assert profile["findings"][index]["rule"] == "pg_original_unresolved"
                assert i in profile["findings"][index]["modelIndices"]
    print(mode, "model sources, disabled original, path and CRC search OK", flush=True)
