"""Compare two trusted MO2 Research workers on the same read-only saved profiles.

A real installation supplies paths and Qt runtime DLLs. No program in the game,
no MO2 process and no HTTP service are started. No reports or names are saved.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def first_difference(a, b, path="/"):
    if type(a) is type(b) is dict and a.keys() == b.keys():
        for i, k in enumerate(a):
            if a[k] != b[k]:
                return first_difference(a[k], b[k], path + (k if k.isidentifier() else f"field[{i}]") + "/")
    if type(a) is type(b) is list and len(a) == len(b):
        for i, (left, right) in enumerate(zip(a, b)):
            if left != right:
                return first_difference(left, right, f"{path}[{i}]/")
    return path


def read(worker, instance, base, timeout):
    env = os.environ.copy()
    env["PATH"] = os.pathsep.join(map(str, (instance, instance / "dlls", Path(os.environ["SystemRoot"]) / "System32")))
    roots = {name: str(base / name) for name in ("profiles", "mods", "overwrite")}
    roots["instance"] = str(instance)
    msg = dict(instance=str(instance), roots=roots, request=dict(mode="compatibility"))
    start = time.monotonic()
    p = subprocess.run([worker], input=json.dumps(msg).encode() + b"\n",
                       capture_output=True, cwd=worker.parent, env=env, timeout=timeout,
                       creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    frames = [json.loads(s) for s in p.stdout.splitlines()]
    if p.returncode or p.stderr or not frames:
        detail = frames[-1].get("error") if frames else p.stderr[:120]
        raise RuntimeError(f"Worker failed ({p.returncode}) {detail}")
    result = frames[-1]["result"]
    rows = [record["profile"] for record in frames[:-1]]
    names = [row["profile"] for row in rows]
    require(result["schema"] == "skyrim-autotest/compatibility/1" and result["source"] == "saved"
            and result["liveVerified"] is False, "Unexpected report schema")
    require(rows and result["profiles"] == names and len(names) == len(set(names)), "Incomplete frame set")
    expected = {p.name for p in (base / "profiles").iterdir() if p.is_dir() and (p / "modlist.txt").is_file()}
    require(expected == set(names), "Report does not cover the expected profiles")
    print(f"{len(rows)} profiles, {sum(len(r['findings']) for r in rows)} findings, "
          f"readComplete={result['readComplete']}, {time.monotonic()-start:.2f} s", flush=True)
    return frames


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("instance", type=Path)
    parser.add_argument("--base", type=Path, help="Directory containing profiles, mods and overwrite")
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args()
    instance = args.instance.resolve(strict=True)
    base = (args.base or instance).resolve(strict=True)
    workers = (args.reference.resolve(strict=True), args.candidate.resolve(strict=True))
    require(not workers[0].samefile(workers[1]), "Select two different worker files")
    for worker in workers:
        print(hashlib.sha256(worker.read_bytes()).hexdigest(), flush=True)
    left, right = [read(worker, instance, base, args.timeout) for worker in workers]
    if left != right:
        raise RuntimeError("Report mismatch at " + first_difference(left, right))
    rows = [r["profile"] for r in right[:-1]]
    totals = {k: sum(r["observed"][k] for r in rows) for k in ("active", "masters")}
    totals.update(profiles=len(rows), findings=sum(len(r["findings"]) for r in rows),
                  complete=right[-1]["result"]["readComplete"], identical=True)
    print(json.dumps(totals), flush=True)


if __name__ == "__main__":
    main()
