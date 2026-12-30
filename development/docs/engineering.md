# MO2 ApI Bridge | Engineering notes

## 1. What this is

Mod Organizer 2 saves profile lists and mod files on disk. While it runs, its live models
and virtual `Data` view can differ from those files. An external edit can need a refresh
or be overwritten when the manager saves.

**MO2 ApI Bridge is a Python plugin that runs inside MO2 and exposes a local HTTP API.**
A script or an agent can read the live profile and file winners, request supported setup
changes, and launch registered tools through the active VFS. The server binds to loopback,
with 8930 as the default port. GET and POST requests need an `X-Token` header. The Bridge
generates the token every time its server starts and writes it next to the plugin.

### The contract it must keep

- **The bridge only executes. The caller remembers.** It retains boot-scoped launch records, bounded operation outcomes and retry keys;
  the caller owns rollback decisions and durable reversal data.
- **The bridge decides nothing** for the caller: it does not guess a "correct" priority, does
  not pick between options, does not roll anything back on its own.
- **The bridge delegates nothing back.** If an operation needs an archive unpacked, files
  copied, a folder removed — it does that itself, rather than answering "do this by hand".
- **Every reply to a change must contain everything needed to reverse it**: what was there
  before, what is there now, where the files went. This is not a convenience; it is the only
  safety net the caller has.

---

## 2. Layout

See [dependencies and reproducible inputs](dependencies.md) for the build and runtime environments.

The two packages share the [source directory](../src/main/README.md).
`plugin_mo2aibridge` contains the MO2 host, locale and HTTP contract.
`mo2aibridge_research` contains the private worker and profile readers for the optional Research API.
The packagers `development/tools/pack.py` and `development/tools/pack_research.py`
take user guides from `development/docs/plugin` and `development/docs/research`
and the MIT license from the repository root.
Tests and fixtures live in `development/src/test/` with [instructions](testing/README.md); generated artifacts
belong in ignored `target/` or an explicit external build directory. Root READMEs
describe build and installation. The plugin READMEs cover settings and module ownership.
The [HTTP reference](../src/main/plugin_mo2aibridge/API.md) is also the response document
for `GET /help`. The offline tests compare each method and path against `Services.routes()`.

Only runtime package files ship. The installed directory in MO2 must be
`plugins/mo2aibridge/`, because Python takes the package name from that directory.
`PLUGIN_ID` remains a literal string in `__init__.py`; never derive it from the
source directory. The packer writes the correct installed package name.

### Background profile analysis

The optional extension lives in `plugins/mo2aibridge/research` on disk. The host
imports only its controller, `research_jobs.py`. To start a job it captures the current
instance paths, profile, event cursor and mutation generation on the Qt thread.
An HTTP handler returns the job id. A background thread checks the manifest hashes,
then starts the selected local CPython executable in isolated mode. The interpreter and its dependencies stay outside the distribution.
The process reads its input on stdin. It has no general file or command arguments.
The local manifest detects unintended changes. Only install trusted releases.

