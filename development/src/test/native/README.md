# Native Bridge development and compatibility tests

[Vortex build and cross-manager comparison](../vortex/README.md)

## Verify a clean rebuild

Use two checkouts of the same commit in different physical directories with
the same SDK, MSVC toolset, reader revision, Python and archiver. Supply the
same external paths explicitly when the sibling repository is elsewhere.
Build the requested products in both trees and compare the SHA-256 hashes of
the corresponding files in `target/native-packages` and `target/vortex-packages`.

The shared [compiler flags](../../../tools/native_compiler.ps1) map the checkout
root to the same compiler-only name for all C++ translation units. This keeps
MSVC anonymous namespace identities stable across checkout paths. The linker
uses `/Brepro`. The mapping does not access a drive or change runtime paths.
Check for ignored-option warnings when changing MSVC versions. Repeating just
the archive step in the same directory would miss compiler path differences.

## Compare saved reports across releases

Use two trusted, extracted Research workers, the actual MO2 installation
directory for Qt and the base directory for the saved profiles. Run while
the files are stable. This command reads the instance and invokes only
the two workers. It never opens MO2, its API or a game.

    python -I -B -X utf8 development/src/test/native/compare_saved_reports.py "D:\old\research_worker.exe" "D:\new\research_worker.exe" "D:\MO2" --base "D:\MO2\instance"

Omit `--base` if the instance itself contains `profiles`, `mods` and
`overwrite`. The check compares every parsed frame, including file attribution,
finding order, completeness and the full set of saved profiles. It prints
aggregate counts. Equal incomplete reports still need separate investigation.

## Archive SDK headers

Alongside uibase in the SDK root, check out the two public repositories below.
The build reads headers only. Never copy these source trees to the user's MO2.

    git clone https://github.com/ModOrganizer2/modorganizer-archive.git mo-archive-sdk
    git -C mo-archive-sdk checkout --detach a13e224c17fb0f2210305cb3dcc442f25f2fd58c
    git clone --depth 1 --branch 24.05 https://github.com/ip7z/7zip.git 7zip-sdk

The latter revision is fc662341e6f85da78ada0e443f6116b978f79f22. MO2 Archive
supplies the C++ extraction API. IInArchive supplies link, volume and encryption
properties before extraction. The fixture uses copies of the two MO2 2.5.2 DLLs
under target/native/dlls. Packaging still uses the build machine's console tool.

## Build both archives

Run the following command in an x64 Visual Studio Developer PowerShell after
preparing the SDK described below. It builds the worker, host and tests with
optimizations, runs the offline suite, stages the packages from an allowlist,
rebuilds both archives, compares every file after extraction and tests adding
and removing Research. Use a local NTFS build directory with hard link support.
No installed Bridge, user profile, game or running manager is needed.

    ./development/tools/native_bundle.ps1 -Sdk 'D:\path\sdk' -Mo2 'D:\path\MO2' -Autotest 'D:\path\skyrim-autotest' -SevenZip 'C:\Program Files\7-Zip\7z.exe' -Python 'C:\path\python.exe'

The test reads the original Python Research source from commit
[44cd2a7](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/commit/44cd2a7dcf9e2b7cfab93cfedc1c55c18efe38f5)
with the PG model evidence and the shared readers from [the lock file](../../../tools/readers.lock.json).
Both Git repositories must contain those objects locally. The test extracts only
the listed reference files into a temporary directory. The build uses Python
for tools and tests only. Supply `-Previous 'D:\path\2.7.0'` to test an upgrade
and rollback against both original archives. Only the two hard-coded release
hashes in [check_package.py](check_package.py) are accepted for this test.

The directory `target/native-packages` contains the main 7z (Bridge and its
companion installer, shared catalogs and HTTP manual) and the optional 7z
(Research menu, worker and manifest). The host owns the listener and starts
the worker. [Installation](../../../docs/native/README.md) covers replacement,
settings and rollback. The package version comes from NativeVersion in host_config.h. Never copy the build directories into MO2 or ship the probes or
the witness. Run the live checks separately using the **extracted archives**.

## ABI probes and developer prerequisites

The three standalone ABI probes only test plugin discovery, casts, invalid
host rejection, metadata and unloading. Their installer declines every
archive. The production companion handles only the selected Bridge operation.
Real menu registration, organizer access and shutdown require a private MO2.

Run host_config_check.exe with the MO2 and dlls directories on PATH and a
writable local temporary directory that supports hard links. It tests module
identification, first-run configuration and atomic credential replacement,
including another boot's replacement key and a hard link to an older key.

Use an x64 Visual Studio Developer PowerShell (tested with MSVC 14.51.36231).
In a dedicated SDK directory place these dependencies:

