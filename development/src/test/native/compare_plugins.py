"""Differential test against the installed Research. Read only, no MO2 process."""
import json
from pathlib import Path
import subprocess
import sys

exe, instance = map(Path, sys.argv[1:])
sys.path.insert(0, str(instance / "plugins/mo2aibridge/research"))
from mo2aibridge_research import saved_profiles

saved = saved_profiles.export(instance)
cases = [(saved["game"], p["profile"], p["documents"], p["plugins"]) for p in saved["profiles"]]
for game in ("Skyrim VR", "Skyrim Special Edition", "Other"):
    for status in ("missing", "partial", "present"):
        docs = {
            "modlist.txt": {"rows": [{"marker": "*", "name": "Creation Club: Test"}]},
            "loadorder.txt": {"rows": [{"text": "#"}, {"name": "Skyrim.esm"},
                                       {"name": "SkyrimVR.esm"}, {"name": "Test.esl"},
                                       {"name": "Straße.esp"}, {"name": "Мод.esp"}, {"name": "Update.esm"}]},
            "plugins.txt": {"status": status, "rows": [] if status == "missing" else [
                {"name": "STRASSE.esp", "marker": "*"}, {"name": "мод.ESP", "marker": "*"}, {"name": "update.esm", "marker": ""},
                {"name": "Other.esp", "marker": ""}]}}
        cases.append((game, status, docs, saved_profiles._plugins(docs, game)))

payload = "".join(json.dumps(dict(game=g, documents=d)) + "\n" for g, _, d, _ in cases)
lines = subprocess.run([exe], input=payload.encode(), stdout=subprocess.PIPE,
                       check=True, timeout=60).stdout.splitlines()
for (game, name, _, expected), line in zip(cases, lines, strict=True):
    if json.loads(line) != expected:
        raise ValueError(f"Different plugin rows in {game} / {name}")
saved_profiles.recheck(saved)
print(instance.name, len(saved["profiles"]), "profiles", sum(len(p["plugins"]) for p in saved["profiles"]),
      "rows + 9 synthetic cases")
