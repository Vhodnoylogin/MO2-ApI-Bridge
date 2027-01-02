"""Extra HTTP tests using a pinned, inert OpenVR input without a client installation."""
import argparse
from hashlib import sha256
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_combined
import compare_resources
import compare_saves
import compare_screenshots
from compare_control import running


def check(server, stock):
    raw = stock.read_bytes()
    if sha256(raw).hexdigest() != compare_resources.STOCK:
        raise ValueError("Expected the original Skyrim VR OpenVR input")
    with running(server, "vr") as (api, port, token, first, profiles):
        compare_resources.registry(api, first, profiles, "vr")
        compare_resources.calibration(api, first, profiles, "vr", stock, port, token)
    with running(server, "vr") as (api, _, _, first, profiles):
        compare_resources.wands(api, first, profiles, "vr", stock)
    with running(server, "vr") as (api, _, _, first, profiles):
        (profiles.parent / "game/openvr_api.dll").write_bytes(raw)
        compare_screenshots.exercise(api, first, profiles, "vr-virtual")
    with running(server, "vr") as (api, _, _, first, profiles):
        # The negative cases also install the synthetic VFS provider.
        compare_saves.denied(api, first, profiles, "vr")
        (profiles.parent / "game/openvr_api.dll").write_bytes(raw)
        compare_saves.exercise(api, first, profiles, "vr-virtual", 1)
    compare_combined.combined(server, "vr-virtual", stock=stock)
    if stock.read_bytes() != raw:
        raise RuntimeError("OpenVR input changed during the test")
    print("Isolated VR virtual cases complete, stock input unchanged")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", type=Path)
    parser.add_argument("--stock-openvr", type=Path, required=True)
    args = parser.parse_args()
    check(args.server.resolve(strict=True), args.stock_openvr.resolve(strict=True))