* [UIBase v2.5.2](https://github.com/ModOrganizer2/modorganizer-uibase/tree/44201d70f7c1a6cda55da86458dc5b8b4665c47b)
  under uibase (plugin headers LGPL-3.0-or-later). The script generates the import
  library from the installed x64 DLL. It never installs or distributes UIBase.
* Extract [Qt Base 6.7.1 MSVC x64](https://download.qt.io/online/qtsdkrepository/windows_x86/desktop/qt6_671/qt.qt6.671.win64_msvc2019_64/6.7.1-0-202405161205qtbase-Windows-Windows_10_22H2-MSVC2019-Windows-Windows_10_22H2-X86_64.7z)
  directly into the SDK directory. SHA-256
  35727e2f8836e5e2c6b060e1b8a6f2cf107ada1355a18645e62674633a27c6dd.
  Use Core, Gui, Widgets, Network and Concurrent dynamically (LGPL-3.0 option). Runtime DLLs
  come from the target MO2. No Qt binaries are copied to the output.

Run from repository root in a clean target/native directory:

    ./development/tools/native_probe.ps1 -Sdk 'D:\path\sdk' -Mo2 'D:\path\MO2' -Python 'D:\path\python.exe'

The probe targets MO2 2.5.2 only. Exit code zero from load.exe means the
three plugin identities loaded and unloaded in a standalone Qt process.

Set PATH to include the MO2 root and its dlls directory before starting tests.

    python -B -I development/src/test/native/check_channel.py target/native/channel.exe 'D:\path\Skyrim Dashboard'
    python -B -I development/src/test/native/compare_http.py target/native/http.exe
    python -B -I development/src/test/native/compare_operations.py target/native/operation_server.exe

This test uses the installed Launch Queue decoder and five event subscriptions
in one process. It never requests a reservation or opens the queue database.
The build runs monitor.exe against synthetic Qt rows, including a duplicate
empty pause, a resumed transfer, ambiguous translation and a single-row
progress update in a 1,200-row list.

The HTTP test runs the native and reference handlers on ephemeral loopback
ports with disposable credentials and synthetic actions. It compares each
status, scope header and decoded reply in English and Russian. It also checks
port conflicts, fragmented requests, non-resetting input deadlines and 23
consecutive capacity refusals while two operations are in progress. The
fixture deliberately blocks its main thread during these checks.

The operations fixture uses the real Qt event loop and disposable synthetic
commands. It checks boot-scoped retry keys, numeric and Unicode fingerprints,
simultaneous retries, mutation leases, overdue jobs, polling, retired
operations and the delayed shutdown record. No fixture edits an MO2 instance.

## Native Research worker

Build separately. Use the reference CPython (tested with 3.12) to generate
the Unicode case-folding table at build time. The script uses the sibling
skyrim-autotest Git repository or an explicit -Autotest path for the verified
blobs in readers.lock.json. It reads the primary masters, VFS limits and
PEX operand counts as data without executing upstream code. No live client
or Autotest installation is needed. The x64 worker links Qt Core
and the MSVC runtime. It does not import Python, Qt Widgets or UIBase.

    ./development/tools/native_research.ps1 -Sdk 'D:\path\sdk' -Python 'D:\path\python.exe'
    python -B -I development/src/test/native/compare_plugins.py target/native-research/plugins.exe 'D:\path\MO2'
    python -B -I development/src/test/native/compare_documents.py target/native-research/plugins.exe 'D:\path\MO2'
    python -B -I development/src/test/native/compare_worker.py target/native-research/research_worker.exe 'D:\path\MO2' --fixtures --project --downloads
    python -B -I development/src/test/native/compare_observe.py target/native-research/research_worker.exe 'D:\path\MO2'
    python -B -I development/src/test/native/compare_generators.py target/native-research/research_worker.exe 'D:\path\MO2' --fixtures
    python -B -I development/src/test/native/compare_generators.py target/native-research/research_worker.exe 'D:\path\MO2'
    python -B -I development/src/test/native/compare_binary.py target/native-research/binary.exe 'D:\path\MO2' --archives --plugins --pex
    python -B -I development/src/test/native/compare_compatibility.py target/native-research/research_worker.exe 'D:\path\MO2' --fixtures
    python -B -I development/src/test/native/compare_compatibility.py target/native-research/research_worker.exe 'D:\path\MO2' --benchmark
    python -B -I development/src/test/native/compare_session.py target/native-research/research_worker.exe 'D:\path\MO2' --fixtures
    python -B -I development/src/test/native/compare_session.py target/native-research/research_worker.exe 'D:\path\MO2' 'D:\path\SkyrimAutotest' vr
    ./development/src/test/native/reparse.ps1 -Mo2 'D:\path\MO2'

The first two tests check plugin state and raw order bytes against installed
Research. The third checks the private JSON pipe, all profiles together and
each individually. It compares the full normalized report, including file hashes,
line numbers and completeness. The reader version identifies the reference
grammar in readers.lock.json. Recheck tests change private inputs between
reads. Use --project to compare physical and VFS projections against installed
Research. The fixtures include overwritten files, Root, hidden files, DLC,
case folding, partial inputs and stale snapshots. Use --downloads to compare the
entire archive directory by metadata and a bounded sample by SHA-256. Fixtures
also cover ambiguous identifiers, duplicate payloads, metadata privacy and
sidecars that appear between passes. The observe suite compares the sequence
of private read requests as well as the response to installed Research. It
uses synthetic replies, never a live credential or a network connection.
It covers event churn, changing generations, byte-limited split requests,
invalid and missing winners, oversized proofs and the 256-path limit.
The generators comparison requires the reference with PG provider evidence
(44cd2a7). It checks complete normalized reports for every profile, or for the
profile names following the MO2 directory. The private fixture tests 80 paths
including duplicate JSON keys, unsafe settings, disabled and unlisted sources,
BodySlide selections and animation references. The generators mode inspects
loose files only. Archive inference belongs to compatibility.

The binary reader test checks BSA 104/105 name tables, offsets, flags and
sampled member hashes against the installed reader. DEFLATE uses the bounded
zlib stream exported by the matching Qt6Core.dll via QtZlib/zlib.h, with
no separate library to deploy. The LZ4 frame reader bounds each block by
its remaining output budget. No archive is extracted to disk.
The plugins option compares file-local identities (including deletions),
overrides, models, NPC traits and raw VMAD values with the Python parser
using length-prefixed SHA-256 streams. It includes inactive providers.
The PEX test covers both declaration layouts, functions and calls. The
compatibility comparison verifies every frame, the ordered index and the
complete normalized JSON against the installed Research with PG evidence.
The optional benchmark runs both workers as subprocesses. It records wall
time, peak working set and peak commit for each one. Concurrent profile
or mod changes invalidate a comparison. Repeat it with stable inputs.

The session test requires both native builds. Its temporary server accepts
the test roots only over stdin. It supplies a synthetic organizer identity
and a close counter. The fixtures exercise late download activity, manifest
changes, saved IDs, selection and filtering. The second form takes the
directory containing skyrim_autotest and either vr or se. It uses the
installed client over HTTP, cancels one job, changes the event boundary
during another one and compares the entire final report with the reference
worker. No game or MO2 is started by this comparison.

The last test creates and removes junctions on NTFS for profiles, active and
disabled mods, nested directories and a download. No test writes
to an installed profile. The worker is under development and is not selected
by the production plugin.

## Native environment control without an organizer

The build runs `compare_control.py` against `environment_server.exe`. The
test adapter replaces the UIBase callbacks with a private profile list,
an inert program registration and simulated VFS providers under a private root. The
HTTP server, operation records, lease, profile files, save verification,
launch preconditions and recovery use the production C++ implementations.
The fixture's `/test/authorize` and `/test/dispatch` routes exercise the
checks and dispatch bookkeeping without starting an executable. Neither
route exists in the plugin.

To include the matching external client, put the MO2 distribution and its
`dlls` directory on the current process's DLL search path, then run from
the Bridge repository root with the client source as the last argument.

```powershell
python -I -B -X utf8 development/src/test/native/compare_control.py target/native/environment_server.exe ../skyrim-autotest/development/common/src/main
```

On 2026-12-31 the public client at `5c18e50` prepared, verified and
restored SE and VR hardware scenarios with and without a pinned pair.
The HTTP suite also checks refusal before selection, VFS rollback,
operation readback and replay after failure, recovery on the same lease,
and refusal to reuse a retired lease. The filesystem probe additionally
covers virtual VR. No test in this section exercises in-game save loading.

The same HTTP fixture at Autotest `f748943` also prepared a reduced SE
profile from an inactive donor with spaces, a plus sign and non-ASCII text
in its name. The client obtained the order pins from the server. It
verified the projected hashes, selected components, primary plugin
exceptions and the save pair. VR refused the SE-only option. The build
runs `compare_selection.py` against the test-only Autotest oracle at the
reader lock revision. To also check order files from saved SE profiles
without starting an organizer, pass one or more SE profiles directories.

```powershell
python -I -B -X utf8 development/src/test/native/compare_selection.py target/native/order_probe.exe ../skyrim-autotest/development/common/src/main 'D:\path\to\profiles'
```

On 2026-12-31 all 1,312 synthetic cases matched, including 1,051 refusals.
Four subsets of each of five SE and four SE test profiles also matched.
Those 36 checks use saved inputs and a simulated activation list. They do
not exercise the organizer. The filesystem probe covers 48 lifecycles and
132 expected refusals across SE, virtual VR and hardware VR. In particular
it retries cleanup with a locked settings file, saves folder or profile
directory and refuses to remove replacement entries under the same names.
An independent NTFS probe checks a held ancestor and rejects junctions at
the source and destination.

The control test also changes save paths, background activation and
autosave settings in a private profile between preparation and authorization.
It checks five game INIs, including overrides in SaveGame, mixed line
endings, duplicate keys, an open writer and a legacy comment. Both status
and launch authorization must refuse conflicting values. A normal recheck
must succeed again after restoring the verified input.

### Optional profile and resource requests

The offline build also runs `compare_resources.py`, `compare_saves.py`,
`compare_guards.py`, `compare_screenshots.py` and `compare_combined.py` on private roots.
Each accepts the same
environment server executable. To include public client checks and both
virtual VR paths, supply the client source and a verified stock OpenVR
library as the last two arguments.

```powershell
$client = '../skyrim-autotest/development/common/src/main'
$stock = 'D:\path\to\backup\openvr_api.dll'
foreach ($test in 'resources', 'saves', 'guards', 'screenshots', 'combined') {
    python -I -B -X utf8 "development/src/test/native/compare_$test.py" target/native/environment_server.exe $client $stock
    if ($LASTEXITCODE) { throw "Failed $test" }
}
```

The client for these tests must support `client-save-pairs/2`. Use the
package folder containing `skyrim_autotest` or an equivalent source tree.
The client writes results only under the disposable fixture's run directory.
`compare_guards.py` exercises the registry through authorization and
return. It tests repeated synthetic dispatch with a protected provider
instead. The synthetic launcher cannot prove the lifetime of a real
DevBench writer. Both passes check the original profile and its saves.
The current API retains no second game-save archive in Bridge.

The client probe writes an ESS while the test host reports a running
process and adds its SKSE co-save on the next observation. A bound
`incompleteSaveObservation` with `probeVerified=false` must reach
`IncompleteSnapshot`. A generic rejection would stop the run. Only use a
complete, verified pair on a subsequent read of the same launch. Never
confirm an empty list on the basis of an incomplete observation.

On 2026-12-31 the server at `e4da8c9` passed the registered resource,
selection, actor-independent save and recovery tests with client
`7104935`. The client checked the same lease through two simulated
dispatches and reconciled a lost checkpoint response with one POST.
The server accepted a complete empty set and eight pairs and rejected
a ninth, a missing cosave, an unrelated entry, changed bytes and a
replacement with identical bytes. The tests also cover interrupted
cleanup and occupied archive destinations.

The screenshot and two-controller tests use direct HTTP. Existing images
resisted attempts to write and rename them before and after the second
dispatch. A late image stayed in place during a failed restore. The
virtual VR test combined both INIs, calibration, a save pair and capture
settings. A changed donor or copied wand preference revoked readiness.
The subsequent saved input replay at `e4da8c9` included the explicit
two-controller option in all 30 virtual VR cases. Hardware VR and SE
reject that option. These tests never simulate actual game input.

The combined test at `c4adcc9` exercises the path limit with a registered
DevBench provider, a second staged DLL, screenshots and new save pairs.
It requests an SE subset or the virtual VR calibration and both-wands
setting where appropriate. All three runtimes accepted 256 distinct
checks, refused 257 before staging and preserved the old provider and
protected files through two simulated dispatches and restore. A second
pass uses the real Autotest client for its supported subset, including
the lost checkpoint reply. DLLs and saves in this fixture are inert.

### Optional manager archive replay

`compare_manager_archives.py` accepts the environment server, a trusted
`7z.exe` and the three original archives in this order. The script checks
the SHA-256 constants in the test before extraction. Keep the archives
outside the repository. None of the third-party plugin code is imported or
packaged by Bridge. The native planner identifies the scripts by digest,
independently of a download or internal package version.

| Project and Nexus file | Download | Code used by this check |
|---|---|---|
| [Root Builder](https://www.nexusmods.com/skyrimspecialedition/mods/31720?tab=files&file_id=707262) | 5.1.1 ZIP | Pinned Root Builder tree with the SE passive and VR copy settings |
| [RootDNA](https://www.nexusmods.com/skyrimspecialedition/mods/192430?tab=files&file_id=836534) | 1.2 7z | Plugin declares 2.0.0, module API 1 |
| [File Watchdog](https://www.nexusmods.com/skyrimspecialedition/mods/182070?tab=files&file_id=860221) | 4.3.1 7z | Plugin declares 4.3.1, internal package JSON says 4.1.3 |

```powershell
python -I -B -X utf8 development/src/test/native/compare_manager_archives.py target/native/environment_server.exe $sevenZip $builderArchive $dnaArchive $watchdogArchive
```

On 2026-12-31 all seven nonempty combinations passed on each adapter
(SE and VR hardware). The synthetic organizer reports presence and
expected settings. The native host reads the unpacked files, exercises
the physical hard link, marker, backup and stock game evidence, tests
output isolation and compares file identities, timestamps and contents
after restore. The VR root has a predeployed inert loader. Actual
autobuild, user interface events, callbacks and game behavior are outside
this check. Use the separate live protocol below to verify those parts
of MO2 that do not require a game launch.

### Time to recheck a prepared profile

```powershell
python -I -B -X utf8 development/src/test/native/measure_profile.py target/native/environment_server.exe
```

Each measurement below is the median of nine full `GET /environment`
responses with identical evidence. The fixture uses a synthetic SE mod
list, an in-process organizer adapter and loopback HTTP. It performs
the normal file and order checks with no Root Builder, no game assets
and no VFS pins. The test measures the cost of a recheck in this harness.
It does not measure the frame rate of MO2 or an actual game deployment.

| Active rows | Before (ca57ed5) | Indexed, first run | Indexed, repeat |
|---:|---:|---:|---:|
| 500 | 90.92 ms | 60.31 ms | 54.45 ms |
| 2,000 | 352.90 ms | 77.99 ms | 77.12 ms |
| 5,000 | 1,799.22 ms | 90.20 ms | 107.44 ms |

The ordered list is still compared in full. A temporary set answers
membership queries. The checked bytes of each mod list also supply
the active names, avoiding a second disk read for that observation.
Both indexed columns were measured at `8e66261`.

A further test checks the exact list of active managed mods with the
organizer both before and after the VFS audit. With those two extra
samples, rechecking 5,000 rows took 124.44 and 122.48 ms (medians of
two further runs). The control fixture substitutes a missing, additional
or reordered mod while keeping the saved order intact. Preparation must
roll back each initial mismatch. A late change must block authorization.

### Saved profile copies

Use `compare_profile_copies.py` to check the complete profile writer on
copies of saved orders and settings. The server receives a synthetic name.
The script reads the source documents twice and checks the identities,
modification times and contents. It does not copy saves, select an actual
profile or run a program through MO2. To include virtual VR, pass a stock
OpenVR library whose SHA-256 matches the reference. The fixture only reads
and copies its bytes. Supply the Autotest source directory after that file
to independently compare every virtual mod list with `steamvr_modlist`.
The hardware path must keep the complete original document unchanged.

```powershell
$test = 'development/src/test/native/compare_profile_copies.py'
$server = 'target/native/environment_server.exe'
python -I -B -X utf8 $test $server se 'D:\path\to\SE\profiles'
python -I -B -X utf8 $test $server vr 'D:\path\to\VR\profiles' 'D:\path\to\backup\openvr_api.dll' ../skyrim-autotest/development/common/src/main
```

On 2026-12-31, the native server at `c096a44` completed all 69 prepare,
readback, authorization-only and restore cycles. Each cycle included
private screenshot preferences. All 379 input documents were unchanged.

| Saved inputs | Profiles | Documents | Cycles |
|---|---:|---:|---:|
| SE | 5 | 55 | 5 |
| SE test | 4 | 40 | 4 |
| VR | 5 | 49 | 10 |
| VR test | 25 | 235 | 50 |

Each VR profile ran once per runtime. The follow-up at `c4adcc9` also
matched all 30 virtual lists against the Autotest projection at `7104935`
and retained the complete hardware lists. The test does not exercise the
installed mod payloads, actual game roots, VFS or physical devices.

## Direct HTTP orchestration with a native queue

The normal build also runs `compare_model_session.py`. It discards every
successful POST response and queries the admitted operation by route and
client ID. It checks a restart and save receipt, then uses the three JSON
examples from the [API manual](../../../src/main/plugin_mo2aibridge/API.md) for a separate
lease without saves. Six launches across SE and hardware-mode VR use
real Windows processes as stand-ins. No game, manager, headset, real
download, shared queue or Autotest client is needed. The normal build selects
`--probe-model`. Its only loader is `bridge-loader-probe.exe`, so the probe
cannot be mistaken for a running SKSE loader by a separate launch queue.
The check verifies both the seeded image and the observed process paths.

To include the third mode, pass `-StockOpenVR` with the path to the original
`openvr_api.dll` to `native_bundle.ps1` or `native_probe.ps1`. The test
checks the pinned SHA-256 before copying the bytes into its private root.
The test never loads this DLL. The optional fixture covers calibration, virtual
controllers, screenshot protection, a synthetic save pair and receipt, the
combined lifecycle and the launch observer. No installed testing client is
needed for these cases. To rerun just the virtual environment and model tests, use the
same DLL search path as for the control test above.

```powershell
python -I -B -X utf8 development/src/test/native/compare_virtual.py target/native/environment_server.exe --stock-openvr $stock
python -I -B -X utf8 development/src/test/native/compare_model_session.py target/native/environment_server.exe --stock-openvr $stock
```

For an isolated C++ queue, copy `environment_server.exe`, `process_probe.exe`,
`bridge-probe.exe` and the Bridge `locale` folder into a private test directory.
Only there, a compiled test peer may replace `bridge-probe.exe`. Start the
server in that directory with the arguments `locale se --model` or
`locale vr --model`. Use this explicit integration mode only during an
exclusive test window. The external queue requires the actual loader
filename and path. An unrelated live queue can see this probe and block.
The Python helper uses this mode for `running(..., observer=token)`.
Pass `probe_loader=True` for standalone checks.
Use a private stdin pipe to supply one JSON line with
independent random strings for `token`, `read` and `observer`. Keep the pipe
open. Read the decimal loopback port from the first line of stdout.
Pass only observer access to the queue. The child needs no Bridge token.

* Wait for `ping.downloadActivity.state="idle"`. To simulate one active
  transfer, create an empty file named `simulated-download` immediately
  **beside** the fixture's `profilesPath` directory. The model polls this
  marker every 250 ms. Remove it to exercise `settling` and `idle`.
  Production download state, sequence numbers and process identity use
  the test host's own channel. The installed plugin never reads this marker.
* In this mode only, a leased asynchronous SKSE request starts a private
  copy of `process_probe.exe` under the loader name. Its child is
  `bridge-probe.exe --descendant`. The supplied child is silent, waits
  1.5 seconds and returns the test value 28. To observe it for 30 seconds
  set `BRIDGE_PROBE_LONG=1` for the independent host only. The short
  automated check uses its own deadline and expects the default.
* Exercise the real operation and process checks. After the final restore,
  send `quit` over stdin and require exit code zero. The fixture removes
  its own root. Never substitute an actual loader or game.

## Live ABI test

Use a new private base directory with a name starting with `native-test-`
and a profile called `Bridge Native`. Reserve the stand through Launch Queue
before staging any files. Keep the real edition (including game_edition=Steam
for SE when present), gameName and gamePath. Use offline
mode, a private empty downloads directory and a temporary plugin blacklist
containing plugin_python. Copy the three probe DLLs into plugins. Use the
default directory names under the private base. Never use a player profile.

Enable Lower and Higher (Higher wins) and disable Disabled. Give all three a
`BridgeNative/тест.txt` and `BridgeNative/override.txt`. Add the latter to
overwrite. Only Disabled has `BridgeNative/removed.txt`. Set resolveMaster
true for Bridge Probe and false for Bridge Research Probe. Pass the absolute
private base as MO2_BRIDGE_PROBE_ROOT **only to this MO2 process**.

MO2 creates actions lazily when the submenu opens. The test driver emits
the menu's aboutToShow once and invokes both actual tool menu actions in
Qt without requiring foreground input. The tools send
their observations to the driver in place of modal message boxes. It records
the installer manager binding, both settings, profile, master, resolved paths
and ordered origins in result.json. Check the Qt version, IDs, queue status
and the PID and creation time against the owned process. Compare serverBootId,
instanceId and the idle sequence with Launch Queue downloads. Only then write
close.json containing action=close, pid, boot and seq in the private base.
The driver rechecks the window, paths, downloads and sequence before calling
close once. This is a test handshake, not a production /window implementation.
Verify the exit, restore originals and close the reservation. Keep any
incomplete recovery intact. Do not run a game or use the probes for installs.

### BR-091 evidence, 2026-12-31

Revision 9607d32, MO2 2.5.2.0 x64, Qt 6.7.1, Launch Queue 0.6.0. Both
portable test installations (SE English and VR Russian) loaded these binaries:

| DLL | SHA-256 |
| --- | --- |
| probe_BRIDGE.dll | dd44a448d5ebd2409ac19fec59be7a8fc70e1f0180c2f4254d3507f4bc32e254 |
| probe_INSTALLER.dll | 33b00dd4a57e9e93fc2a5bc40493fbe48138708aebe116630dacb624d763c5fa |
| probe_RESEARCH.dll | e061a115576b1f8fe6873bd516da860418285de96deebbc099f9fd11413e7fe1 |

Both tools reported the fixture profile. The first resolved the base master,
the second read the disabled option. All four VFS cases matched in each tool
on both editions. MO2 supplied the installer manager. The Python proxy was
blacklisted during both runs. Both processes reached idle through the native
channel, exited with code zero and released their reservations after restoration.
An earlier SE setup stopped at edition selection and was discarded.
This checks the ABI, not the production server or installation behavior.

### Native Research integration checkpoint

The later probe build also runs job.exe --test. All 26 private child
process cases passed, including cancellation, timeout, bad digest, invalid
replies and disallowed callbacks. The separate observe comparison matched
34 reference conversations. The installed Python plugin remains unchanged.

In the isolated
fixture above, stage the separately built research_worker.exe directly in
the private base, with its expected SHA-256 in MO2_BRIDGE_PROBE_SHA256
on the owned MO2 process. The Research action will start saved, project,
downloads, observe, a second observation with pins, generators and
compatibility. Put the stock primary masters in loadorder.txt before
startup, since MO2 may write the list only on exit. The private driver
supplies the session, events and idle boundary. Organizer snapshots and
VFS lookups use the SDK. Before closing, run the following comparison:

    python -B -I development/src/test/native/check_live.py 'D:\path\MO2' 'D:\path\native-test-...'

The comparison replays the recorded native reads against installed Research.
The BR-091 results above apply to the earlier probes only.

### Extended host check, 2026-12-31

Both SE and VR passed on private portable copies of the 2.5.2 test hosts
through the shared 0.6.0 queue, with Qt 6.7.1, no Python proxy and no Python
modules loaded in either MO2. Python ran the independent comparison only.
The five jobs on each edition matched the reference, including 18 parent reads,
4/4 projected paths, both batches of the split proof and both rechecks.
The 10 ms Qt timer advanced 27 times on SE and 41 times on VR. Both processes
reported idle sequence 2 and exited normally. Both reservations closed.
This exercised the private pipe, not HTTP or the production shutdown route.
Portable copies can register themselves in nxmhandler.ini. Preserve the file
before launch, then verify and undo only the temporary registration after exit.

| Test image | SHA-256 |
| --- | --- |
| probe_BRIDGE.dll | 97b42f5101deaea5bb054e5bfab22de2e33d68f23fc463f7ce3e2576322d26cb |
| probe_INSTALLER.dll | bfaf85549fc801af1a04d5fd13b02d15a2b8da9d01a477baff19da584ec415ed |
| probe_RESEARCH.dll | e4443e4c56c793d44aabfdaa1a4b9b3a08e2442a45f70d4e156321d0fc84fb21 |
| research_worker.exe | b93cfc075d517802116ef08d2bd7abb14f0248f34b2714a4ec1309367a36cdee |

### Compatibility and host checks at b2eb9e2

On 2026-12-31 all 51 normalized compatibility reports matched the Python
reference with PG provider evidence. Measurements below are one sequential
run per instance, C++ first. I/O contention and cache warmth vary. RAM is
peak process working set in MiB, including mapped files. A concurrent mod
change invalidated an earlier VR test read. That comparison was repeated
with the queue reserved.

| Saved profiles | Count | C++ s | Python s | C++ RAM | Python RAM |
| --- | ---: | ---: | ---: | ---: | ---: |
| SE | 5 | 10.43 | 21.87 | 892 | 818 |
| VR | 5 | 91.52 | 143.19 | 1389 | 1322 |
| SE test | 10 | 9.23 | 16.84 | 490 | 479 |
| VR test | 31 | 21.03 | 24.40 | 393 | 387 |

The two private MO2 hosts completed seven native jobs each, including
generators and compatibility, with 18 recorded organizer reads. All reports,
VFS lookups and split proofs matched. No Python module was loaded by MO2.
The 10 ms Qt heartbeat advanced 204 times in SE and 169 in VR. Maximum
observed interval was 23 ms in each. Both runs exited normally and released
their queue reservations after restoration. The earlier empty SE load order
produced the expected gaps in both implementations and was excluded.

| Test image | SHA-256 |
| --- | --- |
| probe_BRIDGE.dll | 1ab7c1064c20adfb184caa2558751f551fb019a75f53ec151819baa7a242bf9f |
| probe_INSTALLER.dll | 0e8952b9e13241a83d2266653753d3572ebfc45da7baa01eee3039b9fd6f1357 |
| probe_RESEARCH.dll | f80c4064e49501a7e1e5d77b088ec38df41205aa5856f6d4adc902f495c15bd2 |
| research_worker.exe | ef0fb57b5a524b1563e99d22471ad0f222a2ec53fcf7701719f5b1abe31ebc02 |

## Native host and menu in MO2 on 2026-12-31

Use a private, offline, portable copy of MO2 in a shared queue reservation.
The fixture is named native-test-se or native-test-vr and selects Bridge Native.
Use the same order, providers and fake files as check_live.py. Disable the
Python loader. Extract both verified archives under plugins. Add only the
test witness (witness.dll) there, with bridge-probe.exe in the portable MO2
directory. For the PG case run model_fixture.seed on the private mods directory
before launching MO2. It writes two empty NIF headers to each of the Lower
and Disabled layers and a PG manifest to Lower. Both original CRCs are present
only in the disabled layer. The test checks the details after switching
between two searches with the same group still selected. To test the main
archive alone, omit Research and call check_host.check_base_only.
Set researchAccess to true in the fixture, reserve the first TCP port, set
MO2_BRIDGE_PROBE_ROOT to that portable directory only and start the full
ModOrganizer.exe without arguments. The witness refuses external launches.
Wait for ready.json, both credentials and a matching instance and process
identity. Run this from the repository with a separate Python interpreter.

    python -B -I development/src/test/native/check_host.py <portable> <Autotest-parent> <Research-reference-parent> <pid> <port> <full-key-path>

The test uses separate credentials and checks access boundaries. The test owner handles the
guarded close independently, checks exit, restores host registrations, then
releases the original ticket. Do not copy the witness into a user installation.

MO2 2.5.2.0 with Qt 6.7.1 loaded the native tools on both editions. Process
module checks excluded Python. Installed Autotest 0.9.0 used its Research
client via loopback. All six modes plus pinned VFS verification matched the
Python reference. Only the download heartbeat tick was allowed to advance
between successive reads. Both 256-path calls succeeded and 257 failed.
All eleven event subscriptions succeeded. Each run used the second port.
The witness observed no dialog before triggering the actual tool menu.
The UI job matched HTTP by job, boot, instance and full result. The row
count, first card and rule filter also matched. No external run was requested.

| Private host | Findings | 30 ms timer ticks | Longest interval | Compatibility SHA-256 |
| --- | ---: | ---: | ---: | --- |
| SE | 242 | 326 | 60 ms | 3ce5079996241f747faae3f1c8508b7a1d48db72f92d8ba14bee87b977c82a34 |
| VR | 239 | 306 | 64 ms | 5d09c9165b5427d4dedc6942430ef2b484fda1fff9ac3778496f11825d954674 |

The hashes include fixture paths. Guarded close at idle sequence 2, exit code 0,
removal of both issued keys, verified restoration and queue closure succeeded
for both. The installed MO2 plugins and user profiles were left untouched.
These results cover Research integration, not dispatching a game from Autotest.

## Native environment and process ownership checks, 2026-12-31

The private portable 2.5.2 fixtures use their own profiles, settings, VFS and
queue reservations. Never install the witness, test installers or test tool
on an ordinary instance. The witness permits only the canonical path of
`bridge-probe.exe` in the private MO2 root while Bridge Native is selected.
It rejects every other external launch. The tool creates an invisible Win32
window and exits with a distinct code on click, close or timeout.

On both Skyrim editions, `check_launch.py` checked the installed Autotest
launch contract, three actual process handles, identity-bound window actions,
a wrong key, a stale key after exit, non-blocking process wait, a short
deadline, live operation readback and replay without redispatch. The offline
process fixture checks parent timing, PID reuse, cycles, real child handles,
image paths and exit evidence. No game or SKSE loader was started.

`check_environment.py` exercised Autotest prepare, verify and restore using
its development client against these native plugins. A stale document digest
and a wrong VFS pin produced no runnable environment. A different lease or
profile could not take over. After restoration the donor was selected again,
its order documents matched and the private profile was gone. On private
game-directory copies the following configurations were also checked.

* Root Builder 5.1.1 on SE in passive mode and VR with the copy deployment plan.
* RootDNA and File Watchdog loaded together with a verified deployment and
  output routing. Occupied Overwrite was rejected before any launch.
* A newly introduced unowned file blocked restoration, retained the lease and
  reported recovery required. Removing the fixture's file allowed a verified
  restore with the same lease.

These manager fixtures use MO2's Python plugin only for the third-party
managers. The independent host tests run without it. Manager callbacks
during actual gameplay and recovery across a crash still require separate
evidence. All runs used the shared queue and checked MO2 exit and restoration.

### Testing the lease-bound application route

For an isolated game-directory **copy** only, select a private directory
under `target/host-check/`, install the compiled `bridge-probe.exe` in the
portable MO2 root and put a byte-identical copy in the registered loader slot
of the private game copy. Create the empty marker `test-loader-only` in their
shared private parent. The witness admits a generated profile only with this
marker and byte equality. `check_environment.py` also requires a match with
the freshly built executable in `target/native` before any dispatch.
Never do this in an installed game or shared MO2 instance.

The development Autotest client's `launch_receipts.reserve` and `run_body`
supply the request, including the active lease. A foreign file added to the
private game copy after preparation must block dispatch with zero retained
launches. Remove the file, send the first dispatch, replay its idempotency
key, then issue a second reservation. Both observed handles must match the
client's loader receipt checks and distinct processes must exit with code 27.
The stand-in cannot launch a child. It tests the protocol up to the loader
boundary. Only the separately compiled process fixture tests parent links.
MO2 can generate `initweaks.ini` on dispatch, even when absent from the
donor. Bridge retains its identity and stamp before cleanup. An unrelated
file under that name still blocks restoration.

#### Automatic copy return

MO2 2.5.2 schedules an asynchronous start without dispatching the normal
finish callback. In a private VR game copy with Root Builder 5.1.1 autobuild,
place the stand-in in the sole winning Root folder and leave its target
absent. The witness allows this case only after the same binary comparison.
A verified launch captures the actual Copy manifest and file identities.
The client may observe `state=restoring`, `ready=false`,
`reason=deploymentReturnPending` and the same lease. After confirmed
loader exit and four idle observations the service rechecks the complete
build, sources, game files, backup and manager state. It only removes
unchanged additions and newly created empty directories and restores
verified stock bytes. Uncertain ownership leaves the lease blocked.
The service does not issue a broad Clear or assume that File Watchdog
sorted the contents of Overwrite.

The Autotest development client at `8737659` exercised two consecutive
launches on a disposable VR instance through the shared queue. A fixture
covering five copies included a stock replacement, nested new file and
an unrelated empty directory. Both rounds reached `prepared` again.
The separate `file_probe` exercises altered receipts, busy files,
replacement, unrelated additions and recovery without the organizer.
This verifies the stand-in process. Actual game output and crash recovery
are outside the observations.

### Native archive verification on 2026-12-31

Both 0.0.0-native archives built from `2e28a60` ran under MO2 2.5.2
through Launch Queue 0.6.0. SHA-256 identifies the exact pair.

| Archive | SHA-256 |
| --- | --- |
| Bridge | `47910ac0ebae3189894df82166f25702d05177ba5a259c3d23f5312dc5a2c9a3` |
| Research | `dc0f9da927814788a840f4d4f3806f7f489175258d80e62aea1a0fe4638da08a` |

All six Research modes ran on each organizer. The installed Autotest
0.9.0 client read the complete compatibility reports for 5 SE, 5 VR,
4 SE test and 25 VR test profiles. After mapping the copied profiles
back to their original locations and sorting JSON object keys, the
reports matched `44cd2a7` byte for byte. Against the published 2.7.0
archives, the only changes were ParallaxGen provider evidence, links
to that evidence and two recommendations. Both VFS batch routes
accepted 256 paths and declined 257. All four previous installations,
settings and original profiles were verified after rollback.

The Autotest environment client at `7104935` exercised prepare, verify
and restore independently of the game runner. One SE organizer required
a separate empty Overwrite for the positive case. Both VR organizers
refused to replace an existing deployment and passed with a private
stock game tree. Those substitutions applied only to environment tests.
The compatibility reports used the original mods, game and Overwrite.

In private SE and VR installations, each of the eight combinations of
Root Builder 5.1.1, RootDNA 1.2 (plugin version 2.0.0) and File Watchdog
4.3.1 ran once per edition. Four combinations correctly refused dual
root management. Each of the other twelve completed two guarded stand-in
launches and restored the profile. The Research window and HTTP result
referred to the same job in all sixteen cases. With no third-party
manager the organizer also ran without the Python plugin. No game,
real script extender, headset input or crash recovery was exercised.

### Environment regression tests on MO2 2.5.2

Use the native host and the unmodified manager archives in a disposable
installation. The `test-loader-only` marker is reserved for this fixture.
On SE without the Python plugin, the test requests only `Higher` and
`Skyrim.esm`. MO2 still activates additional required masters. Verify
that `Update.esm` is recorded in the selected copy before dispatch,
then compare all three hashes with `evidence.profileOrder` again after
two stand-in processes have exited. The independently computed subset
hashes in `projectedHashes` must still describe the original projection.
`compare_control.py` separately replays the host's rewrite and changes
a comment on disk. That later edit must invalidate authorization.

For the RootDNA fixture, prepare a real deployment in the private root
using the donor's definition. Verify one live link. For File Watchdog,
use a real runtime route on the donor and one occupied Overwrite entry.
With the matching managers installed, `check_environment.py` creates
a foreign profile lock or a second claim on the same game root. Each
claim must cause its own refusal, leave no disposable profile and
dispatch no process. Only after the foreign claims have been removed
and Overwrite is empty may the lease become ready. Verify that the
original profile retains its route and the temporary profile has none.

### File Watchdog and MO2 completion events

On disposable SE and VR installations, add an unclaimed marker to
Overwrite after dispatch. As long as it remains, restore must refuse,
report `recoveryRequired` and retain both the marker and the lease.
Remove only that fixture's marker. A later restore can then succeed.

The following control observations apply to MO2 2.5.2 with File Watchdog
4.3.1 before adding the Bridge tool adapter.
In a separate disposable profile, record both MO2 run callbacks. For
each adapter the two asynchronous application starts made by Bridge
had two start notifications and no finish notification. In an additional
SE control, calling `waitForApplication` returned the expected exit code
but MO2 supplied an empty executable name to `onFinishedRun`. The
marker stayed in Overwrite. The Bridge UI's reset was used only after
the private stand-in had exited and every process check was clear.

For a positive control, use a fresh isolated profile with an empty
Overwrite and add a single uniquely named marker. Select only the
verified stand-in described above in the regular MO2 executable list.
With the launch guard active, the normal MO2 Run button delivered the
full path and exit code 27. In SE and VR, File Watchdog moved exactly
one marker to the private profile's Other Overwrite Output. No equivalent
sorting can be inferred from the exit code alone. The Bridge never calls
the third-party callback itself.

#### Checking the native sorting adapter

Use the private stand-in, launch guard, manager archives and shared queue
described above. Never aim this test at an installed game or a user profile.
In each edition check both an empty Overwrite with no assignment and an
empty, enabled File Watchdog Runtime Staging output with a matching
`SKSE` assignment, version 7 manifest and manager-owned `meta.ini`.
Use the profile name `Bridge Native`. Place the empty flags
`test-loader-only`, `test-fw-ordinary` and `test-fw-output` next to
the private portable directory before starting MO2. After checking the
process and session, call `check_watchdog.standard(base, request, first,
bound)` with the local full-token request function used by the other live
checks. The probe refuses to overwrite existing files.

The stand-in writes five paths with Unicode names. Verify the original
manager journal and all bytes and digests across Community Shaders,
Faster File Copy, Cell Offsets and Other Overwrite. Repeat the operation,
then use a fresh ID for another dispatch and verify the first files again.
The witness records Qt show flags and window activation in
`watchdog-window.json`. One hidden tool invocation per routed launch is
expected. No dialog is expected for an unrelated tool or empty output.
Test these extra cases in independent fixtures.

* Add `test-fw-both` to the bound fixture for four USVFS writes and one
  direct write to its private Overwrite. Check both commands in one dialog.
* By default a late file blocks the final batch. With `test-fw-collision`
  a different file at the proposed destination must block it instead.
  Neither case may change the journal or lose either writer's data.
* For leases, omit `test-fw-ordinary`, keep the donor's staging sentinel
  and run `check_environment.py`. Verify two distinct preserved outputs,
  donor order and the complete restore. Repeat without `test-fw-output`
  for two verified `noOutput` receipts. Check RootDNA and Root Builder
  in separate fixtures.

The standalone `process_probe` also starts a short-lived test loader that
exits before its harmless child. It must not seal the routing boundary
until the observed child's exit time is available.

### Plugin activation and ordering

In a fresh private fixture only, run `check_plugin_edits.py --seed <portable>`
before MO2 starts. This adds three minimal generated ESPs in Higher. One
declares the parent as a master. The unrelated third plugin allows a real
order change. With the reserved host up, run the same script with
`<portable> <pid> <port> <full-token-file>`. The reader credential must not
have write access. On MO2 2.5.2 SE and VR the native route refused incomplete,
duplicate, stale and conflicting proposals. Both verified the order of
individual deactivations, byte-exact inverses, operation replay, persistence
and two complete GamePlugins write/read/refresh cycles. After the guarded
exit the fixture retained its three original inactive rows, original order
and ten distinct recovery files. Dispose of the entire private fixture
after confirming those results.

### VFS exports and program edits

The same run checks both forms of CSV export and compares paths and origin
chains through the tree and direct organizer walks. Counts depend on the
local game files. It uses the organizer's executable editor on a disposable
entry, including a Cyrillic rename, rejection of a collision in an inactive
profile, visibility changes, argument inheritance and per-profile output
and library settings. No program is run by these checks. MO2 2.5.2 ignores
a disabled forced-library flag when adding an entry with an empty library
list. Reject that request before committing. The file lock used for
a read-only observation must be released before asking Qt if the INI file
is writable. Check both profiles again after the editor and MO2 close.

### Removal and identity checks

The private executable-editor fixture also seeds a generated inactive mod
with a unique name and marker. It checks the read-only preview, denial for
a reader credential, missing consent, unsafe names, exact native prompt
and one execution despite delivery of a duplicate request. The test reads
the resulting mod list and plugin files and checks all other mods. MO2's
normal removal puts the generated folder in the Windows Recycle Bin.
Restore only that exact marker folder into its original disposable instance
after verifying the original path. Never empty the bin to clean a test.
Archive recycling is off for this scenario.

### Update checks without an account

`compare_updates.py` runs 2,048 generated file-role and date decisions
against the Python reference. `update_service_probe` supplies an in-memory
transport. It exercises page sharing by domain, the daily reserve shared
by callers, delays, malformed and incomplete inputs, cancellation while
the service is alive, and destruction with an outstanding reply. No live
Nexus account, credentials or network requests are used by these tests.
On isolated MO2 2.5.2 SE and VR, `check_host.py` checks the read-only
denial and repeated full-token lookups of local mods without Nexus IDs.
A successful offline check does not certify remote API availability.

### Installation and focus

`check_installation.py --seed <portable> installapplyidsprobe` prepares a
private fixture before launch. Use only the disposable host described above.
Once it is ready, run the script with
`<portable> <pid> <port> <token-file> installapplyidsprobe`. The probe
creates its own focus witness only when this private host has the foreground.
It records WinEvent changes from this MO2 PID even if Windows subsequently
restores the original window. Confirm the witness actually started in front.
The separate offscreen `progress_probe` checks a question, error, password,
manual UI, unrelated progress controls and a lookalike notification. The
guard must release its flag on exit. The tests never answer a real prompt.

Two consecutive passes in each isolated SE and VR organizer installed five
sample archives in distinct inactive directories per pass. The selected
inventories held 27, 8, 300, 7 and 61 files. Each pass checked all 403 files
against preview SHA-256, both FOMOD plans and all four ZIPs against Python
ZIP reads. The external witness retained focus. In a separate negative
control with no initial `archives.txt`, a Windows OperationStatusWindow
briefly activated about 250 ms after the HTTP response. The stock Profile
constructor normally creates this file. See MO2 2.5.2
[Profile](https://github.com/ModOrganizer2/modorganizer/blob/v2.5.2/src/profile.cpp),
[OrganizerCore](https://github.com/ModOrganizer2/modorganizer/blob/v2.5.2/src/organizercore.cpp),
[MessageDialog](https://github.com/ModOrganizer2/modorganizer/blob/v2.5.2/src/messagedialog.cpp)
and [InstallationManager](https://github.com/ModOrganizer2/modorganizer/blob/v2.5.2/src/installationmanager.cpp).
Manual FOMOD workflows and third-party dialogs remain outside this test.

### Path analysis in isolation

The normal native host build also runs `check_paths.ps1`. The C++ probe
uses UIBase's plugin list interface and the production Qt scheduling and disk
code. The probe holds the sole disk slot for 100 ms and creates the requested
file from a timer before releasing it. It requires two observations on Qt, a
responsive timer, a positive result for that late file and 256 ordered rows.
Reversing plugin enumeration alone preserves the result.

A profile change, mod order change, mutation generation, plugin activation,
priority or load order, provider switch or target change invalidates all 256
rows. A failed second plugin observation must instead return unknown. The
directory checks include a private NTFS junction at the mod root, above it,
inside it and as the last component, a non-directory ancestor, an absent
root, missing descendants, duplicate names, Unicode and a path over 260
characters. The probe uses a delayed work queue and local files. It does not
measure the delay of the organizer's own callbacks on a particular machine.

### Portable game checks

Build `game_probe.exe` with `native_probe.ps1` and the worker with
`native_research.ps1`. Use an x64 PowerShell at the repository root.
The game DLL test is opt-in because it loads the games installed with the
specified MO2. The second command needs a matching Python reference package.

```powershell
python -I -B development/src/test/native/check_games.py target/native/game_probe.exe $Mo2
python -I -B development/src/test/native/compare_worker.py target/native-research/research_worker.exe $Mo2 --fixtures-only
```

The first check pins UIBase and eight game DLLs from MO2 2.5.2. Each
separate process uses only the [documented pre-init methods](https://github.com/ModOrganizer2/modorganizer-uibase/blob/44201d70f7c1a6cda55da86458dc5b8b4665c47b/src/iplugingame.h)
of a real plugin. It never starts MO2 or a game. On 2026-12-31 all four
local distributions passed all eight probes. Skyrim SE and VR were
detected. The other six were not detected. All eight rejected an empty
directory and a master marker alone. With an empty Data directory, even
a zero-byte file with the expected executable name passed `looksValid`.
This demonstrates why directory recognition alone cannot verify a game.

| Game reported by the DLL | Binary marker | Master marker | Container name tested | Compatibility mode |
| --- | --- | --- | --- | --- |
| Starfield | Starfield.exe | Starfield.esm | BA2 | Refused |
| Fallout 4 | Fallout4.exe | Fallout4.esm | BA2 | Refused |
| Skyrim (LE) | TESV.exe | Skyrim.esm | BSA | Refused |
| Skyrim Special Edition (SE and AE share this plugin) | SkyrimSE.exe | Skyrim.esm | BSA | SE rules, check runtime separately |
| Skyrim VR | SkyrimVR.exe | SkyrimVR.esm | BSA | VR rules |
| Oblivion | Oblivion.exe | Oblivion.esm | BSA | Refused |
| Fallout 3 | Fallout3.exe | Fallout3.esm | BSA | Refused |
| New Vegas | FalloutNV.exe | FalloutNV.esm | BSA | Refused |

The second check feeds each game identity to the native and Python
readers. It compares saved rows, filenames, loose file precedence and
disabled providers. The synthetic star marker is an input to the reader.
For games other than SE and VR, unknown state for an unmarked line or an
absent primary master stays explicit. The tests use synthetic archive-name
markers, so no BA2 parsing or in-game archive lookup is implied. They do
not call a live game plugin's order writer or establish plugin support for
a particular edition. The six unsupported compatibility requests must
return an explicit error. A synthetic session and a loaded pre-init DLL
are both distinct from a running organizer with an initialized game and
real profiles.
