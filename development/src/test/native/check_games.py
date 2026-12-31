"""Pre-initialization checks against the game plugins from MO2 2.5.2."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

GAMES = {
    "game_fallout3": ("Fallout 3", "Fallout3.exe", "Fallout3.esm",
        "2c8bbcc653a4b9e532764b88cd9b08d883ee793602640e4d19de51c94b815962"),
    "game_fallout4": ("Fallout 4", "Fallout4.exe", "Fallout4.esm",
        "b29128ed6db933ffaf1d76563c7e6dad17b96180e0d6447cefb31e963e4fac47"),
    "game_falloutNV": ("New Vegas", "FalloutNV.exe", "FalloutNV.esm",
        "74ea9470514dca222c78d046bfa964b5ca7e90463c1fe8dceeb5471c7c194d14"),
    "game_oblivion": ("Oblivion", "Oblivion.exe", "Oblivion.esm",
        "8196dae94ed1e8b61de9d3f50b3518f67aa2f2b5fa77cc91baaf8d91e30da827"),
    "game_skyrim": ("Skyrim", "TESV.exe", "Skyrim.esm",
        "3e5119848411277753e9ba287c924a99722f1901dd214931f04fe660e4252965"),
    "game_skyrimse": ("Skyrim Special Edition", "SkyrimSE.exe", "Skyrim.esm",
        "5eaace8ec5e3f1e6dc6e85ffe22abdd30c99dfa414807e2d7e2ef242cc90a429"),
    "game_skyrimvr": ("Skyrim VR", "SkyrimVR.exe", "SkyrimVR.esm",
        "543b6992bc19eab484d11ecd4f215b7a1f2b62a74236b714c84a0daf31a7cec7"),
    "game_starfield": ("Starfield", "Starfield.exe", "Starfield.esm",
        "e98aecd858c37034d328be0bd4b1e85dfa530f8d080e71bd0a72d851a885fad4"),
}


def check(probe, mo2):
    assert __debug__ and probe.is_file() and mo2.is_dir()
    assert sha256((mo2 / "uibase.dll").read_bytes()).hexdigest() == (
        "e2b468c7115dcb14a234a469551d8fdd68063d4901b132d7608c1c2a07867503")
    names = set()
    for plugin, (name, binary, master, digest) in GAMES.items():
        dll = mo2 / "plugins" / (plugin + ".dll")
        assert sha256(dll.read_bytes()).hexdigest() == digest, dll
        with tempfile.TemporaryDirectory(dir=probe.parent) as scratch:
            env = dict(os.environ, TEMP=scratch, TMP=scratch,
                       PATH=os.pathsep.join([str(mo2), str(mo2 / "dlls"), os.environ["PATH"]]))
            result = subprocess.run([probe, dll, binary, master], cwd=scratch, env=env,
                                    timeout=25, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            assert result.returncode == 0, (plugin, result.returncode, result.stderr[-500:])
            print(plugin, result.stdout.decode("utf-8").strip(), flush=True)
            state = json.loads(result.stdout)
            assert state["name"] == name and name not in names
            names.add(state["name"])
            assert not state["empty"] and not state["masterOnly"]
            assert state["binaryOnly"] and state["withBinary"]
            assert not list(Path(scratch).glob("game-fixture-*"))
    assert len(names) == 8


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions for this test")
    check(*(Path(p).resolve(strict=True) for p in sys.argv[1:]))
