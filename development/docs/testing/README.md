# The checks

[Русский](README.ru.md) · [HTTP API reference](../../src/main/plugin_mo2aibridge/API.md)

## Native products in 3.x

[3.1.0 verification results in Russian](3.1.0.ru.md)

[MO2 and Research](../../src/test/native/README.md) · [Vortex and report comparison](../../src/test/vortex/README.md)

## Reference checks for the 2.x Python implementation

Run from the repository root against an isolated MO2. Add `--offline` for local checks.

```
python development/src/test/run.py
```

All registered suites in a row. The suites that need MO2 are skipped with a plain word when it is not
running — a skip does not count as a failure.

Use `python development/src/test/run.py --offline` to skip live suites without even probing a running manager.

The runner creates disposable storage under `development/src/test` and removes it on exit.
To include [profile research](../research.md) and the two compatibility suites,
put the extracted `research` folder containing `mo2_readers` on `PYTHONPATH`.
The tests import the analyzer from this checkout. The offline `test_research.py` uses synthetic
profiles and an ephemeral loopback server. The optional `examples/BridgeProbe.cs` source
provides a disposable test window for `test_busy_live.py`.
`test_generators.py` checks physical layers, output targets, alternative OSP
projects, HKX labels and independent input and output CRCs. It uses temporary
fixtures without invoking generators.

### Download-aware shutdown on MO2 2.5.2

