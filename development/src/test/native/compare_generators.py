"""Read saved inputs twice. Require the full installed Research report including ordering and hashes."""
import sys
from pathlib import Path
from time import perf_counter
from hashlib import sha256
import json
from zlib import crc32

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_worker import encode, fixture, instance, invoke, ref, worker


def difference(left, right, key=""):
    if type(left) is type(right):
        if isinstance(left, dict):
            if left.keys() != right.keys():
                return key, sorted(left.keys() ^ right.keys())[:4]
            for k, value in left.items():
                if value != right[k]:
                    return difference(value, right[k], f"{key}/{k}")
        elif isinstance(left, list):
            for i, (a, b) in enumerate(zip(left, right)):
                if a != b:
                    return difference(a, b, f"{key}/{i}")
            return key, len(left), len(right)
    return key, str(left)[:200], str(right)[:200]


def generators(folder, profile, previous=None):
    message = dict(instance=str(folder), roots=ref.layout(folder)["paths"],
                   request=dict(mode="generators", profile=profile), previous=previous)
    start = perf_counter()
    report = invoke(message, timeout=600)
    middle = perf_counter()
    expected = worker.analyze(**message)
    end = perf_counter()
    encoded = encode(report)
    print(folder.name, profile, f"native {middle-start:.2f}s, ref {end-middle:.2f}s",
          "docs", len(report["documents"]), "issues", len(report["issues"]), "PG",
          [(m["checked"], m["matchSummary"]) for m in report["pg"]["manifests"]],
          len(encoded), sha256(encoded).hexdigest(), flush=True)
    if encoded != encode(expected):
        for field, value in expected.items():
            if value != report.get(field):
                print(difference(value, report.get(field), field), flush=True)
        raise AssertionError("Different generator evidence")
    return report


def fixtures():
    with fixture() as (root, profile, _, ini):
        paths = ref.layout(root)["paths"]
        mods = Path(paths["mods"])
        def put(name, path, data):
            f = mods / name / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data.encode() if isinstance(data, str) else data)
            return f
        (profile / "modlist.txt").write_text("+Empty output\n+Override\n+Higher\n+Lower\n-Disabled\n",
                                             encoding="utf8")
        (profile / "settings.ini").write_text("[custom_overwrites]\nBodySlide=Empty output\n"
                                              "Tool%20A=Disabled\nTool%20B=Unknown\nBad=../escape", encoding="utf8")
        put("Empty output", "meta.ini", "[General]")
        put("Lower", "test.esl", b"")
        put("Lower", "other.esp", b"")
        put("Higher", "Pandora_Engine/ActiveMods.json", '[{"code":"ABC","active":true}]')
        put("Higher", "Pandora_Engine/PreviousOutput.txt", "z:/old/meshes/actors/character/behaviors/a.hkx")
        put("Lower", "meshes/actors/character/behaviors/a.hkx", b"test_0")
        put("Lower", "nemesis_engine/mod/abc/0_master/#0106.txt", "<hkcstring>test_1</hkcstring>")
        put("Higher", "SKSE/Plugins/OStim/scenes/test.json", '{"speeds":[{"animation":"Test"}]}')
        bs = "CalienteTools/BodySlide/"
        put("Disabled", bs + "invalid.osp", '<!DOCTYPE a><a/>')
        put("Higher", bs + "BuildSelection.xml", '<root><OutputChoice path="Meshes//A" choice="A"/>'
             '<OutputChoice path="meshes/a" choice="B"/></root>')
        put("Higher", bs + "SliderSets/A.osp", '<r><SliderSet><OutputPath>Meshes</OutputPath>'
             '<OutputFile GenWeights="true">Body.nif</OutputFile></SliderSet></r>')
        original, output = b"before", b"after"
        rows = {}
        for i in range(80, 0, -1):
            key = f"meshes/{i % 5}/тест{i}.nif"
            if i > 1:
                put("Higher", key, output)
            put("Lower", key, b"other" if i < 5 else original)
            if i <= 2:
                put("Unlisted", key, original)
                put("Disabled", key, original)
            if i == 2:
                put("Override", key, original)
            rows[key] = dict(crc32original=crc32(original), crc32patched=crc32(output))
        manifest = put("Higher", "ParallaxGen_Diff.json", json.dumps(rows))
        saved = ref.export(root)
        result = generators(root, profile.name, saved)
        assert result["readComplete"] and not result["complete"] and not result["alternativesComplete"]
        assert [row["reason"] for row in result["issues"]] == ["Invalid output name: Bad"]
        settings = profile / "settings.ini"
        settings.write_bytes(settings.read_bytes().split(b"Bad=")[0])
        assert generators(root, profile.name)["complete"]
        assert result["pg"]["manifests"][0]["checked"] == len(rows)
        assert result["bodyslide"]["uniqueChoices"] == 1
        assert result["pandora"]["scenes"]["matched"] == 1
        manifest.write_text('{"a.nif":{},"a\\u002enif":{}}', encoding="utf8")
        assert not generators(root, profile.name)["complete"]
        ini.write_bytes(ini.read_bytes() + b"\n; stale")
        invoke(dict(instance=str(root), roots=paths, request=dict(mode="generators", profile=profile.name),
                    previous=saved), reject=True)
        invoke(dict(instance=str(root), roots=paths, request=dict(mode="generators")), reject=True)


if __name__ == "__main__" and "--fixtures" in sys.argv:
    fixtures()
elif __name__ == "__main__":
    names = sys.argv[3:] or [row["profile"] for row in ref.export(instance)["profiles"]]
    for name in names:
        generators(instance, name)
