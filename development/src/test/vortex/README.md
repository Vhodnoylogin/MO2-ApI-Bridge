# Checking Vortex Bridge

Use the repository root on Windows x64. The regular build starts neither
manager nor any game. Only the last section uses an installed Vortex.

## Independent build

Use x64 Visual Studio Developer PowerShell, C++20, a recent Windows SDK, a
local NTFS working directory, Node.js and CPython 3.11 or later. Prepare the
Qt 6.7.1 MSVC 2019 x64 kit under `<sdk>/6.7.1/msvc2019_64`. Put the matching
unmodified source distribution `qtbase-everywhere-src-6.7.1.tar.xz` immediately
under `<sdk>`. See the [download, digest and licence notices](../../../docs/vortex/NOTICE.md).
The [locked readers](../../../tools/readers.lock.json) must be available from
Git history in a local skyrim-autotest repository. No MO2 SDK is required.

    ./development/tools/vortex_bundle.ps1 -Sdk 'D:\path\sdk' -Autotest 'D:\path\skyrim-autotest'

This builds the shared library and viewer, exercises a hidden report window,
checks allowed files, packaged manuals and runtime dependencies, then runs
the extension with a simulated host and a real native worker extracted from
the ZIP. The application must run with the system and its own files alone.
Output goes under `target/vortex-packages`. Distribute the matching Qt source
archive alongside the installable ZIP. Only the ZIP goes into Vortex.

[Verify a clean rebuild](../native/README.md#verify-a-clean-rebuild) in a
second checkout using the same toolset and SDK. This also applies to a
Vortex-only build.

## Same input, different managers

After [building the MO2 packages](../native/README.md), put the MO2 Qt
runtime directory on the test process's PATH and run the following command.

    python -I -B -X utf8 development/src/test/vortex/check.py target/vortex/vortex-bridge.exe --mo-worker target/native-research/research_worker.exe

The test builds two separate synthetic trees for each of SE and VR. It
compares the winning mod and SHA-256 before and after disabling the winner,
plugin counts and evidence for a missing master. The Vortex test also checks
a disabled provider, file replacement, pending deployment and malformed inputs.
This is a test of both real analysis programs using fixture input. It does
not use a running manager.

## Optional Vortex 2.9.1 test

Reserve an idle window with the other users of the computer. Keep Vortex,
MO2, SteamVR, games and launch automation closed. Do not use an MO2 launch
ticket to start Vortex. Use a new direct child of `target` for each run.
The observed game paths are read-only comparison inputs. Use
`--observe-tree` to include an additional personal staging directory. The game
directory in this fixture is a new synthetic tree with inert identification
files and a tiny plugin. Never substitute a real game for the fixture.

    python -I -B -X utf8 development/src/test/vortex/live.py "C:\path\Vortex" target/example-se target/vortex-packages/vortex-bridge-3.1.0-windows-x64.zip skyrimse --observe-game "D:\games\Skyrim Special Edition" --observe-game "D:\games\SkyrimVR"

Repeat with `skyrimvr` and a new directory. The test checks the host binary
versions, sets up fresh Vortex state, verifies the extension payload against
the ZIP, and uses a separate test-only extension to deploy three fixture mods
with the real hard-link activator. The third mod stays disabled. The driver
requests an explicit position for
`Example.esp` through Vortex's `set-plugin-list` event and checks that Research
detects its absent master. A second deployment disables the first winner.
The test invokes the product's public
inspection event between deployments, compares the report with the staged
bytes and hard links, and requests normal exit from the private Vortex.

The setup activity suppresses Vortex's application of game settings during
deployment. Existing personal settings files are held read-only. This test
does not cover INI baking, game launch, user interface clicks or account login.
Check all observation records and the final comparison of personal data,
game trees and NXM registration. Inspect a failure before removing the
fixture. Once Vortex has exited and checks pass, remove only the new private
test directory. The fixture and driver never enter an installable archive.