All six modes use the host API. Only `observe` requests live data over the private pipe.
`downloads` joins each instance's local mod metadata and profile markers with the shared
Downloads catalog. It uses the same pinned reads as the full projection and skips the
recursive Data scan. Only explicitly selected archives are opened to hash their bytes.
The [API reference](../src/main/plugin_mo2aibridge/API.md#shared-downloads-and-local-installations)
defines the association strengths and their limits.
The parent binds each pipe to this server's port and a per-job key. Only session,
events, ping, snapshot and the two VFS batch reads are accepted on the pipe.
All organizer calls still use the host's existing Qt dispatcher. File scans, profile
parsing, checksums and generator analysis execute in the worker. The host repeats
the identity and change checks before retaining a report. These checks cover
observed changes and cannot create an atomic snapshot of the filesystem.

Research owns the [compatibility analyzer](../src/main/mo2aibridge_research/compatibility/).
The worker calls `mo2aibridge_research.compatibility.check.inspect_saved(saved)`.
It accepts only its own verified export or a previous `saved` result held by this server.
The engine builds one shared index and rechecks its inputs. It owns format parsers,
classification and recommendations. The host relays the original report unchanged,
mapping `readComplete` to the job's `complete`. Private protocol 2 transfers one profile
per message, followed by the report header with ordered profile names. The host checks
the order, worker exit and MO2 boundary before publishing anything. A timed-out or
interrupted exchange cannot expose a partial frame set.

Skyrim Autotest is an HTTP client for this mode. The report retains the schema
`skyrim-autotest/compatibility/1` for existing consumers. The engine and its tests
moved from Skyrim Autotest tree `d15f10b52a3f7f9229256407453b012728a6f584`
(`development/tools/compatibility` at `7cccc54983cf582606ad8cac39aa199636ea8969`).
The release build consumes three Python readers from a [pinned Git revision](../tools/readers.lock.json). `mo2_profile` handles physical paths and order documents, `bridge_vfs`
validates observations and `pex_format` reads script declarations. Their only
dependencies are in the Python standard library. The packer places them in
`mo2_readers` and records their provenance in `manifest.json` under `sharedReaders`.
The packaged worker needs neither an Autotest process nor its source tree.

The latest three jobs are held in memory for one server boot. Cancelling a job, timing out or
stopping the service terminates only the owned helper. The plugin never starts
a game or generator through this interface. The [API reference](../src/main/plugin_mo2aibridge/API.md#optional-research-extension)
defines lookup, retention, selection and limits.

Use the [repository branch workflow](../../README.md#source-and-release-layout).
Independent features can use separate local Git worktrees. Merge only finished
feature branches into the intended release so unfinished work stays isolated.

Version 2.3.6's exact packaged runtime passed isolated MO2 2.5.2 native acceptance
with a synthetic ZIP and positive source IDs: install/checkpoint/provenance,
Installed/Uninstalled accounting, guarded removal, replay and manager-restart
readback. No game was launched. RAR4/RAR5 STORE checks use real 7-Zip outside MO2;
they do not establish native RAR installation or compressed/solid codec coverage.
Historical receipt existence is not current installation proof: `/mod` preserves
`installProvenance` and adds metadata-only `installProvenanceStatus`. Matching
metadata never certifies present archive/payload bytes or FOMOD compatibility.

---

## 3. Layers

The table describes the intended boundaries between the host, transport and domain code.

| File | Knows about | Knows nothing about |
|---|---|---|
| `winapi.py` | Windows processes and windows | MO2, networking |
| `nativelists.py` | supported Qt list shapes, proxy traversal and translated state labels | archive identity, changes and shutdown |
| `downloadactivity.py` | Qt download model, quiet interval, guarded close | queue storage, archive contents |
| `downloadchannel.py` | Windows notification and current process lifetime | Qt, launch rights, files on disk |
| `operations.py` | retry keys and worker outcomes | MO2, Qt widgets |
| `runtime.py` | threads, sockets, JSON, the token | what the routes do |
| `services.py` and the domain files | `mobase` and the setup | HTTP, JSON, tokens |
| `nativeui.py` | MO2 2.5.2 ModList removal, exact confirmation and native profile dialogs | HTTP, profile persistence policy |
| `plugin.py` | the MO2 plugin lifecycle | it does nothing by hand, it only wires things |
| `i18n.py` | strings | across all layers |
| `journal.py` | levels and sinks | where a written line goes, and what happens when a sink dies |

Declare each Endpoint once in services.py. Bind it to a domain method at startup.
Only fresh POST reads bypass operation replay. Preserve existing tracking for install audits.

---

Pure domain decisions belong in functions with explicit inputs: `archives.py`
validates paths/listings/mappings, `provenance.py` compares metadata, and
`updatepolicy.py` calculates update verdicts without modifying inputs. Launch
normalization and plugin-marker transformation are also pure. Keep organizer,
filesystem, process and network access in adapters; do not add stateful classes
for calculations. `ArchiveExtractor` owns process/scratch lifecycle; `Installer`
coordinates native installation. `Reader` snapshots host state and attaches
metadata evidence. Retain the Services facade and existing HTTP contracts.

Historical receipt decoding rejects nonfinite numbers, including exponent overflow,
without discarding raw evidence. Pre-delete JSON checks use allow_nan=False; Python's
default NaN/Infinity output is not interoperable JSON. Keep this check before removal.

### Launch Queue notifications

Bridge reads the unfiltered MO2 2.5.2 download model on the UI thread.
The [HTTP contract](../src/main/plugin_mo2aibridge/API.md#live-download-activity)
describes the same observation available to Queue. A model reset temporarily
blocks closing. A fresh scan must confirm a quiet period of at least 1.5 s.
The one-second heartbeat expires after five seconds without a valid sample.

Windows clients in the same session open the existing 2,048-byte mapping
`Local\MO2Bridge.Downloads.1.<pid>.<birth>` read-only. Its header holds two
little-endian uint32 values, JSON byte length and CRC32. The ASCII JSON follows.
The checksum detects a torn copy. Process identity, boot and ownership require
independent checks. No file names or credentials go into the mapping.

For each generation the publisher creates a manual-reset event with the same
base name plus `.<serverBootId>.<seq>.changed`. It publishes the new frame
before signalling and retiring the previous event. All subscribers wake.
If the previous event is already gone, the reader immediately rereads the
mapping. Heartbeats preserve the generation. Teardown invalidates the frame
before waking the remaining readers. Missing evidence always blocks closing.

## 4. The two locks

**Busy lock.** While a game or tool runs under MO2, the virtual `Data` is mounted into another
process. Changing mods, order or plugins then means the running program sees one setup while
the files on disk describe another. Setup changes are blocked while the manager is busy.
Reads remain available. Three independent observations determine whether MO2 is busy.

1. MO2's own callbacks (`onAboutToRun` / `onFinishedRun`) — they know about launches through
   the manager but do not survive a missed `onFinishedRun`.
2. Process enumeration — it knows the truth about live programs but cannot tell a launch
   through MO2 from one beside it. **Only this source catches the game**: MO2 starts it via
   `sksevr_loader.exe`, which exits immediately, leaving `SkyrimVR.exe` under a different name.
3. Whether MO2's main window is enabled — the closest thing to what a person sees.

**Irreversible lock.** Operations marked `!` in the
[HTTP reference](../src/main/plugin_mo2aibridge/API.md#irreversible-operations)
require explicit acknowledgement. A refusal gives the caller the path to `API.md`.

---

## 5. Regression history

Every line here is a past failure. The reason is given so nobody is tempted to simplify it away.

| Where | What looks odd | Why it stays |
|---|---|---|
| `i18n.t(key, /, **kw)` | positional-only marker | without it a substitution named `key` raises `t() got multiple values for argument 'key'`, and the irreversible lock returned a traceback instead of a refusal |
| `MainThreadRunner.call` | a check for "am I the main thread" | otherwise the thread queues a job for itself and waits for itself — deadlock until the timeout |
| `busy.py` window check | finds the window without reading its title | `GetWindowTextW` sends `WM_GETTEXT` and waits on the window's thread — it would hang in exactly the case the check exists for |
| the same place | the window handle is validated, never trusted from cache | the splash-screen handle captured at startup dies, and `IsWindowEnabled` on a dead handle answers "disabled" — the bridge called MO2 permanently busy for thirty-six hours |
| `busy.py` bookkeeping | foreign launch records are **never** cleared; own ones are, by a `mine` flag | clearing foreign ones is wrong: MO2 reports completion itself, and until it does its lock holds — the record was the only evidence. Not clearing own ones is also wrong: MO2 never reports completion for `startApplication` |
| `/run` waiting | uses `WaitForSingleObject` via `winapi`, not MO2's `waitForApplication` | the native call holds the GIL and freezes the whole embedded interpreter, HTTP server included |
| `winapi._declare()` | 17 `argtypes`/`restype` declarations | without them ctypes treats everything as 32-bit while x64 handles are 8 bytes; `GetProcessId` also lives in `kernel32`, not `user32`, which made `/run` always return `pid: 0` |
| `loadorder.py` file IO | preserves `plugins.txt` as bytes | text mode collapses `CRLF` to `LF`, and the first version of this fix rewrote all 96 lines of the file |
| `plugins.txt` written directly | not only through `setState` | `setState` changes an in-memory list, MO2 writes the file on exit, the game starts from the file — three runs in a row left a plugin disabled while reporting `applied: true` |
| native removal | source ModList model instead of public `IModList.removeMod` | the public method omits profile-index repair and download-uninstalled signals; saving the stale profile produced an error dialog and API stall |
| native install checkpoint | explicitly incomplete model setting before ID readback | addInstalledFile dirties MO2's model without saving meta.ini; QSettings cannot flush it, and final provenance must not be saved before strict verification |
| `isActive()` | a lenient check instead of `is True` | the "Enabled" checkbox in MO2 2.5 is the manager's own switch, not a setting named `enabled`: `pluginSetting` returns `None` for it, so a strict comparison never passed |
| `/plugins` masters array | keep MO2's order instead of making it mimic file MAST | MO2 2.5.2 derives it from a set. Compare unique membership; read actual file MAST independently and validate active dependency edges/full plugin priority separately. Preserve raw evidence |
| `__init__.py` | `mobase` imported lazily, inside the factory | otherwise `from mo2aibridge import i18n` stops working outside MO2, and every offline check depends on that |
| `runtime.Server` | `allow_reuse_address = False` | `HTTPServer` sets it to 1, and on Windows that allows binding to an already-listening address: a second bridge started silently and received nothing |
| `development/src/test/` | sits **outside** the package and finds it by `__init__.py` | it must not search by name — the names differ on purpose |
| stuck-launch reset | menu item only, no route | a route would let one request bypass the busy lock |
| `log()` | writes to both MO2's log and its own file | MO2's default log level drops plugin warnings, and the reason for a refusal was lost entirely. Both sinks live in `journal.py`; a sink that fails is announced through the other one, never swallowed |

**Crash attribution is incident-specific.** During an earlier series of four MO2
test crashes, a full dump examined in WinDbg showed a double free inside the bundled
`plugins\diagnose_basic.dll` ("Basic diagnosis plugin") on a Qt thread-pool worker;
neither Bridge nor Python appeared on that faulting stack. Diagnostics run again
on `/refresh`, so preserve the required refresh operations and investigate each
new crash on its own evidence. This historical finding does not exonerate Bridge
from unrelated incidents. In the 2 November 2026 MO2 SE download crash, Windows
identified `QIODevice::isOpen`. Although the minidump lacks ExceptionStream, recovered
CONTEXT/EXCEPTION_RECORD and exact binary unwinding now prove a native null reply in
DownloadManager::downloadFinished during nested event processing. The precise preceding
sender transition and network close origin remain unknown; Bridge indirect triggering
is unproved, not excluded. Candidate 2.3.7 does not claim to fix that native crash.

---

## 6. Implementation conventions

- **Comments and identifiers are English.** Every user-facing string goes through `i18n.py`
  by key, with translations in the dictionaries there — never inline text in the code.
- **Configurable values go to config**, not to constants. Defaults are built into the program
  and create the config file on first run.
- **Work that can be done once is done once**, not in a hot path.
- **No absolute paths anywhere.** Roots are derived from file locations; MO2's own paths come
  from `IOrganizer`.
- **A tool is universal or it is not a tool**: it must work for any profile, any input, on any
  machine.
- **Tools are fixed freely, extended only by a parameter whose default preserves the old
  behaviour.** Changing the meaning of an existing parameter, its default, or the shape of a
  reply silently breaks other callers. Reply shapes may gain keys; they may not lose or rename
  them.
- **Keep existing mod contents intact.** MO2 owns installation and removal of the
  selected mod. Recycling its archive is a separate, opt-in step guarded by a
  Downloads path and file identity check.
- **Install independent mods and dependencies separately, preserving each source identity.**
  A shared asset fixture does not replace actual CBBE/3BA/HIMBO or other third-party
  installations. Genuine generated BodySlide outputs and our compatibility patches have
  separate output/patch mods alongside their original prerequisites. Multiple archives
  belonging to one author's mod do not automatically become independent mods.

---

## 7. Offline checks and isolated acceptance

```
python development/src/test/run.py --offline
```

The [offline suites](testing/README.md) never probe a running manager. Use a disposable manager for live checks.

Version 2.3.5 introduced an opt-in native installer and accounting checks over mocked
APIs and scratch files. In 2.5 the native installer is the only backend. It creates
new mods and targets MO2 2.5.2.
Its registered companion is created by `createPlugins`; do not restore `createPlugin`, which
MO2 prioritizes over the multiple-plugin factory. The native source archive must remain the
original download, with explicit selected file mappings and hash-pinned provenance. FOMOD
choices and recursive dependency compatibility are the caller's responsibility.

Candidate 2.3.7 permits explicit original game-file sources beneath `fomod/`, while
rejecting installer controls/MO2 metadata and retaining destination/archive guards.
`installationaudit.py` reuses Installer's exact selection evidence for advisory
`/install/preview` and independent `/install/verify`. These routes never install,
refresh native Downloads or save provenance. Current verification cannot rewrite
an earlier failed outcome, create historical provenance or certify private-field
preservation without before fingerprints. Native observation and offline fake-host
success remain separate from actual packaged MO2 acceptance.

Live acceptance requires a disposable, isolated MO2 instance. Record its ownership, profile, inputs and restoration after testing.

**While a game or tool is running under MO2, do not change the setup — read only.** Check this
before each change rather than relying on an earlier check: the user acts between your turns.

---

## 8. Open questions, deliberately unanswered

Do not close these in passing.

| Question | State |
|---|---|
| Graded danger levels | The owner ranked the operations: enable/disable/reorder/rename are cheap and reversible; install is more involved; removal is worse; **launching programs is the most dangerous of all**. Today there is one key for all of them. A graded model has not been agreed |
| Nexus page and release | Name, presentation and the release archive are the owner's call. `development/tools/pack.py` builds the archive; nothing is published automatically |

See [request handling](../src/main/plugin_mo2aibridge/API.md#requests-retries-and-process-identity).
Never retry an uncertain launch with a new key. HTTP 202 is pollable; 504 means queued work was cancelled.
