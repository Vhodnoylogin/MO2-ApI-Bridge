"""Read-only byte-level comparison for the native saved document reader."""
from base64 import b64encode
import json
from pathlib import Path
import random
import subprocess
import sys

exe, instance = map(Path, sys.argv[1:])
sys.path.insert(0, str(instance / "plugins/mo2aibridge/research"))
from mo2aibridge_research import saved_profiles as ref

original = ref.export(instance)
cases = []
for profile in original["profiles"]:
    for name, doc in profile["documents"].items():
        p = Path(doc["path"])
        cases.append((name, p.read_bytes() if p.exists() else None))

fixed = [
    None, b"", b"\xef\xbb\xbf", b"\xff\x00", b"Z\xef\xbb\xbfa\n", b"\xef\xbb\xbf\xff\x00",
    b"bad\x98.esp", b"\xd0", b"  #first\r;second\r\n+example\n\n\t\n*DLC: Dawnguard",
    b"Test.esm\nTEST.ESM\n*Test.esm\n+Wrong\rbad\0file.esl\nfoo.esp ",
    "+Straße\n-STRASSE\n-X_separator\n-X:invalid_separator\n*Creation Club: CC\n".encode(),
    "*Альфа.esp\nМод.esp\nТест.ESM".encode("cp1251"),
    "*😊.esp\u2028Other.esl\u0085#Kommentar\n*DLС: Base\n".encode(),
    ("+" + "😊" * 256 + "\n+" + "ꙮ" * 257).encode(),
    b"#first\r\n\xef\xbb\xbf;second\n\xef\xbb\xbf+hello\n",
    b"\n".join(b"n" + bytes([n]) + b".esp" for n in range(256)),
]
rng = random.Random(270)
for name in ("modlist.txt", "plugins.txt", "loadorder.txt"):
    cases.extend((name, sample) for sample in fixed)
    for _ in range(100):
        lines = [rng.choice(["+", "-", "*", " ", "#", ";", "", "*DLC: "]) +
                 "".join(rng.choices("abcβ+-.\\/Кø# \tЁß😁", k=rng.randrange(12))) +
                 rng.choice([".esl", ".ESP", "_separator", ""]) for _ in range(12)]
        cases.append((name, rng.choice(["\n", "\r", "\r\n", "\v"]).join(lines).encode()))
payload = b"".join(json.dumps(dict(name=name, raw=b64encode(raw).decode() if raw is not None else None)
                              ).encode() + b"\n" for name, raw in cases)
lines = subprocess.run([exe], input=payload, stdout=subprocess.PIPE, check=True, timeout=60).stdout.splitlines()
for index, ((name, raw), line) in enumerate(zip(cases, lines, strict=True)):
    expected = ref._document(name, raw)
    actual = json.loads(line)
    if expected != actual:
        raise ValueError(f"{index} {name}: differing fields {[k for k in expected.keys() | actual.keys() if expected.get(k) != actual.get(k)]}")
ref.recheck(original)
print(instance.name, len(cases), "documents OK including 348 synthetic inputs")