The [offline Qt tests](../../src/test/test_download_activity.py) exercise
unfiltered rows, resets, translations, staleness, independent listeners and
late cancellation. Use [the API contract](../../src/main/plugin_mo2aibridge/API.md#live-download-activity)
for the target fields and the difference between a scheduled and an observed exit.

The HTTP handoff test holds the Qt timer after `POST /window`. Check that the
operation is acknowledged while `GET /session` still reports `mo2ClosePending`
and `mutation.op=mo2Close`. A competing `POST /profiles/select` must return
`mutationBusy` without invoking the native selector. Run the callback and check
the reservation is released. Replaying the refused operation ID must return
the original refusal. A late download must cancel the close before it reaches
the native window.

For an end-to-end check, reserve one existing test instance at a time.
Preserve the installation, INI, settings and profile files. Use a temporary
profile, a private empty download directory and a loopback HTTP server.
Keep game processes stopped. Exercise these steps on both SE and VR.

1. Have a temporary MO2 tool call `startDownloadURLs` for two distinct ZIPs.
   Send 64 KiB of each and hold the rest. Start the owned Autotest shutdown
   path. Reject an earlier idle observation. A one-second Queue wait must
   expire while both files are in progress.
2. Release one file, leave the second open beyond the old 12-second shutdown
   window and check for one active transfer. Complete the second file.
   Check independent listeners and the events from the same boot.
3. In a separate race check, start a third download following the first idle
   and before the final client check. Require zero close requests until this
   file is complete and the model has settled again.
4. Start a fourth download immediately after acknowledgement of a scheduled
   request, before the 150 ms Qt callback. Match the deferral to its exact
   operation. Require a new idle generation before one fresh request.
5. Verify the exact file set once the final rename and metadata writes settle.
   Check the bytes, SHA-256 and ZIP integrity of every download and confirm
   the final directory contents again after process exit.
   MO2 can leave a companion `.unfinished.meta` after a completed transfer.
   Distinguish this metadata from an incomplete `.unfinished` archive.
   Verify the original PID exited normally, restore and verify the prior
   installation and profiles, then release the reservation and remove fixtures.

On 2026-12-29, both test instances passed this procedure with Bridge
`8f23242` and the Autotest client `8fa3bdf` combined with `dcf68d3`.
The shared queue (0.5.1) reserved the host. The candidate Queue (0.5.5)
observed the live transfers. A test controller invoked the owned shutdown
path without starting Skyrim.

| Instance | Fourth transfer started after the first acknowledgement | Final close request after transfer four finished | Valid ZIPs | MO2 exit code |
| --- | ---: | ---: | ---: | ---: |
| SE | ≤ 32 ms | 2.32 s | 4/4 | 0 |
| VR | ≤ 21 ms | 2.27 s | 4/4 | 0 |

These timings are observations from the test runs. The regression check
is that the first operation was explicitly deferred and the final request
followed a fresh idle observation.

An additional regression test on SE used one live model with 1,133 rows.
Five empty files were already paused when MO2 started. The original observer
blocked exit even with no active or pending transfers. The corrected observer
reported five `preexistingPaused` entries. MO2 exited normally after the
guarded request. All five partial files and their metadata were unchanged.
The Qt tests cover a resumed transfer returning to pause, new pauses, ambiguous
identities, nonempty files and a file change before the final Qt callback.

### Package check

Run from the Bridge repository using Python 3.11+ and 7-Zip. Point `$auto` at a
Skyrim Autotest Git checkout that contains the shared reader commit pinned in
[`readers.lock.json`](../../tools/readers.lock.json).
Install [CPython 3.11+ x64](https://www.python.org/downloads/windows/) for the worker.
The packer checks the pinned Git blobs, SHA-256 values, upstream version and MIT notice.
It does not fetch dependencies or package an interpreter.
Set `$out` to an empty build directory and `$seven` to the path of `7z.exe`.
Use a Python environment with PyQt6 for the tests. To check an additional worker,
repeat `check_research_bundle.py` with `--worker-python X:\path\to\python.exe`.
This selects an interpreter for the synthetic test host only.

```powershell
python -B development/tools/pack.py $out --seven-zip $seven
python -B development/tools/pack_research.py --output $out --seven-zip $seven --autotest-repo $auto
& $seven x "$out\mo2aibridge-2.7.0.7z" "-o$out\plugins"
& $seven x "$out\mo2aibridge-research-2.7.0-windows-x64.7z" "-o$out\plugins"
$plugin = Join-Path $out 'plugins\mo2aibridge'
python -B development/src/test/check_research_bundle.py "$plugin\research" $plugin
$env:PYTHONPATH = "$plugin\research"
python -B development/src/test/run.py --offline
```

The bundle check uses the extracted host, worker and Research analyzer with a synthetic organizer.
The tests start an authenticated local HTTP server, run native reads through the
Qt dispatcher and cover all six modes, nested findings, partial inputs, saved scope, cancellation and timeouts.
The menu test opens the modeless Qt report and checks that the API returns the same
single-profile result under the ID displayed in the window.
Keep these files separate from real installations. A passing package test does
not establish that an installed copy is loaded by MO2.

### Analyzer transfer check (2026-12-29)

The pre-transfer installation used Research manifest `f6aafbe4586a0d8bf3ba9ec51cb118bcc6de024bfb8f9865d918791a203da8c6`.
The replacement used Bridge `8e2ef9a` and the HTTP client in Skyrim Autotest `40b70d6`.
For each instance we served each package on loopback with a test organizer pointing
at the same real profile and mod roots. The worker and client ran separately.
We checked the instance, active profile and server boot, then compared the full
reports as UTF-8 JSON with sorted object keys and unchanged array order.
The INI and the bytes or absence of modlist, plugins, loadorder, settings and archives
documents were checked for changes. A temporary extra profile invalidated the first
VR test comparison. The repeat used a quiet interval in the shared launch queue.

| Instance | Saved profiles | SHA-256 of both normalized reports |
|---|---:|---|
| SE | 5 | `0490a8a9ee1a2782a33b713acc341eea55557f05c276162492836a1ece4ac08f` |
| VR | 5 | `72ed1ebe763e432dbda425ae7688751ad7d0e8b5c27341a3493720f4e54b01c3` |
| SE test | 3 | `cccb1550e149f981960e4f944e348e9c9887d0a52fa0c9e17efa4493767e451e` |
| VR test | 25 | `c8e8eb3f8c43cd9744d06a7063fa030a38f8c1d88c24ca7b909158e6dc6dbed3` |

All four reads completed. Findings are part of the comparison. These hashes
identify the inputs at that time and will change as profiles evolve.
Neither MO2 nor the games ran in this check. Native VFS coverage requires a separate run.

### Compare the projected loose files with MO2

Use an already running isolated profile with archive parsing disabled, a research
token, the extracted Research folder, and the exact active profile name.

```powershell
& $python -B -I -X utf8 development/src/test/compare_project.py --research "$plugin\research" --instance $instance --profile $name --port $port --token-file $researchToken --absent textures/absent.dds
```

This read-only test prints JSON. It checks the physical winner and full origin
chain of every `project --view vfs` path against `observe`, plus explicit absence
controls. To detect unexpected paths too, use repeated `--inventory` arguments
with existing full Data CSVs from normal and `legacyWalk: true` exports. Check
each export's `complete` flag and profile separately. Snapshot or input drift
invalidates the comparison. Exit codes are 0 for agreement, 1 for differences
and 2 for an unavailable comparison.

Payload verification is off by default. Add `--hash-up-to-mib 32` to independently
hash each winner up to 32 MiB after the mappings agree and verify it through
`observe`. See `hashes.verified` and `hashes.skippedLarger` for coverage.
A hash mismatch aborts verification with code 2.

### Archive members and profile changes

Exercise archive parsing separately from the strict loose-file comparison above.

1. In an isolated test profile, enable archive parsing and mount a known BSA.
   Override one member with a loose file in Overwrite. Prepare a second test
   profile with the archive disabled and the test mod priorities changed.
2. Compare paths, winners and provider chains in both complete exports with
   `observe.sample(..., paths=...)`. A blank archive name in the fast export
   with `archiveOriginCoverage=unknown` is inconclusive. Check the archive name
   through `legacyWalk` and `observe`. Account for every projected loose file.
3. Confirm extra members have `archive-member` status with no loose path or
   per-member SHA-256. Check that Overwrite wins the contested path, the archive
   remains an alternative and the digest belongs to the loose file. An archive
   member must fail both an absence assertion and a loose-file pin.
4. Switch between the two test profiles during a series of observations.
   Discard the series on a profile or event change. Use a fresh snapshot to
   compare the second profile and confirm the original chains after switching
   back. Verify restoration before removing temporary inputs.

The wording of the checks is localised the same way the plugin's is: the catalogue lives in
`locale\<language>\`, and `MO2AIBRIDGE_LANG=ru` runs the same suites in Russian. English is the
default. There is no English duplicated inside the code as a fallback — a missing key is meant
to be loud, not papered over.

| Suite | Needs MO2 | What it checks |
|---|---|---|
| `test_sources.py` | no | source hygiene: no control characters and no paths to one machine, everything compiles, every module is described in both READMEs, and the release archive really carries the translations |
| `test_busy_logic.py` | no | the busy logic against a stand-in `IOrganizer` |
| `test_archive_resources.py` | no | scratch cleanup after timeout/spawn/list allocation failure; full/selected guards and shared mapping contract |
| `test_plugin_state_bytes.py` | no | exact BOM/codec/EOL preservation and recovery bytes while changing only activation markers |
| `test_launch_validation.py` | no | malformed/nonfinite/oversized waits refused before process creation |
| `test_launch_observation.py` | no | operation correlation, verified launch identities and native Win32 exit observations using disposable processes |
| `test_modalui.py` | no, uses PyQt6 | visible modal text, disabled buttons, nested windows and editable-input exclusion |
| `test_research_ui.py` | no, uses PyQt6 | optional menu, active profile, nonblocking polling, cancellation, agent job ownership, filters and JSON copy |
| `test_vfs_verify.py` | no | batch VFS observations, archive and loose-file distinction, hash limits and consistent profile evidence |
| `test_update_targets.py` | no | pure update verdicts, game-scoped identities, absent downloads and per-sweep page reuse |
| `test_busy_state.py` | no | deterministic concurrent callbacks, stale observations, mixed launch ownership and detached snapshots |
| `test_i18n.py` | no | that the languages agree on keys and substitutions, that every key is used, and that `t()` keeps `key` positional |
| `test_policy.py` | no | the update rules against a table of made-up Nexus pages: the verdict and the reason for each, and that the rules import nothing of the network, MO2 or the disk |
| `test_transport_offline.py` | no | the transport on a real loopback socket: a taken port refuses, a bad request is 400 and a broken bridge is 500, no token means 403, and the port falls silent after a stop |
| `test_contract_offline.py` | no | the route contract against a stand-in `mobase` (`fake_mo2.py`): reply keys, both locks, writing `plugins.txt`, installing into a real temporary folder |
| `test_inspection.py` | no | API coverage, individual and aggregate reads, profile consistency, FOMOD and file evidence |
| `test_mutation_failures.py` | no | Failed persistence, retry repair, backup preservation, unreadable selections, uncertain inventories and dispatch-time busy checks |
| `test_order_persistence.py` | no; some checks need PyQt6 | native-shaped disk/order persistence, primary omissions, disabled-plugin priorities, partial writes/recovery, identity/busy guards and real Qt asynchronous refresh completion |
| `test_native_adapter.py` | no; some checks need PyQt6 | one-use native installer selection, original native tree identity, cancellation and exact Downloads source-row refresh/readback with mocked MO2 APIs |
| `test_install_accounting.py` | no; metadata checks need PyQt6 | archive/hash/selection identity, exact file mapping and payload verification, native metadata/provenance readback, incomplete accounting and foreign-target rollback refusals over scratch files |
| `test_mod_removal.py` | no | pending-profile preservation, asynchronous refresh, stale setup, persistence failures, archive retention and same-operation replay |
| `test_modui.py` | no; needs PyQt6 | real nested Qt confirmations, canonical model-row binding, native false/cancel/failure, stale identities, unsupported controls and timer cleanup |
| `test_routes.py` | yes | live route and lock checks on a disposable profile |
| `test_plugins_txt.py` | yes | that plugin state reaches `plugins.txt` and survives a refresh |
| `test_install_modes.py` | yes | FOMOD options and plan, native install, verify, remove and reinstall in a disposable instance with local Downloads fixtures |
| `test_busy_live.py` | yes | the lock against a real running program |

**The standalone suites and the acceptance suites see different code until MO2 is restarted.**
The first import the package from disk; the second speak HTTP to the plugin that was loaded when
the manager started. After an edit the standalone suites talk about the new version and the
acceptance ones about the old; they agree again only once MO2 has been restarted.

Tests live in `development/src/test` and import the host explicitly from
`development/src/main/plugin_mo2aibridge`. The sibling `mo2aibridge_research`
package is loaded only by the research checks.

The name MO2 knows the plugin by, the checks ask the plugin itself — the `PLUGIN_ID` string in
`__init__.py`; the name of the token file comes from it too. Assembling it from the folder name
is not allowed: in the repository the folder is called `plugin_mo2aibridge`, and in MO2's
`plugins\` it is `mo2aibridge`.

There are no paths to one particular machine: the module root is derived from the file's own
location, and the port comes from `MO2AIBRIDGE_PORT` (8930 by default).

`test_busy_live.py` checks the write lock while an external tool occupies MO2.
Register the disposable window in the isolated manager and set
`$env:MO2AIBRIDGE_TEST_APP = 'BridgeProbe'` to its exact registered name.
The test closes the window through Bridge. An unset name or an already busy manager
skips this test with code 77. A failed launch of the selected tool fails the test.

`fake_mo2.py` is a stand-in `mobase` and `IOrganizer` over a real temporary folder with a
profile, a `plugins.txt` and a few mods. It exists so that the contract can be checked without a
running manager and, above all, against the code that is on disk right now.

## What these checks have already caught

**The busy state went blind exactly when it was needed.** The check erased its own launch
bookkeeping when it found no live process of a familiar name in the system: a record with no
process looks like rubbish. But MO2 reports completion itself, and until it has, its lock still
holds — so the record was not rubbish but the only evidence. A real case: a service raised by
another plugin from inside the game outlived the game, MO2 honestly showed "locked", and the
bridge answered `busy: null`.

**The opposite trouble.** If the bookkeeping is simply never erased, a record hangs forever: MO2
reports completion only for what it waited for itself, and a `startApplication` launch from a
plugin is not something it waits for. Found by a live run against a tool — the tool closed, and
the bridge still considered itself busy.

**Plugin state did not reach the file.** `setState` changed the list in memory, MO2 rewrote the
file on exit, the game started from the file, and a refresh between the edit and the exit
read the file back. Three runs in a row the plugin stayed disabled while the reply said
`applied: true`.

**The first version of that fix broke the file format itself.** It read in ordinary text mode,
where Python collapses `CRLF` into `LF` — and the write changed all 96 lines. That is why the
suite carries a separate check of the line endings.

**The paths to 7-Zip never matched.** In `services.py`, instead of `\7` in
`C:\Program Files\7-Zip\7z.exe` there stood BEL characters (0x07): some tool along the way read
`\7` as a character code. Installing worked only because `7z` happens to be on `PATH` on this
machine. Found by reading the code rather than by a check — which is why the standalone suite
now looks for control characters in the sources.

**A busy port was taken silently.** `HTTPServer` declares `allow_reuse_address = 1`, and on
Windows that lets a second bridge bind an address that is already being listened on. It wrote
"listening" into its log and received not one request. The transport suite now takes a port and
demands a refusal.

**A mistake in the request was indistinguishable from a broken bridge.** Both came back as a 500
with a traceback, so a caller could not decide whether to fix the request or retry it. Now a
`ValueError` from validation is a 400 and everything else is a 500 — and the suite holds both
apart.

**A locale folder shipped empty.** When `locale\` became a folder per language, the walk in
`pack.py` stayed one level deep and took zero translations into the archive — the released
plugin would have spoken in bare keys. Invisible until release day, so `test_sources.py` now
asks `pack.py` itself what it is going to take.

An optional native Qt regression suite is `python development/src/test/test_profileui.py`. It requires standalone PyQt6, uses offscreen dialogs and temporary profiles, and never accesses installed MO2. It verifies nested dialog completion, cancellation, timeouts, missing controls, and preservation of unrelated modal windows.

Standalone PyQt6 protocol regression checks: `python development/src/test/test_protocol.py`.
Covers expired queue cancellation, started pending work, HTTP retries, boot/profile/instance identity,
clone/select readback, shutdown and Windows process identity. No installed MO2 or game is accessed.

For a separately installed package, set `MO2AIBRIDGE_TOKEN_FILE` to its token file path.

`python development/src/test/test_health_logging.py` requires standalone PyQt6. It checks a cold
health request with a deliberately undrained Qt queue, cancellation without a
late cache lookup, cached busy evidence, ordinary write-guard lookup, and actual
Qt logging round trips for Cyrillic, other Unicode and literal percent signs.
It uses disposable fake organizer data, not installed MO2.


Release 2.3.4: run.py also invokes test_patch234.py (32 failure/identity checks),
test_http_limits.py (real bounded loopback inputs), test_lifecycle.py (real Qt with
fake native lifecycle), and the existing profileui/protocol/health suites.
The four suites requiring PyQt6 skip explicitly when it is unavailable; release
validation runs them using a Qt-enabled interpreter. No live manager is accessed
by those suites. Live acceptance remains separate and requires an isolated instance.

## Installation regressions in candidate 2.3.6

`test_archive_listing.py` preserves final empty 7-Zip fields across LF/CRLF and
refuses malformed/unsafe/encrypted/duplicate records before extraction side effects.
`test_provenance.py` checks historical raw receipt retention, stale/current/unknown
native metadata, bounded unavailable evidence and the absence of hash certification.
Native adapter/accounting tests cover one source at two unique destinations. These
use synthetic scratch fixtures and are not live MO2 acceptance.

RAR4/RAR5 checks in test_rar_archives.py generate self-authored STORE fixtures, verify them with real 7-Zip, and cover full/selected extraction, source reuse, closed stdin and volume refusal. Compressed author archives are external evidence; fixtures contain no third-party payload.

## Candidate 2.3.7 lifecycle regressions

`profile_preservation.py` compares caller-captured bytes of every disposable
profile, including inactive profiles, after selection, normal close and restart.
Only explicitly named new disabled catalogue rows may be projected out of
modlist.txt; original names/flags/order/comments/BOM/EOL and every other file
remain exact. Missing/extra files, duplicate identities, unknown/active additions
and empty snapshots never pass. It performs no IO or restoration and does not
establish the responsible native writer. `test_profile_preservation.py` checks
these contracts with synthetic bytes. Live acceptance must capture actual bytes
at each phase; these offline tests cannot certify native profile preservation.

`test_operation_lifecycle.py` uses real Qt with a fake host: failed scheduling,
immediate pending replay, mutation exclusion, nested-event lease retention,
post-stop reconciliation/draining, retained old-boot outcomes, bounded redacted
stages and process-handle retirement. `test_update_targets.py` adds exact callback
identity, late/tokenless/foreign replies, closed lifetimes, monotonic concurrent
pacing and a real Qt queue-stall counterexample. `test_snapshot_contract.py`
checks supplied target guards and truthful observed divergence. Removal tests
retain selected-install evidence and ensure malformed native receipts cannot
make a destructive outcome unencodable. No installed manager or Nexus is accessed.

## Foundation selection and current-state verification

`test_archive_resources.py` covers synthetic1833-member FOMOD selections, original
member names, excluded alternatives, Windows/archive link/collision guards,
indexed path-free mapping refusals and actual selected extraction with7-Zip.
`test_install_accounting.py` retains strict checkpoint/provenance/Installed ordering
and adds nestedFOMOD native-adapter inputs plus safe inventory/hash failure stages.

`test_installation_audit.py` exercises advisory preview and independent verification
over disposable fake-host files and real QSettings/7-Zip/Qt when available. A separate
passive DownloadList fixture checks exact path identity without refresh/filter changes.
The verifier preserves original failed outcomes and missing provenance, rejects
extra/corrupt payload, wrong/missing IDs, changed context/archive and active Bridge
mutations. Neither these fixtures nor successful real archive extraction constitute
native MO2 installation acceptance.

## Client master checks

`examples/master_checks.py` separates unique case-insensitive master membership,
actual-file active dependency edges and expected full plugin priority order,
including disabled plugins. Raw API/file sequences remain unchanged. It performs
no HTTP, filesystem or manager operations and does not verify VFS bytes or runtime
compatibility. `test_master_examples.py` covers order-only differences, duplicates,
real missing/extra names, missing/inactive/late masters, disabled dependents,
disabled full-order positions and ambiguous snapshots over synthetic inputs.

The offline runner also checks exact mod identity, plugin dependency steps and inverse operation eligibility.
