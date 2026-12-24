# MO2 ApI Bridge

## Changes in 2.4.0

Version 2.4.0 adds `POST /analyze/paths` to inspect selected mod files, providers and conflict winners. Bridge checks the exact installed mod name and restores the selected profile if MO2 switches to a newly created clone.

## Changes in 2.3.9

- Bridge also checks every plugin outside the activation plan after the native setters and again after the file operation. If a peer changes, `nativePeerChanges` lists its before and after states. Bridge reports failure and withholds `undo`. A change detected before the write prevents it. Check `persisted` if the file operation already ran.
- If the final native readback is incomplete, it reports `nativeStateUnconfirmed`. The receipt still reports independently verified persistence and whether any native changes were observed. `memoryApplied: null` means that a native change could neither be confirmed nor ruled out.
- Bridge rechecks active master dependencies after native changes and persistence. A repair whose inverse would break a dependency returns `undo: null` and `undoUnavailable: "pluginDependencyConflict"`. The recovery file retains the original bytes.
- `/plugins/state` checks required masters against the live list and saved markers.
  Set `cascade: true` to preview or apply transitive deactivation. Native steps stop
  advancing along a dependency chain when the prerequisite could not be verified.
- Each attempted activation change preserves the exact pre-write bytes. A reverse
  request requires enough evidence to restore both native state and the saved file.
- `/toggle` reports native acceptance and saved `modlist.txt` activation separately.
  `/plugins` exposes MO2's type flags, ordering group and game-specific light eligibility.

## Changes in 2.3.8 (release candidate)

- The busy check preserves a Bridge launch record while MO2 starts the executable.
  Results of process scans that cross a startup transition cannot clear that record.
- An incomplete Windows process scan preserves recorded launches and blocks setup
  changes and new launches. The busy details preserve any observed PIDs and report
  `processScanComplete: false`. `/ping` reports `busyKnown: false` in this case.
- `/install/preview` and `/install/verify` detect Bridge operations that start and
  finish between native observations, including during the final archive hash.
- `GET /session` exposes `bridgeBuildSha256`, the manifest digest read from the
  loaded package. It remains stable through HTTP server restarts. A source-tree
  install without a generated package marker reports `null`.
- Plugin activation refuses the whole apply request with `reason: "unknownPlugins"`
  if any requested name is absent from MO2's plugin list. Preview still lists
  unknown names and planned changes. The apply route checks native activation
  before updating `plugins.txt`. After a native setter or readback failure it
  preserves confirmed changes, unobserved states and undo data for confirmed changes.
- `/refresh` reports the request and marks completion as `unobserved`. The legacy
  `refreshed` field is still an acknowledgment of the request.
- A process handle with an unidentified PID leaves `/run` unconfirmed.
  Qt modal inspection also reads visible, read-only rich and plain text panels.
- Both VFS CSV modes preserve semicolons in values via CSV quoting. A malformed
  Nexus file listing fails only its mod's lookup. Invalid non-ASCII tokens get
  the usual HTTP 403 response. Direct Nexus API requests use the running
  Bridge version when `updates.appVersion` is absent or empty. Existing
  nonempty overrides remain in effect.

## Changes in 2.3.7

- `POST /run` records an unconfirmed start when MO2 supplies no usable process handle.
  Polling or replaying the same request returns that outcome.
- The Bridge writes warnings and errors to both the MO2 log and its own UTF-8 log.
- `GET /windows/modals` inspects visible MO2 Qt dialogs and their buttons.
- `/procs` links verified Skyrim process observations to the originating `/run` operation.
- `POST /vfs/verify` checks winners and loose-file hashes for a batch under the active profile.

- Profile selection uses the ordinary native dropdown. Clone/rename release their
  dialog-owned profile objects before MO2 refreshes its mod indices, preventing
  their pending writes from applying cached flags/order to different mod names.
  This guards the Bridge control path; it does not restore
  previously changed profiles or establish the cause of every historical incident.
- Historical receipts with NaN/Infinity or overflowing numbers remain raw malformed
  evidence. Removal and operation polling stay valid JSON; non-encodable native
  card values are refused before deletion.
- Documentation and read-only client examples distinguish master membership,
  physical MAST sequence and full plugin order; the `masters` API stays unchanged.
- Explicit native selections may use original game files stored under `fomod/`.
  Installer controls and MO2 metadata remain excluded; destination and archive guards stay.
- `POST /install/preview` checks the exact native selection before installation.
  `POST /install/verify` independently checks an existing selection without reinstalling,
  saving provenance, refreshing Downloads or rewriting a prior failed operation.
- Partial native failures add `failureStage`, per-check states and bounded inventory
  differences. A check not reached is distinct from a mismatch; strict checks stay strict.
- Failed worker creation/start is a terminal, replayable operation. A retry of a pending
  operation returns HTTP202 immediately instead of occupying another long-wait handler.
- One MO2-lifetime owner excludes overlapping Bridge setup changes and launches for the
  whole operation, including worker IO and nested Qt events. A conflict returns
  `applied:false, reason:mutationBusy`; inspect the original outcome before a new operation.
- Manual HTTP stop closes admission and drains an already-owned mutation, including its
  Qt reconciliation. Start refuses until old work finishes. Work pending at stop retains
  its terminal outcome through the next boot's `/operations?id=...`; old retry keys remain
  non-executable. Retained outcomes share `operationLimit` capacity with new work. Closing
  MO2 itself hard-cancels queued jobs; no running native call is claimed cancelled.
- A process handle in use by a native wait/read is released after its last user leaves,
  so stopping HTTP does not close it beneath `WaitForSingleObject`.
- Update callbacks require their exact current token and page. A genuinely tokenless
  callback retires native correlation and refetches through the direct API; it never
  supplies a result for a newer same-page request. Shutdown retires subscribers/waiters.
  Monotonic request pacing and conservative reservations are shared across callers.
  `quota` still reports observed response headers; the internal budget cannot coordinate
  MO2 or other consumers and may stop conservatively until Bridge is restarted.
- Removal preserves historical receipt evidence and explicit selection. Legacy archive-only
  `undo` remains available but does not reproduce FOMOD choices; `reversal.nativeReinstall`
  is offered only with adequate recorded inputs and still needs caller verification.
  Historical metadata is not proof of current archive or payload bytes.
- Toggle, priority, mod rename and refresh now honor supplied target preconditions on Qt,
  alongside existing install/remove/order/profile/run guards. Omitting them keeps old behavior.
- `/mod` and `/analyze` add observed snapshot identity/divergence evidence. Collection
  `complete` keeps its existing meaning. Native/disk atomicity and tracking of external
  writers are explicitly false; matching observations cannot exclude an intermediate A→B→A.
- `/session` adds `protocolVersion`, capabilities and the current mutation owner.
  Operation `stages` retain bounded monotonic timing/job IDs (`operationStageLimit`, default 16).
  Polling the operation returns its stages. Stage logging uses generated IDs, routes
  and fixed stage names at INFO, below the release log threshold.

The native MO2 download crash is tracked separately.


**A local HTTP bridge to a running Mod Organizer 2 for scripts and AI agents.**

Direct filesystem access works for reading saved profiles, inspecting archives, and staging files.
While MO2 is open, its live models and virtual `Data` view can differ from the files on disk.
The Bridge exposes supported MO2 operations on `127.0.0.1` so scripts and agents can read that
live state, make coordinated changes, and start registered tools through the active VFS.

The server binds to loopback. GET and POST requests require an `X-Token` header. The Bridge
generates a fresh token each time its server starts and writes it next to the plugin.

*Эта страница на русском: [README.ru.md](README.ru.md).*

---

## Two decisions that matter more than the code

**Threads.** The HTTP server runs separately. Operations that need `mobase` or Qt hand that work
to MO2's main thread. Operations such as hashing loose files can do their disk work off that thread.
Long native operations can delay UI responses. Use `/operations` to check pending work.

**Windows.** `/windows` returns process window titles and detectable Win32 button captions.
`/window` can close a window or click a button by its caption. Use `/windows/modals` to read
MO2's own Qt modal dialogs, including text and button state that Qt exposes.

---

## Install

Copy the `mo2aibridge` folder into `<MO2>\plugins\` and restart MO2. It appears under
**Settings → Plugins → Tool → MO2 ApI Bridge** and in the tools menu.

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | on | start the bridge together with MO2 |
| `port` | 8930 | port on `127.0.0.1` |
| `language` | `auto` | message language: `auto`, `ru`, `en` |

The menu entry shows the address and state, and if autostart failed it starts the bridge by hand
and shows the real reason. It also holds a **"Stop the bridge"** button: the `enabled` setting is
read only at MO2 startup, so clearing the checkbox mid-session is not enough — and closing the
bridge without leaving the manager is sometimes needed. On MO2 exit the bridge closes itself and
removes its token file. Diagnostics go to `mo2aibridge.log` next to the plugin: load, start, and
a full traceback on any failure.

Version 2.3.5 also registers **MO2 ApI Bridge Native Installer** from the same package's
`createPlugins()` factory. There is no separate DLL to install. Opt-in native installation
requires that companion to be loaded and enabled in this MO2 instance; restart MO2 after
updating the package before attempting acceptance.

**Two MO2 instances at once** is an ordinary day: Skyrim and Fallout both open. The second
bridge cannot take the same port, so it takes the next free one (up to ten in a row) and writes
its token to a file naming that port — `mo2aibridge-token-8931.txt`. With a single instance the
name stays as it was, `mo2aibridge-token.txt`. So a client only has to look at which token files
sit next to the plugin: the name names the port.

**External requirements.** MO2 2.5 with Python plugin support — nothing else, with one exception:
the `/install` route needs **7-Zip** installed (`7z.exe` is looked up in `Program Files\7-Zip` and
in `PATH`). Installed elsewhere — put the path in the `sevenZip` key of `mo2aibridge-config.json`,
created next to the plugin on first start. Every other route works without 7-Zip.

**Windows only.** The bridge calls `user32` and `kernel32` directly: process enumeration, window
state, the Recycle Bin. On other systems MO2 will load Python plugins, but these calls will not
work.

---

## Tests

```
python development/src/test/run.py --offline
```

Run from the source repository root. Offline suites cover pure rules, fake-host behavior,
real loopback HTTP and optional real Qt lifecycle/reentry; they never probe installed MO2.
Four separately selected live suites require the intended disposable manager. Test source
and instructions live in `development/src/test/`, outside the runtime package and never ship to MO2.

The offline suites see the code on disk; the acceptance suites see the code MO2 loaded at start.
After an edit they describe different versions until the manager is restarted.

---

## Routes

The token is supplied by the wrapper and omitted below for brevity.

### Reads (GET)

| Route | Parameters | Returns |
|---|---|---|
| `/ping` | — | profile, game, MO2 version, paths to `mods`, `overwrite`, `downloads`, and `busy` — whether MO2 is occupied by a running program |
| `/api` | — | what `IOrganizer`, `IModList`, `IPluginList`, `IProfile` actually expose in this MO2 build |
| `/session` | — | `serverBootId`, `instanceId`, `mo2Pid`, `bridgeVersion`, `bridgeBuildSha256`, `profilesPath` |
| `/operations` | `id` or `jobId` | thread-safe operation outcome or native job status; works while Qt is occupied |
| `/profiles/capabilities` | — | supported profile operations and explicit unavailable capabilities |
| `/mods` | — | every mod: name, active, essential, priority |
| `/mod` | `name` | full mod card, see below |
| `/analyze` | `name`, `conflicts`, `limit` | one-call analysis: card, files, plugins, who overrides whom |
| `/profiles` | — | all profiles and the active one |
| `/plugins` | — | load order, active state, masters, ESL flag, "no records" flag, source mod |
| `/vfs` | `path`, `filter` | files of the virtual `Data` by mask |
| `/origins` | `path` | every mod providing the file — **the first one wins** |
| `/resolve` | `path` | virtual path → real file on disk |
| `/dirs` | `path` | subdirectories of the virtual `Data` |
| `/procs` | — | what the bridge launched this session: `alive` per entry, `running` count; plus what MO2 considers active |
| `/windows` | `pid` or `key` | windows of a process and their button captions |
| `/windows/modals` | — | visible Qt modal dialogs in this MO2 process |
| `/updates` | `mod` (one or more) or `all`, `offset`, `limit`, `timeout` | updates from live Nexus based on file IDs, roles and dates |

### Writes (POST)

| Route | Body | Effect |
|---|---|---|
| `/refresh` | — | request an asynchronous refresh of `mods\` and the profile |
| `/install` | `archive`, `name`; legacy: `paths`, `mode`; native: `native`, `archiveSha256`, `files`, `selection` | install an explicit selection; native accounting requires the opt-in backend described below. Legacy `replace` is **irreversible** and needs the key |
| `/install/preview` | same explicit native selection as `/install` | read-only preflight, no target creation or native install; private scratch extraction only |
| `/install/verify` | same explicit native selection, existing `name` | current-state verification without writes to the setup, installation or provenance |
| `/toggle` | `mod`, `active` | enable or disable a mod |
| `/plugins/state` | `set`, `apply`, optional `cascade`, `expectedStates`, `expectedPluginsSha256` | enable or disable plugins in bulk |
| `/plugins/order` | `order`, `apply` | set full priority order, persist native lists and await verified refresh |
| `/vfs/verify` | `paths`, optional target conditions | read-only batch winners and physical file hashes |
| `/analyze/paths` | `name`, `paths`, optional target conditions | selected mod files and active VFS providers |
| `/vfsexport` | `outDir`, `timeout`, `legacyWalk` | dump the entire virtual `Data` to CSV |
| `/run` | `binary`, `args`, `cwd`, `wait` | launch a tool **inside the VFS**; **irreversible**, see below |
| `/window` | `hwnd`, `action`, `button` | `close`, or `click` by button caption |
| `/mods/priority` | `mod`, `priority` | **irreversible**, see below |
| `/profiles/rename` | `profile`, `newName` | rename an inactive profile through MO2; acknowledgement key required |
| `/profiles/clone` | `profile`, `newName` | copy through MO2 without changing the active profile; acknowledgement key required |
| `/profiles/select` | `profile` | activate through MO2, verify current profile, return undo; acknowledgement key required |
| `/profiles/local` | `profile` | explicit `applied: false`, `reason: unsupported`; no local-save or INI flags are changed |
| `/mods/rename` | `mod`, `newName` | **irreversible** |
| `/mods/remove` | `mod`, `withArchive` | **irreversible**; the reply carries the mod card taken before deletion |

An unknown path returns 404 together with both tables listed separately — half of all mistakes are
a read sent as a POST, or the other way round.

### MO2 dialogs

`GET /windows/modals` returns `status`, `reason` and `dialogs`. Each visible
dialog reports `id` when Qt already has a native handle, `className`,
`objectName`, `title`, `modality`, `active`, visible `text`, and visible
`buttons` with their enabled state. Standard Qt buttons can also report
`role` and `standardButton`. The inspection reads Qt widgets and excludes
editable input values. Custom widgets may expose only partial text. This route
has no action to click a button.

### Batch VFS verification

Send Data-relative paths in the order you need them.

```json
{"paths":["meshes/actors/character/character assets/femalebody_0.nif","SKSE/Plugins/example.dll"],"expectedProfile":"CLAW"}
```

`POST /vfs/verify` accepts the optional targeting fields shown in `/session`.
It returns `profile`, `count`, `complete`, `snapshot` and ordered `files`.
For each path, `winner` and `origins` come from MO2. A `verified` row gives
the loose file's physical `real` path and `sha256`. The row's `status`
distinguishes a missing entry, archive member, failed read, configured limit
or divergent observation. Archive members identify the archive when available.
Compare verified hashes and snapshot fingerprints before and after a run.
The profile, priorities and mappings are rechecked around hashing, and a
divergent batch withholds hashes. Other writers can change state between
observations. Each POST freshly observes the profile and uses no retry record.
The default batch limits are 128 paths and 512 MiB total loose bytes. The
hashing step uses a cooperative 8-second deadline. When another batch is
running, the response records that verification did not start. A native
sampling timeout returns an incomplete batch without publishing the sample job
as the result.

### Launch evidence

Keep the generated `operation.id` from `POST /run`. The matching entry in
`GET /procs` carries `operationRecordId`, optional caller `operationId`
and `callerRunId`. `GET /operations?id=<operation.id>` adds the current
`launch` entry when available and keeps the original result. The launch card
reports observed SKSE loaders and verified game children with PID, executable
path and Windows creation time. `gameExit` is null until a distinct game
exit is observed. The existing `exit` field continues to describe the original
process. `gameExitStatus` is `running` during a live observation, `observed`
when one verified game's exit code was read, and `unknown` otherwise.
Process discovery samples startup and can miss processes that disappear
before they can be identified. Observations are scoped to the Bridge boot.

If MO2 returns no usable process handle, the HTTP 200 response includes
`started: false`, `applied: false`, `reason: "nativeStartUnconfirmed"`
and a terminal `operation.state: "refused"`. The game outcome remains
unknown. MO2 received the call, so check for a running process before
submitting a new launch. Poll the operation or repeat the same keyed request
to recover the receipt without calling MO2 again.

### Master membership, file MAST sequence and plugin order

`GET /plugins` returns `masters` exactly as MO2 reports it. This is the required
master membership, **not a promise of the original TES4 MAST sequence**. MO2 2.5.2
stores these names in a `std::set` and builds its API list in comparator order.
Bridge preserves that list; it does not parse an ordered header for this field.
[Exact-version implementation](https://github.com/ModOrganizer2/modorganizer/blob/9c130cbf2fc7225fb2916e46419af50671772aa0/src/pluginlist.cpp#L947-L959).

`extension` reports the lowercase filename suffix. `mo2MasterFlagged` and
`mo2LightFlagged` expose MO2's cached flag getters. `mo2OrderGroup` is `master`
for MO2's ESM flag, master extension or light extension, and `regular` for
other known cases. An unflagged `.esl` belongs to the master group. A light-flagged
`.esp` without the ESM flag belongs to the regular group. `mo2LightEligible`
combines the managed game's light support with MO2's light flag and extension.
New native fields can be `null` when their evidence is unavailable. These fields
describe MO2's classification. Actual priority, hard dependencies, raw TES4
flags and engine slot assignment require their own observations. The legacy
`master` and `esl` fields retain their previous definitions.

Keep three checks separate:

1. Compare API/file required-master membership using unique case-insensitive
   filenames. Reject duplicates and missing/extra names. Different array order
   alone is not a membership failure. Retain both original sequences; normalize
   only derived comparison keys and never overwrite evidence to make it match.
2. Read the ordered TES4 MAST sequence from the actual resolved plugin bytes when
   header order is required. Pin the file/VFS winner and hashes independently;
   neither membership equality nor an API list certifies those bytes.
3. Validate the complete known plugin priority order and activation separately,
   including disabled plugins. For each ACTIVE dependent, its actual file masters
   must be present, active and earlier in native `loadOrder`. Inactive dependents
   do not require their masters active for the current run. Disabled `loadOrder`
   is `-1`; use `priority` to recover their place in the full order. `/plugins`
   response-row order is not the full priority order: inactive rows come afterward.

[Read-only client examples](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/blob/develop/development/src/test/examples/master_checks.py)
provide three pure checks. With an untouched `/plugins` response, independently
read file headers and a caller-owned expected FULL order:

```python
membership = [compare_master_membership(row['masters'], file_mast[row['plugin']])
              for row in native_rows]
edges = active_master_issues(native_rows, file_mast)
order = compare_priority_order(native_rows, expected_full_order)
```

Require every `membersMatch`, no active-edge issues and `orderMatch`; keep byte,
activation, master-tier and runtime-compatibility checks as separate evidence.
The examples do not read files, contact Bridge or certify a complete setup. A
client-verifier error remains its original failed result; correcting its comparison
does not turn an earlier phase into success. The `masters` response shape is unchanged.

### Plugin order persistence (2.3.5)

For `/plugins/order`, supply each known plugin exactly once. `before`, `after` and `undo`
use full priority order, including disabled plugins; their active `loadOrder` is `-1`.
Version 2.3.5 persists through native `GamePlugins`, verifies `loadorder.txt` and
`plugins.txt` (including primary-plugin omissions), reads them back and waits off Qt for
the directory refresh and a subsequent native plugin-list `onRefreshed` event before the
final check. A directory callback alone can precede native constraints, including inside a
nested Qt dialog. `applied: true` requires the requested
priority order, unchanged activation states and persistent lists to agree after refresh.

`persisted`, `memoryApplied`, `nativeRoundtripVerified`, `refreshRequested` and `refreshed`
describe separate evidence. `filesBefore` contains exact unique `.recovery` files; existing
`.bak` files are preserved. `filesAfter`, `after`, `statesBefore`, `statesAfter` and `undoState`
support reconciliation. A void native return, an accepted operation or refresh request alone
does not establish success. A partial write, constraint mismatch, unavailable capability or
`timeouts.pluginOrderRefresh` expiry reports failure and `reconciliationRequired`; no automatic
rollback/retry or raw-file fallback is performed. Native writer caching can also prevent a
repair after a failed native save; reconcile that explicitly rather than trusting a new key.
Both existing profile lists are checked for write/delete access before changing priorities
and again before native saving, so known locks fail without a Windows Shell retry dialog.
The probe closes its handles immediately; a later external lock, permissions change or native
save failure can still interrupt the operation. It is not a filesystem transaction.
The native plugin-list observer is shared for the manager's lifetime; HTTP restarts and
repeated requests do not add a new native callback for each operation.

### Reply codes

| Code | `code` field | What it means |
|---|---|---|
| 200 | — | done; a lock's refusal also arrives as 200, with `applied: false` and `reason` |
| 202 | — | started/accepted work is pending; poll the returned operation/job ID |
| 400 | `badRequest` | **a mistake in the request**: a missing field, an unknown mode, an unknown mod, a bad boolean. The text is in `error`, no traceback |
| 403 | — | the `X-Token` header is missing or wrong |
| 404 | — | no such path; the reply carries both route tables |
| 500 | `bridgeFailure` | **the bridge broke**: an unexpected exception. `trace` holds the last 800 characters |
| 504 | `queueExpired` | native job expired before starting and was cancelled; it cannot run later |

The difference between 400 and 500 matters: the first means "ask differently", the second
"the bridge broke, retrying is pointless". Both used to come back as a 500, indistinguishable.

A lock's refusal — busy or irreversible — is **not an error**: it arrives as 200 with
`applied: false` and a `reason` of `busy` or `danger`. That is deliberate: the lock did its job,
and the caller should read the body rather than catch an exception.

---

## The bridge executes, the caller remembers

The plugin decides no rollback policy on the caller's behalf. It keeps launch records and
bounded operation outcomes/retry keys for the current server boot, so uncertain requests can
be resolved safely. The caller retains reversal data across bridge restarts.

Hence the duty that replaces memory: **the reply to a mutating operation carries everything
needed to reverse it.** Not a hint, not "something changed", but ready data.

| Route | Reversed by | What the reply carries |
|---|---|---|
| `/toggle` | toggling back | `was`, observed `changed`, plus a profile-bound `undo` when a change is observed |
| `/mods/priority` | restoring the priority | `from` and `to` |
| `/plugins/state` | setting the states back | `changes`, guarded `undo` for observed changes, and `file.recovery` after a disk edit |
| `/plugins/order` | restoring the order | `before` — the **whole** previous order |
| `/mods/rename` | renaming back | `fromPath`, `toPath` and `nexusId` |
| `/profiles/rename` | renaming back | `profile`, `newName`, `fromPath`, `toPath` and `undo` |
| `/profiles/select` | selecting back | `before`, `current`, `path` and `undo` |
| `/profiles/clone` | removing the created profile through MO2 | `created`, `fromPath`, `toPath`, `reversal`; automatic profile deletion is not exposed |
| `/install` | deleting the created folder | `path` and `created` |
| `/mods/remove` | reinstalling from the archive | `card` — the mod card taken **before** deletion |

Where the reversal is a single request, the reply contains it whole — an `undo` field with a
ready `route` and `body`. That is a suggestion, not a promise: the bridge does not verify that
nothing has changed since, and retains it only for this server boot. Send it back if you want the rollback; drop it
if you do not.

**The card signature.** Every reply to a mutating route carries `op` — the operation name
(`toggle`, `install`, `refresh`, `pluginState`, `pluginOrder`, `run`, `priority`, `rename`,
`remove`, `profileRename`, `profileClone`, `profileSelect`, `profileLocalFlags`) — and `applied`. Every refusal additionally carries `reason`: `busy` when MO2 is held
by a running program, `danger` when the irreversible-operations key is missing. The old keys stay
where they were: the reply shape only ever grows, otherwise other callers break silently.

**The removal card is returned on refusal too**, so what would be lost can be inspected without
deleting anything: name, version, `nexusId`, link, which archive the mod was built from and
whether that archive is still on disk, priority, active state, file count, categories and notes.

**The bridge does all the work itself.** The caller issues a command and receives what was and
what became; extraction, copying, deletion and cleanup are the bridge's business. Wherever it
deletes files with its own hands they go **to the Recycle Bin** rather than past it — that is its
own decision, not the caller's concern.

**The archive is kept by default.** `/mods/remove` deletes the mod folder but never touches the
download in `downloads\`, so the mod stays restorable by reinstalling. Deleting the archive too
takes an explicit `"withArchive": true`; it goes to the Recycle Bin as well, and the reply says
`archiveRecycled`.

On MO2 2.5.2, removal uses the native ModList model's complete removal path;
the public `IModList.removeMod()` omits profile-index and download-accounting work.
Pending UI edits must already match the native modlist and plugin files; otherwise
removal refuses before refresh/deletion, allowing MO2's normal writer to finish.
The reply retains `setupBefore` and `pluginsBefore`. A known modlist write/sharing
failure also refuses before refresh. Bridge then saves the durable profile with
indexes intact, waits outside Qt for
the completed refresh, and rechecks the profile and every mod's order/activation.
Only the exact target's native confirmation is accepted. After deletion it awaits
another refresh and verifies folder/model absence, saved modlist and preservation
of other mods before returning `removalComplete: true` or recycling an archive.
It separately checks `otherPluginsPreserved`. The exact automated confirmation's
completion signals are blocked during acceptance to prevent synchronous row reindexing.
Arbitrary third-party global event filters/direct button observers are outside this
stock-model adapter's qualification; fresh native acceptance is still required.
Unsupported model versions, cancellation, failed deletion or failed readback are
explicit failures with the original card and reconciliation data. No unsafe
public-API fallback is used. `timeouts.modRemoveRefresh`, `timeouts.modRemoveConfirm`
and `modRemovalPollMs` bound the adapter waits; a native call already running is
still reconciled using its original operation key.

---

## The mod card — `/mod?name=…`

Version, `nexusId`, a ready-made Nexus URL, MO2's own categories, notes, the archive it was
installed from, the update version the user chose to ignore, endorsement and tracking state, and
the `isSeparator` / `isForeign` / `isBackup` / `isOverwrite` flags.

Three of those cannot be obtained from `meta.ini` at all:

| Field | Why it matters |
|---|---|
| `isSeparator` | otherwise a separator is guessed from the `_separator` folder-name suffix — a convention, not a fact |
| `categories`, `primaryCategory` | MO2 stores its own categories and colours outside `meta.ini` |
| `ignoredVersion`, `endorsed` | which updates the user already declined; without this they get offered again |

The `url` field is built from `nexusId` whenever it is known. `m.url()` cannot be trusted: for some
mods it returns a bare domain with no `/mods/<id>`, producing a link to nowhere. What MO2 said is
kept separately as `urlFromMO2`.

`installProvenance`, when present, is the native install receipt described below: original
archive/hash, explicit file mapping and caller selection. It is historical evidence and may
survive an ordinary MO2 Replace. The additive `installProvenanceStatus` reports `absent`,
`malformed`, `unknown`, `stale` or `metadata-match`, with comparison evidence. New receipts
include a `nativeMetadata` snapshot of archive association, version, Nexus/game identity and
installed file IDs. Old receipts without this snapshot remain `unknown` unless a stale
archive association is demonstrable. `metadata-match` compares native metadata only:
`archiveHashVerified` and `payloadHashesVerified` are false. No archive/payload hashing or
compatibility check is performed by this read, and no stored history is erased or repaired.
The native getter snapshot and disk metadata read are not atomic. Replacing payload or
installer choices while keeping the same metadata cannot be detected by this status.

---

## Selected files — `POST /analyze/paths`

Check `/session` for `capabilities.modPathAnalysis`. Send the exact installed mod name
and Data-relative paths with the usual token. For example

```json
{"name":"Alpha Mod","paths":["meshes/shared.nif","textures/alpha.dds"]}
```

The same path rules as `/vfs/verify` apply (1–128 by default, 1024 UTF-8 bytes per
path). Optional `expectedProfile`, `expectedInstance` and `expectedServerBootId`
reject stale requests. Invalid paths and missing mods return HTTP 400.

`files` preserves order and duplicates with slash-normalized paths. `looseMember`
means a regular file in this mod's directory, including inactive mods. Reparse
points give unknown membership. `origins` lists active VFS providers in priority
order, `winner` is the first or null and `provider` says whether this mod is
listed. Archive contributions can be visible without a loose file.
An empty list or false is known. A failed observation yields null in the affected
fields and status `unknown`. `complete` requires every requested row to be `ok`.
Profile, target, mod order or Bridge mutation drift invalidates all rows.
Other statuses are `snapshot-diverged`, `bridge-mutation-active` and
`native-sampling-timeout`. See `snapshot.observations` for the sampled boundaries.
This fresh read scans no file tree, hashes no payload and makes no atomicity
guarantee. It samples providers once per distinct path.

## One-call analysis — `/analyze?name=…&conflicts=1&limit=80`

The card, the path, the file count, the plugin list, a sample of names and — most importantly —
**who overrides whom**: in which files the mod wins, in which it loses, with the full provider
list. Unlike a computation over an external index, this is the real order of the active profile.

`conflicts=0` turns off the expensive part: contention is checked by calling `getFileOrigins` on
every file of the mod, which is noticeable on a mod with thousands of files.

---

## Updates — `/updates`

The single place where the setup asks Nexus whether a newer file exists. The bridge goes to
Nexus itself, through `IOrganizer.createNexusBridge()` — the same path and the same API key MO2
uses — and makes the decision itself. Chats and scripts compare nothing and go nowhere: they ask
the bridge and get the facts together with the verdict. Remembering the result is the build
index's job: `tools\updates-sync.py` walks every mod through this route and writes the verdicts
into `index.db`, where `idx.py updates` reads them from.

```
GET /updates?mod=<name>&mod=<name>        selected mods
GET /updates?all=1&offset=0&limit=50      the whole setup in pages; the reply carries total and more
```

The decision rules were carried over from the former page scraper and now live only here:

- **Version labels are never ordered.** The author types them by hand and they disagree
  between the page header, the file row and `meta.ini`. Two facts decide: which files of the page
  we downloaded — by `fileID` from the `.meta` next to the archive in `downloads\` — and which
  section each file sits in now. A downloaded file that slid into Old files is superseded by
  definition; a downloaded file in a live section is current until the page offers a newer file
  of the same role. Equal nonempty labels suppress candidate uploads less than 24 hours apart
  as likely parts of the same release.
- **Role** is the file name with the version and the noise stripped and everything else kept:
  JContainers SE and JContainers VR stay different roles and never masquerade as updates to each
  other. A GOG build is not an update to the Steam build, a UNP body is not an update to CBBE.
- **Doubt resolves towards "there is an update"**: whatever could not be matched confidently
  lands in `CANNOT-MATCH` rather than being silently called current.

Verdicts use the same words as the index: `UPDATE-AVAILABLE`, `UP-TO-DATE`, `CANNOT-MATCH`,
`REUPLOADED` (our file vanished from the page and Main is newer), `DOWNLOADED-NOT-INSTALLED`
(a fresh archive is already in `downloads\` but the mod was built from an older one),
`NO-NEXUS-ID`, `ERROR`. Every record carries `why` in words, `installed` (archive, `fileId`,
date), `downloaded` (this page's archives on disk), `newest`, `items` per role with `newer`, and
`extra` — Main/Update files of another role.

The pause between requests and the timeout live in the settings (`updates.delaySec`,
`updates.timeoutSec`): the Nexus API has a daily quota, and a full pass over a setup of several
hundred mods has to fit in it. The route is a read and works while MO2 is busy. The reply's `via`
says which way Nexus was asked and `quota` how many requests remain.

**The Nexus section comes from MO2 itself** — `gameNexusName()` knows it for every game the
manager can run. The `nexusDomains` table in the settings is only an override for cases like
Skyrim VR, which has no section of its own on Nexus and takes its mods from the SSE one. There
is deliberately no blind default: substituting a foreign section would fetch the page of a
**different** mod with the same id and pass confident judgement on it. If the section cannot be
determined the verdict is `ERROR` with an explanation, not a guess.

**A channel failure stops the sweep.** One page failing (404, a malformed reply) is just a row
in the answer. But a bad key (401, 403), an exhausted quota (429) and a broken connection all
mean every further request will fail the same way: on a setup of fifteen hundred mods that is
fifteen hundred pointless calls, and on a 429 each of them extends the block. So the sweep stops
and the reply gains:

| Field | What it means |
|---|---|
| `stopped` | why the sweep stopped; empty if it ran to the end |
| `unchecked` | how many mods were left unasked |

The sweep also stops **while the daily quota still has room** (`updates.quotaReserve`, 50 by
default). The key is shared with MO2 itself: eating it down to zero would leave the user without
updates and without downloads in the manager, and they would look for the cause anywhere but
here. A broken connection is counted in consecutive failures (`updates.netFailsBeforeStop`, 5 by
default): one failure happens to anyone, five in a row mean the channel is down.

**Two ways to Nexus, one chosen per session.** The first is MO2's own bridge,
`createNexusBridge()`. In MO2 2.5.2 it does not work from Python: the `filesAvailable` reply
carries `QList<ModRepositoryFileInfo*>`, and PyQt refuses the subscription. The plugin then takes
the API key from the Windows credential store — the `ModOrganizer2_APIKEY` entry MO2 itself
writes when connected to Nexus — and asks `api.nexusmods.com` directly. The key lives only in the
plugin's memory, is never returned by any route and never logged. Without the entry the reply is
`ERROR` saying MO2 is not connected to Nexus.

---

## Installing a mod without closing MO2

MO2 keeps its lists in memory and rewrites profile files while running, which is why editing the
setup traditionally requires closing it. The bridge can register a mod and copy its selected files
while the manager stays open.

**The normal path — `POST /install`:**

ZIP, 7z and **RAR (RAR4/RAR5)** use the same `archive` parameter. Supply the original
archive without repacking; 7-Zip detects its format. Both folder extraction and native
selected-file preparation handle single-volume, unencrypted RAR. Native installation
also requires the host MO2 archive reader to support that format. Solid archives may
need predecessor data decompressed even when only selected files are emitted.
Native selections refuse volumes/split files, encryption, links and alternate streams;
the receipt pins one original archive, not a set of neighboring volumes. Password prompts
are never answered: extraction runs with closed stdin and the configured timeout.
Offline checks use real 7-Zip and RAR4/RAR5 fixtures made with the STORE method.
Native RAR installation and accounting in MO2, and compressed and solid RAR variants,
still need separate qualification.

```json
{"archive": "D:\\...\\downloads\\SomeMod-1.2.7z",
 "name": "Some Mod",
 "paths": ["00 Core", "10 Textures 2K"]}
```

The mod is registered through `createMod`, the archive is extracted by the bridge itself, and
the contents of each listed subfolder are copied into the mod root, in list order. The selected
folder's own path is omitted; matching destination files from a later selection overwrite
earlier ones. `paths` selects folders, not individual files or arbitrary source/destination
mappings. Omitting `paths` (or passing an empty list) selects the whole archive. A `fomod\` tree
and a root `meta.ini` within each selection are skipped. The reply says how many files were
copied and whether a `fomod` folder was skipped.

The legacy copy backend deliberately does not call `installMod`: MO2's ordinary installer asks for a
name, asks "replace or merge" on a name clash, and opens the wizard for an archive containing
`fomod/ModuleConfig.xml`. The bridge does not drive that Qt wizard or interpret FOMOD rules.
The caller must inspect the actual archive, read its installer and choose compatible options
before sending an install request. Merely skipping `fomod\` does not perform those choices.

### Native installation and source accounting (2.3.5)

For a new mod, `native: true` opts into MO2's installation pipeline through the companion
installer shipped in this Python package. It uses the **original archive directly inside this
organizer's downloads directory**, checks its required `archiveSha256` (64 hexadecimal digits), and applies an explicit
list of individual file mappings. It does not infer the selection from FOMOD. Replace the
illustrative paths, digest and complete file list below with values inspected from the archive:

```json
{"native": true,
 "archive": "D:\\...\\downloads\\SomeMod-1.2.7z",
 "archiveSha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
 "name": "Some Mod",
 "files": [
   {"source": "00 Core/SKSE/Plugins/SomeMod.dll", "destination": "SKSE/Plugins/SomeMod.dll"},
   {"source": "10 Textures 2K/textures/somemod.dds", "destination": "textures/somemod.dds"}
 ],
 "selection": {"installer": "fomod/ModuleConfig.xml", "options": ["Core", "Textures 2K"],
               "runtime": "Skyrim VR 1.4.15"}}
```

`files` describes the complete chosen destination tree, not folders to flatten. Only those files
are installed as payload, alongside MO2's own metadata. `selection` records caller decisions and
option identities; it must be a nonempty object when FOMOD is detected. Recording a runtime or an
option does not validate compatibility.

Every mapping needs an existing source file and an unambiguous relative destination; absolute
paths, traversal, duplicate destinations and file/directory collisions are refused. FOMOD,
`meta.ini` and MO2 INI Tweaks are not payload destinations.
Sources may be original game files beneath `fomod/`, including animation/config payloads.
Selecting MO2 `meta.ini` components or FOMOD `ModuleConfig.xml`, `info.xml` or `script.cs`
as runtime payload is refused. The configuration XML may still be read for provenance;
it is never installed. Source names and original archive bytes are not rewritten.
One source may map to several distinct destinations, as in a FOMOD which uses the same mesh
for both weight variants. Each destination is verified independently. Technical archive
listings preserve empty directory fields, including a final empty `Block` value; malformed
records, duplicate member paths, encrypted entries and unsafe paths are still refused before
extraction/native installation.

The original archive, its hash, the mapping and the selection are retained in the install
receipt, readable as `installProvenance` on `/mod`. A repacked selection must not be presented
as the original download.

The native backend refuses an existing target, merge/replace modes, `paths` and destinations for MO2 INI
Tweaks before changing the mod. It supports new installations only. MO2 performs its own source
metadata and download accounting; the bridge does not patch a download's `.meta` to manufacture
an Installed state. The result identifies `backend: "native"`; `installationComplete` requires
`filesVerified`, `archiveInstalled` (download sidecar readback), `provenanceSaved`, preserved
source metadata and `downloadStatusVerified` (the exact native Downloads row after its own refresh). Retain the
receipt and still confirm the manager's **Installed** display as described in the checklist.
Unexpected native prompts are cancelled and reported as a failure. A failed native call can
leave a partial target; retain its receipt, `reconciliationRequired` and reversal data, inspect
the result and reconcile it before a deliberate new operation. Do not blindly retry with a new
operation key or silently overwrite the target.

Before checking positive source IDs in `installedFiles`, Bridge saves an explicitly
incomplete `installCheckpoint` through the mod's `setPluginSetting()` method. This
flushes MO2's dirty native metadata; QSettings synchronization alone cannot do so.
`nativeMetadataSaved` records checkpoint readback. A complete `installProvenance`
is saved only after strict source-ID and Downloads verification. A checkpoint is
historical stage evidence with `installationComplete: false`, never a success receipt.

Offline checks in `development/src/test/test_native_adapter.py` and `development/src/test/test_install_accounting.py` use a
mocked native adapter/pipeline. A native refusal or unavailable capability remains visible,
with no automatic fallback to the legacy copy backend.
The current Downloads adapter is gated to the source-verified MO2 2.5.2 interface and controls.
Preparation extracts only the selected payload and FOMOD configuration XML for verification;
unselected installer variants are not unpacked into the verification folder.

Without `native: true`, existing callers retain the copy backend and its `paths`/`mode`
semantics. Its result has `backend: "copy"`, `installationComplete: false`,
`archiveInstalled: false` and `accountingRequired: true`. Here `archiveInstalled: false` means
source accounting is unverified, not proof that MO2 considers the archive uninstalled. Successful
copying alone must not be reported as a completed MO2 installation.

### Preview and verify an exact native selection (candidate 2.3.7)

Send the same explicit JSON body shown above to `POST /install/preview` before
installing a new target. This is advisory and read-only with respect to the setup:
it reads/hash-checks the original archive, extracts selected members into owned
scratch, observes target availability, companion support and expected context,
then repeats context/archive observations. It does not call the native installer,
refresh Downloads, create a mod or reserve the name. `ready:true` describes those
observations; `/install` must perform its own fresh preflight. A whole batch can
preview each item, but this is not an atomic batch transaction or collision reservation.

`accepted`, `ready`, `verified`, `phase` and `checks` have separate meanings.
Checks use `verified`, `mismatch`, `unavailable` or `not-run`. A validation refusal
includes `refusal.phase`, a fixed `reason` and, for a mapping error, its zero-based
`index`. No raw sidecar values or exception details are copied into the refusal.
Scratch extraction is disclosed separately; read-only does not mean no temporary IO
or HTTP operation bookkeeping.

For an existing target, send the explicit body to `POST /install/verify`. This
produces **new current-state evidence**, not a successful installation response.
`verified:true` requires an exact selected inventory and payload sizes/hashes,
the pinned original archive, positive source mod/file IDs, native association/
version/game/installedFiles, sidecar accounting and a passive exact native
DownloadList Installed row. A sidecar flag alone is insufficient. Missing evidence
or an unavailable native adapter prevents verification. Unknown/local sources
without those source identities need a separate import workflow.

Verification does not reinstall, click refresh, save checkpoint/provenance, change
the setup or rewrite any earlier operation. `installationComplete:false` and
`provenanceCreated:false` stay explicit even on successful current verification.
If supplied, `originalOperationId` refers to a server-generated operation ID from
`/operations`, not a client retry key. Available original outcome summaries remain
unchanged; `requestBinding:not-verified` means the new selection is not proven to
be the historical request. Callers retain the original failed receipt and link it
to this new evidence themselves. Missing old-boot records are not reconstructed.
Private metadata preservation cannot be proved without original fingerprints;
the verifier explicitly leaves that claim unverified and never exports private fields.

All evidence is observational. Snapshot matching is not native/disk atomicity or
external-writer tracking; an unobserved intermediate change can remain undetected.
Bridge mutation overlap or detected context/target divergence prevents readiness/
verification. This API does not qualify runtime compatibility or game behavior.

Future partial `/install` failures include `failureStage`, `checks` and bounded
`payloadInventory` missing/extra counts and samples. `not-run` means a check was
never reached. Keep that original failure; do not retry installation to discover
whether the files eventually settled.

### Agent checklist: archive, dependencies, selection, verification

The bridge executes a supplied selection; the caller owns this procedure for the requested mod
and every dependency installed along the way:

Install each independent mod and each required dependency as its own source-accounted MO2
mod. Preserve the author's mod identity when its installation requires several archives.
Keep real CBBE, 3BA, HIMBO and other third-party installations separate; a shared folder of
selected assets is not a substitute for those installations or their dependency records.
Put genuinely generated BodySlide files in a separate output mod and our compatibility
patches in separate patch mods, retaining the original source mods. Generated outputs and
patches do not replace their required source installations. Apply this rule to every node
of the dependency graph below, retaining all source archives, their IDs and selected options.

1. **Identify the target.** Record the exact game edition and executable runtime, script extender
   and relevant framework versions. Record the original downloaded archive's filename, source
   page/file identity, version and SHA-256. Inspect that file's contents, rather than assuming
   that a mod page or a similarly named archive describes its layout.
2. **Read the installer.** Locate `fomod/ModuleConfig.xml`, including inside a wrapper folder and
   with different letter case. If present, read it and the bundled instructions: required files,
   option groups, flags, conditions, destination paths and overwrite priorities all affect the
   result. Choose options supported by evidence for the exact target runtime and installed
   setup. Preserve the chosen option identities and the reason for each conditional choice.
   If no FOMOD is present, inspect the layout and bundled instructions anyway.
3. **Audit the complete dependency graph.** Read requirements for the selected release and options,
   including the source page, bundled documentation, FOMOD conditions and plugin masters. For
   each required dependency, resolve its exact compatible release and repeat this audit for its
   own requirements until all transitive requirements are covered. Track visited release/runtime
   identities and cycles; a cycle is not evidence that its requirements are satisfied. Record
   each graph edge, its evidence, and whether the required release is verified installed, missing,
   incompatible or unknown. A downloaded archive or a matching mod name is not installed-version
   evidence. Unknown compatibility or an unresolved required edge blocks a claim of readiness;
   resolve it before installing the affected selection. Optional requirements apply when the
   chosen options make them required. The bridge does not solve this graph or infer compatibility.
4. **Build the exact file selection.** Produce a source-to-destination manifest from the installer
   choices, including required files and the effective winner of overlapping destinations.
   For native installation, pass that exact individual-file mapping as `files` with the original
   archive and preserve the choices as `selection`. For legacy copying, use `paths` only when
   its folder flattening reproduces the manifest exactly. More complex legacy mappings need a
   prepared archive containing only the resolved destination tree and a durable record linking
   it to the original archive and choices; this does not complete native source accounting.
   Installing the whole FOMOD archive is not a substitute for resolving its options.
5. **Install and verify.** Preserve the request, terminal operation result and reversal data.
   HTTP 202 means accepted/pending: poll the same operation, and investigate refusals, failures
   and partial results before continuing. After MO2 has completed its refresh, compare the
   installed files and hashes with the manifest, then read `/mods` and `/mod` to verify the
   registered mod and its source identity. Verify that the corresponding source download is
   shown as **Installed** in MO2. A download, accepted operation, copy counter or
   `refreshRequested: true` alone does not prove installation. Record the verified result for
   every successfully installed dependency as well as the requested mod. Enabling the mod and
   checking its priority/plugin state are separate steps before declaring the setup ready.

This is an agent workflow, not an automatic FOMOD interpreter, dependency solver or guarantee
of game compatibility. An unrepresentable selection or unavailable verification remains a
reported limitation; it must not be silently replaced with a whole-archive install or a success
claim.

### When the folder is taken: merge or replace

These modes belong to the legacy copy backend. Native installation refuses an existing target.
MO2's installer asks with a dialog here; the copy backend asks with the `mode` field, and without it
it **refuses** — nothing is written over someone's work silently.

| `mode` | What it does | Key needed | What is lost |
|---|---|---|---|
| absent | refusal with an explanation | no | nothing |
| `merge` | overlays the selection on the previous contents | no | the overwritten files; the reply lists them |
| `replace` | sends the previous contents **to the Recycle Bin** first, then copies | **yes** | nothing irrecoverably |

`replace` is the only mode that loses someone's work, so it sits behind the same
`iUnderstandTheRisk` key as removal (see "Irreversible operations"). A plain install and a
merge need no key.

**The mod name must be a folder name** — no path separators, no colon, not `.` and not `..`.
Anything else is a 400. This is not pedantry: the name is joined into a path inside `mods\`,
and on Windows joining drops the first part when the second is absolute — so `replace` with a
name like `C:\Users\<someone>\Documents` would have sent a stranger's folder to the Recycle Bin.

Order of work: unpack first, wipe second. That is deliberate — unpacking is also what checks
whether 7-Zip is present and the archive is intact. The other way round, a machine without
7-Zip got the mod folder in the Recycle Bin and no install in exchange.

`meta.ini` is left alone on replace: it belongs to MO2 and holds `nexusId`, the category and the
archive name — that is, the mod's identity beyond its folder name.

Either way the reply says what was and what became: `filesBefore`, `filesAfter`, `added` and
`addedCount`, `overwritten` and `overwrittenCount`, `removedToRecycleBin`. The lists are capped
at two hundred names; the counters are not.

**The manual path**, when the files are already laid out:

1. unpack the mod into `mods\<Name>` outside MO2, write `meta.ini`;
2. `POST /refresh` requests a reload. Wait for `/mods` to show the new mod.
3. `POST /toggle` — enable it;
4. `POST /mods/priority` — put it where it belongs.

This registers and enables a folder; it does not establish original-archive provenance or the
source download's Installed state. Apply the same file, source and status verification before
reporting a completed installation.

Verified: a folder created by hand was invisible to `/mods`; after `/refresh` the mod appeared with
priority 1006; `/toggle` enabled it and `modlist.txt` on disk changed from `-` to `+`. Deleting the
folder plus `/refresh` removed the line from the profile.

**Consequence for reads:** while MO2 is running, `modlist.txt` on disk can lag behind memory by a
few seconds. Ask `/mods` for live state, not the file.

---

## Irreversible operations

`/mods/priority`, `/mods/rename` and `/mods/remove` change the setup irreversibly: reordering
changes which files win across the whole build, renaming breaks profile lines that reference a mod
by folder name, and removal deletes the folder **from disk**, not a line from a profile.

`/install` with `"mode": "replace"` belongs there too: it sends the mod's previous contents to
the Recycle Bin, losing someone's work. A plain install and `"mode": "merge"` need no key —
they lose nothing.

`/run` belongs to the same group, and tops it: a foreign process is started under MO2 with the
virtual `Data` mounted, and whatever it does to the setup — rewrites a generator's output, builds
a patch, wipes a cache — the bridge neither controls nor can reverse. Launching is therefore
guarded by both the busy lock and the key.

They therefore do nothing unless the request body contains:

```json
"iUnderstandTheRisk": "yes-I-read-the-docs-and-accept-irreversible-changes"
```

Without it the route performs **no action** and returns an explanation of what it would have done
plus the path to this file. The point is not secrecy — it is that an agent which stumbles onto
these routes cannot damage anything: the value can only be learned by reading this section, that
is, together with the consequences.

Plugin writes are gentler and need only `"apply": true`, because a load order can be rebuilt by
running LOOT, whereas a deleted mod cannot. `/plugins/order` additionally demands the **full**
list and refuses to work if anything is missing or unknown.

---


## Renaming profiles

`POST /profiles/rename`, available in version 2.2.0 and later:

```json
{"profile": "Old Profile", "newName": "New Profile",
 "iUnderstandTheRisk": "yes-I-read-the-docs-and-accept-irreversible-changes"}
```

Only an inactive profile can be renamed. MO2 2.5 prohibits renaming the active
profile; the route returns `applied: false`, `reason: "activeProfile"`. Select
a different profile in MO2 first. The bridge does not switch profiles itself.

MO2's native profile manager performs the rename, preserving profile files,
saves and notifications to other plugins. Invalid names, paths outside the
profiles folder and occupied names (including case variants) are refused. An
identical name returns `applied: false`, `reason: "unchanged"`. A running game
and an unrelated modal dialog cannot be bypassed.

Success includes `op: "profileRename"`, `profile`, `newName`, `current`, `fromPath`,
`toPath`, `how: "mo2ProfileDialog"`, and the reverse request in `undo`. The reverse
request also requires the acknowledgement key. `timeouts.profileRename` and
`profileDialogPollMs` bound the native dialog wait.

The active-profile restriction is verified in the [MO2 2.5.2 source](https://github.com/ModOrganizer2/modorganizer/blob/v2.5.2/src/profilesdialog.cpp#L282-L314).

## While the game is running

When the Bridge detects that MO2 is busy, it refuses setup changes and new launches.
The reply includes `applied: false`, `busy: true` and a card describing the observed busy state.
The same refusal applies when a Windows process scan is incomplete. In that case,
`running.processScanComplete` is `false`, and any listed PIDs are partial observations.

```json
{"applied": false, "busy": true,
 "running": {"app": "SkyrimVR.exe", "pids": [23456], "isGame": true, "viaMO2": true},
 "blocked": "enabling or disabling a mod",
 "why": "SkyrimVR.exe is running and MO2 is busy with it. ..."}
```

The reason is not politeness towards the MO2 window, it is how USVFS works. The virtual `Data` is
already mounted into the game's process. Reordering a mod, enabling a plugin or refreshing the
lists on the fly splits the world in two: the game keeps seeing the old setup while the files on
disk describe a new one. That surfaces later and elsewhere — saves referencing plugins in the old
order, and a `refresh` under a live USVFS can take MO2 down with it.

Refused: `/refresh`, `/install`, `/toggle`, `/run`, `/plugins/state` and `/plugins/order` **with**
`apply`, `/profiles/rename`, `/profiles/clone`, `/profiles/select`, `/profiles/local`, and the whole irreversible trio `/mods/priority`, `/mods/rename`, `/mods/remove`.

Read routes such as `/mods`, `/plugins` and `/resolve` remain available when MO2's main
thread can answer. Plugin state and order previews and VFS export also remain available.
Native installation preview checks that MO2 is ready to install. `/windows` and `/window`
can still inspect and act on the running tool's windows.

Verified against a live MO2 twice. With a tool: `/mods` returned the full list and all nine
write routes refused. With the real game, launched from MO2's own window — six minutes of play
under USVFS, and reads answered **instantly** the whole time: profiles, 97 plugins, virtual `Data`
listings, file providers. MO2's lock dialog does not stop its event loop, so jobs posted from the
server thread keep being executed.

**The game is caught by process enumeration, not by the callback, and that is a necessity rather
than a backup.** MO2 starts Skyrim VR through `sksevr_loader.exe`; the loader spawns
`SkyrimVR.exe` and exits immediately. The name reported by `onAboutToRun` no longer refers to the
living process — the game binary is what must be looked for. Hence `viaMO2` answers "does MO2
consider a run active", while `mo2Run` shows what it actually started.

**How it is detected.** Two ways at once, because either alone lies:

| Method | Sees | Misses |
|---|---|---|
| `onAboutToRun` and `onFinishedRun` | everything MO2 launches — through the bridge and through its own window | whatever its children started, rather than MO2 itself |
| enumerating Windows processes | whether the game is alive, and anything MO2 named | a process MO2 never reported |
| whether MO2's main window is enabled | its own lock, exactly as a person sees it | nothing, until the window is disabled |

Busy is declared if **any** of the three fires. A game started outside MO2 — straight from Steam
— counts as busy too: changing the setup under a running Skyrim is wrong no matter who started
it.

**The launch bookkeeping is never "healed" by a process check, and that is essential.** The
temptation is real: a record remains, no process by that name exists, it looks like garbage. But
MO2 reports the finish itself, and until it does, its lock is still held. So the record is not
garbage — it is the only evidence left.

That is exactly what happened. The `Envoy` plugin started a voice service, `pythonw.exe`, from
inside the game; the game ended, the service stayed alive in MO2's job, and the manager honestly
showed "locked while an application is running". The bridge, having "healed" its bookkeeping,
answered `busy: null` — the protection switched itself off in the very case it was written for.
That state is now visible as `heldByUnknown`: the run is not closed, yet no familiar process is
alive, so the lock is held by something MO2 never mentioned.

**Own launches and foreign ones are tracked differently, because MO2 does not report every
finish.** It reports only what it waited for — that is, a launch from its own window. A program
started by the bridge through `startApplication` is not waited for, and `onFinishedRun` never
arrives for it: the record would hang forever and the bridge would consider itself busy until the
manager restarts. So the bridge clears its own launches as soon as the process dies — about those
it knows the truth without MO2. Foreign ones are held until MO2 says otherwise: that is where the
whole protection lives.

The opposite risk is a stuck record, if the finish notification is lost entirely. There is
deliberately no route to reset it: that would put the lock one request away. Only a person can
clear it, by hand: **Tools → MO2 ApI Bridge** shows what MO2 still considers active and
offers a reset.

There is deliberately no override here, unlike the irreversible lock. There a key confirms a
deliberate choice; here there is nothing to choose — closing the program is the only way.

---

## VFS export format

`vfs-<profile>.csv`, with `;` as the delimiter and CSV quoting for field values:

| Column | Meaning |
|---|---|
| `rel` | path relative to `Data` |
| `winner` | the first provider reported by MO2 |
| `archive` | archive name when the directory walk can read it from MO2 |
| `providers` | every provider separated by `\|`, the first one wins |

---

## Things learned the hard way

**`/run` takes a registered executable name, not a path.** `startApplication` with a full path to
an `.exe` silently fails to create a process: RootBuilder runs, no window appears. With a name from
MO2's executables list (`TexGen`, `DynDOLOD`, `PGPatcher`) it works immediately.

**`waitForApplication` stops the bridge, not just MO2.** The call goes into C++ and never
releases the GIL, and plugins share a single interpreter — so the HTTP server thread freezes along
with the main thread. Observed literally: while a launched tool was running the bridge did not
answer even `/ping`, and came back the instant the tool closed. `/run` with `"wait": true`
therefore waits on its own, via `WaitForSingleObject` on the process handle: ctypes releases the
GIL for the duration, so only that one request's thread is occupied.

**Reading MO2's own windows is pointless.** MO2 is a Qt application; its widgets are drawn inside a
single `HWND` and it has no native child windows. An empty button list on a `Qt*` window means "not
visible to this API", not "no buttons". The mechanism works for WinAPI tools such as the DynDOLOD
and TexGen dialogs, and not for MO2 itself. Such windows are flagged with `qtWindow: true`.

**`/procs` accumulates over the session and never prunes itself.** An entry is added by
`/run` and stays until MO2 closes: the manager does not report the finish of the bridge's own
launches, so there is nothing to wait for. Each entry is therefore checked against the system —
the `alive` field — and `running` says how many are actually up. Without it, three long-closed
tools from the test suite looked like three running programs.

**`/toggle` reports what MO2 applied.** A changed request succeeds when the native
setter accepts it and readback in the original profile confirms `requestedActive`.
`active` and `changed` can be `null` when the target's state cannot be observed.
`nativeAccepted` is the setter's return value or `null` when unavailable or
unneeded. `persistedActive` separately reports the target's observed `modlist.txt`
marker, and `persisted` says whether that observation matches the request.
Both are `null` when persistence cannot be observed.

**`/plugins/state` verifies activation in MO2 before writing `plugins.txt`.** MO2 can reload
the profile from disk before its own writer saves an in-memory change. Bridge updates the
activation markers in the existing lines and preserves all other bytes, including line endings
and any BOM. The `file` field reports which on-disk markers changed. If a requested known plugin
state mismatches native readback, the failed response includes `nativeMismatches`.
Before persistence, a setter exception, missing readback or observed target-profile change
returns `reason: "nativeStateUnconfirmed"` and skips the Bridge write to `plugins.txt`.
An incomplete final native readback can return that reason after a write. Read `persisted`,
`file` and `recovery` separately. If MO2 changed the file before a Bridge write was possible,
the failure records the observed file digest with `file.written: false`.
`nativeStates` records each requested plugin's `before` and `after`. `after: null`
marks an unobserved state. `nativeSetFailed` names the setter that raised, or is
`null`. `profileStillCurrent` describes the sampled target. `memoryApplied` and
`partial` are `true` for an observed change, `false` when all sampled states are
unchanged, and `null` when an unobserved state prevents a conclusion. A failure can
include `undo` if the exact inverse remains admissible for the original profile.
`profile` and `profilePath` identify the original target. Check the live state
before applying any reversal.

Preview and apply check the requested final live activation set against MO2's
required master lists. Apply also checks the sampled `plugins.txt` markers
before reconciling the file. `pluginDependencyConflict` identifies new missing
or inactive masters in `dependencyConflicts`. `pluginDependenciesUnconfirmed`
means the evidence was unavailable or ambiguous. `dependencySource` identifies
the checked activation sample (`memory` or `disk`). Both outcomes stop before
any setter or Bridge profile write. Existing issues can be repaired in a single
batch. Priority and record compatibility need separate verification.

Set `cascade: true` to disable a master and every active plugin that would
lose a required master because of the request, including indirect dependents.
For example, preview with
`{"set":{"Master.esm":false},"cascade":true,"apply":false}`.
`cascadeDisabled` lists the added targets, `changes` shows the live plan, and
`diskChanges` shows the marker changes in `plugins.txt`. The calculation uses
both live and saved activation samples. A dependency that was already broken
in both samples does not trigger another disable. The caller can use
`expectedPluginsSha256` from `pluginsSha256` when applying after a preview.
The live plan is recalculated at apply time.

The cascade refuses a contradictory enable request, ambiguous evidence or a
cycle that prevents ordering the live changes. It disables each dependent
before its masters and checks the native result before continuing. If MO2
refuses a step, independent steps can complete and dependent steps are skipped.
The result reports the observed changes and the Bridge skips the file write.
A successful reversal includes the automatically disabled live
plugins. With `cascade` omitted or false, the request only targets the plugins
explicitly listed in `set`.

`recovery` reports the distinct pre-write copy's path, SHA-256 and size when
Bridge prepares a change. After a successful disk edit, `file.recovery` reports
that copy too, and `file.backup` reports the backup. Keep recovery copies needed
for rollback. A returned `undo` checks the profile name and path, instance,
`expectedStates`, `expectedPluginsSha256` and `expectedResultSha256`. When the
native state and exact file bytes cannot both be recreated from known evidence,
Bridge withholds `undo` and reports `undoUnavailable` when applicable. Apply
multiple inverses in reverse order. The file checks observe specific points in time.

**`/refresh` acknowledges scheduling.** `refreshRequested: true` and the legacy
`refreshed: true` mean that Bridge called the native refresh method. With
`refreshCompletion: "unobserved"`, verify the specific mod, plugin or VFS state
needed before proceeding. The refresh runs asynchronously in MO2.

**`/vfsexport` takes the tree from MO2 itself.** `IOrganizer.virtualFileTree()` returns the merged
`Data`. The older approach — seed the root from individual mod trees, then walk breadth-first with
`listDirectories` — remains as a fallback (`"legacyWalk": true`) and only existed because
`listDirectories('')` and `('.')` return nothing, making the root look unreachable. The `how` field
in the response says which method produced the dump: the two give different path counts.

The `virtualFileTree` export does not collect archive names. The directory walk uses
the names it gets from MO2's `findFileInfos`; `fromArchive` counts rows with a
reported name. With MO2 archive parsing disabled (`archive_parsing_experimental=false`,
the default), BSA contents do not enter the virtual tree.

**Answers depend on the active profile.** `/origins` for a file from a category absent from the
current profile returns nothing. That is the truth about the profile, not missing data.

---

## Translating

All user-facing strings live in `i18n.py`, separated from the logic. To add a language: copy the
`EN` dictionary, translate the right-hand sides, leave the keys untouched, register it in `LANGS`,
and select it with the `language` setting. Keys are short latin labels rather than English
sentences — a sentence changes during proofreading and would detach every translation at once.

A missing key never breaks anything: English is used, and if that is missing too, the key itself.

---

## Settings

The port and the language are set in MO2's plugin settings dialog. Everything else — main-thread
timeouts per kind of work, list lengths in replies, where to look for `7z.exe`, Nexus domains per
game name — lives in `mo2aibridge-config.json` next to the plugin. The file is created on first
start from the built-in defaults; whatever it lacks falls back to the defaults, so an old file
survives new keys. A broken file does not bring the bridge down: the reason is logged and the
defaults are used.

The defaults contain no machine-specific paths: the `7z.exe` candidates are assembled from the
`ProgramFiles` and `ProgramFiles(x86)` environment variables and complemented by a `PATH` search.

---

## Layout

| File | Layer | Knows about |
|---|---|---|
| `winapi.py` | operating system | windows and buttons; nothing about MO2 or the network |
| `operations.py` | transport | boot-scoped outcomes, retry keys and worker continuations |
| `runtime.py` | transport | the Qt main thread, sockets, JSON, the token |
| `services.py` | domain, facade | binds GET, tracked POST and fresh POST to domain methods |
| `base.py` | domain | the areas' context, the shared mutation recipe, the card signature |
| `busy.py` | domain | MO2 busy state: run bookkeeping and the three lock sources |
| `reading.py` | domain | reading state and the virtual Data |
| `vfsverify.py` | read-only domain | VFS batch validation, physical file hashing and per-file evidence |
| `modalui.py` | native Qt adapter | visible modal dialog and button inspection |
| `install.py` | domain | installing a mod: fresh, merge, replace |
| `installationaudit.py` | read-only domain | advisory selected-native preview and independent current-state verification; no install, refresh or provenance writes |
| `archives.py` | archive boundary | pure path/listing/selection plans; `ArchiveExtractor` owns 7-Zip and scratch cleanup |
| `provenance.py` | pure policy | historical receipt comparison, without IO or current-byte certification |
| `nativeinstall.py` | MO2 installer | one-use explicit selection through MO2's original-archive installation pipeline |
| `mods.py` | domain | enable, disable, refresh; priority, rename, remove |
| `nativeui.py` | native Qt adapter | exact target removal through MO2 2.5.2's complete ModList model path and native profile management |
| `profiles.py` | domain | profile rename, names, conflict checks and both locks |
| `loadorder.py` | domain | plugin states and load order, writing `plugins.txt` |
| `launch.py` | domain | launching programs and their windows |
| `updates.py` | domain | updates from live Nexus: the request through MO2, the daily allowance, the mod cards |
| `updatepolicy.py` | domain, pure | the decision rules alone: no network, no MO2, no disk - the only part that can be checked with a table |
| `plugin.py` | lifecycle | MO2's plugin interface |
| `config.py` | settings | the port, timeouts, list limits, where to look for 7-Zip; across all layers |
| `i18n.py` | strings | across all layers |
| `journal.py` | journal | levels and sinks: what is written and where, and one sink failing loses neither the line nor the plugin |

The domain layer is split by area, and none of the areas knows about HTTP. Every area receives
one `Context` — the `IOrganizer`, the way onto the main thread, where to leave a trace, the
settings — and the shared busy lock `BusyGuard`. Mutating routes all follow one recipe,
`Domain.change`: refuse if MO2 is busy → validate the input → run on the main thread → sign the
card. `Services` is a thin facade: the same 32 methods, the same names, and the bookkeeping
attributes (`launched`, `game_exe`, `procs`) where they always were, because tests rely on them.

`__init__.py` deliberately holds only the factory, and imports `mobase` lazily: otherwise
`from mo2aibridge import i18n` would require a running MO2, and the lower layers could not be checked
on their own.

---

## Security

The server binds to `127.0.0.1`. It generates a fresh, random 32-character token on each
Bridge server start. It compares ASCII tokens in constant time.

The bridge grants full control over the mod setup: enabling and disabling mods, changing load
order, launching programs. Those are the same rights any program started by the user already has,
but reachable over a loopback socket. Keep it enabled while something is using it.

---

## License

MIT, see `LICENSE` next to this file. Use, change and redistribute freely, keeping the author
line. The author shown in MO2 is the Nexus name: `author()` in `plugin.py`.

## Reliable requests (2.3.0)

Read `GET /session` first. The server boot changes whenever the bridge starts; the instance
ID identifies the canonical profiles directory. Keep a unique `callerRunId` for your test run.

`bridgeBuildSha256` identifies the package build declared when the Bridge package was imported.
It stays fixed when the HTTP server restarts in the same loaded package. A direct source install
without generated metadata reports `null`. To compute the expected value from a package, sort
all `[relativePath, fileSha256]` pairs by their case-sensitive paths, using `/` separators and
lowercase SHA-256 hex digests. Use paths relative to `mo2aibridge/` and omit the generated
`_build.py`. Take SHA-256 of the UTF-8 JSON array with no extra whitespace and with non-ASCII
characters written as-is. This declaration provides package provenance. Verifying installed files,
the ZIP itself or code from mixed installations requires separate evidence.

For each tracked POST, send a unique `idempotencyKey` and/or `operationId`, together with
`expectedServerBootId` from that session. Retry the exact same route and JSON body:

```json
{"binary":"SKSE", "args":[], "wait":false,
 "callerRunId":"test-2026-10-04", "operationId":"launch-1", "idempotencyKey":"launch-1",
 "expectedServerBootId":"<serverBootId>", "expectedInstance":"<instanceId>",
 "expectedProfile":"SkyrimVR-Core",
 "iUnderstandTheRisk":"yes-I-read-the-docs-and-accept-irreversible-changes"}
```

The registered executable name must match MO2 exactly. A matching retry returns the original
operation, including refusals or failures. A changed body with the same key is rejected.
Without a retry key, a second POST is a new operation. A stale boot ID is rejected, so an old
request cannot silently relaunch after a restart. Setup mutations and `/run` check supplied
`expectedInstance` and `expectedProfile` on Qt before acting. Window actions and VFS exports
do not mutate the MO2 setup and do not promise those target preconditions.

HTTP 202 is a pending outcome, not a failure or permission to launch again. Poll
`GET /operations?id=<operation.id>` until `terminal: true`, then inspect `httpStatus` and
`result`. POST requests are tracked even without a retry key, apart from the
fresh reads `/vfs/verify` and `/analyze/paths`. Operation IDs include the server boot.
The registry retains up to `operationLimit` outcomes (default 4096), including retained
old-boot outcomes described above; completed current-boot records otherwise retire at stop;
it refuses new work at capacity rather than forgetting a key and allowing a duplicate.
`operationWaitSec` (default 120) bounds the initial HTTP wait.

Native Qt jobs have an atomic deadline. A queued job cancelled at timeout returns 504 and
cannot run when the UI resumes. An already started job keeps its continuation; POST returns
202 while `/operations` can still be polled. Read requests may instead return a native `job`
with HTTP 202; poll `/operations?jobId=<job.id>`. `mainThreadJobLimit` defaults to 4096:
completed native job records can be replaced, while POST outcomes and retry keys are retained.
Shutdown cancels queued jobs; it does not claim to cancel an already executing native call.

`/run` keys are opaque `<serverBootId>:pN` strings. Process cards use `pid`, `creationTime`
(Windows FILETIME ticks) and executable `path`. `/procs` separates the original process
(`role: loader/game/tool`) from verified `gameChildren`. Descendants must have an observed
parent chain and compatible creation times; a name match alone is insufficient. `gameAlive`
is `null` when no game process has been verified. The SKSE loader exiting therefore does
not mean the game exited. PID reuse fails the identity check. A child missed before its
intermediate parent exits remains unknown; do not infer absence or completion from it.

## Profile capabilities (2.3.0)

`GET /profiles/capabilities` advertises rename, clone and select through the native MO2 2.5
profile manager. Clone returns the source and created paths plus `reversal`, while keeping
the active profile. Select reads the actual active profile back and returns an `undo` request.
All require the acknowledgement key and obey the busy lock. Use a fresh operation key for an
undo. The native dialog adapter refuses missing controls or a pre-existing modal dialog.

Local-save/local-INI setters and Root Builder are explicitly unavailable. MO2 2.5.2 exposes
no safe public profile flag setters; disabling flags through its remembered confirmation
can delete files before the caller can choose to preserve them. `/profiles/local` therefore
returns `applied: false`, `reason: unsupported`. Root Builder private modules/settings are
not imported or modified. Profile deletion is also not exposed; clone reversal identifies
the created profile for removal through MO2.

## Process ownership and argv (2.3.1)

The bridge duplicates MO2's borrowed process handle immediately on the Qt thread and owns
that copy until it stops. MO2 closing its copy therefore cannot fabricate an exit. A failed
Windows wait is reported as unknown/error, never a successful exit code. Process creation
and exit times remain readable from the owned handle after termination; a cached path is
used only with that same process object. Stopping the bridge closes its copies, leaving
the launched programs running.

For ordinary argument values, prefer `/run` with `argv: ["path with spaces\\probe.py"]`.
The bridge quotes every value according to Windows argv rules, including empty strings,
quotes and trailing backslashes. Supply either `argv` or `args`. Existing `args` keeps its
legacy MO2 command-fragment semantics: quote paths containing spaces yourself. A response
includes the actual fragments in `args` and the original values in `argv` when supplied.

For acceptance against a separately installed package, set `MO2AIBRIDGE_TOKEN_FILE` to
its token file path. The default remains the source package's token file. The token itself
is never supplied through an environment variable or committed.

## Health and Unicode logging (2.3.2)

`/ping` uses cached game identity for its initial busy check and queues only one
native read under `timeouts.ping` (15 seconds by default). A cold cache is warmed
inside that same native read; it no longer adds a separate `timeouts.gameName`
wait. The response adds `busyKnown`: false means the game executable cache is
unavailable, so a null `busy` alone must not be interpreted as proof of idleness.
Since 2.3.8, `busyKnown` is also false when a process scan is incomplete, even
when the game name is cached or the scan has returned some PIDs.
Setup-write guards keep their normal native game lookup and all busy protections.
An unavailable main thread still returns `ok: false` and its diagnostic.
This bounds the Qt queue wait; a host call holding the entire Python interpreter
cannot be recovered by an in-process HTTP timeout.

Messages to MO2's Qt logger are explicitly UTF-8, preserving Russian and other
Unicode text without disabling that sink. The independent file log remains UTF-8.
Standalone regression checks: `python development/src/test/test_health_logging.py` (PyQt6 required).

## Mutation failure handling (2.3.3)

Queued setup mutations check busy state again when Qt executes them. Installation
also rechecks the expected session/profile and busy state after extraction, before
creating or changing the target. This is a fresh guard, not a transaction lock over
other MO2 plugins or external writers.

`/plugins/state` does not report success when `plugins.txt` cannot be persisted or a
requested entry is absent. The response has `failed: true`, `partial: true`,
`persisted: false`, reversal data and `reconciliationRequired: true`; tracked HTTP
operations finish with status 500 and state `failed`. In-memory effects may remain.
The same retry key returns that failure. After inspecting it and removing the cause,
a deliberate new request can reconcile disk even if memory already matches. A
converged no-op preserves the previous backup. Files use unique drafts that are
closed and flushed before replacement.

Installation validates every selected extracted folder before target changes.
Enumeration failures are errors, including failures in nested folders. If copying
or replacement partially fails, the reply retains the original error, target and
partial effects, and requests MO2 refresh when idle. `refreshRequested` means the
asynchronous refresh was requested, not completed. A failed inventory is reported
as `inventoryKnown: false` with null counts. Failed merge replies distinguish
`confirmedOverwritten` and `possibleOverwritten`; the successful legacy
`overwritten` field remains an inventory intersection. No automatic rollback is
performed. Inspect and reconcile partial results before launching.

The native `GamePlugins.writePluginLists(organizer.pluginList())` path was separately
qualified in isolated MO2 2.5.2 with Skyrim VR: disk state/order, native reread and
full refresh preserved the fixture changes. It is not enabled automatically here:
provider behavior and failures require qualification for each supported setup.


## Failure integrity and HTTP limits (2.3.4)

Stopping/restarting the HTTP bridge retains MO2-lifetime launch evidence. Native
callbacks are registered once and continue recording launches while HTTP is stopped.
New HTTP boots still have fresh tokens, operation IDs and process-history keys.
A failed native mod removal returns HTTP500 with reconciliation details and keeps
its archive, including when withArchive was requested.

Every value in /plugins/state's set map is validated before any mutation, using
the same true/false parser as /toggle. String false/0/off/no mean disabled; null,
containers and other invalid values reject the entire batch.

A failed plugins.txt swap preserves the preceding successful .bak. The next backup
is staged separately and published after the main file swap. If only publishing
the .bak alias fails, persistence succeeded: file.backupPublished is false,
file.backupError explains the error and file.backup names the retained unique
recovery file. Preserve that path with the operation outcome. This is two separate
file publications, not a multi-file transaction or automatic crash recovery.

/analyze and /vfsexport add complete, partial, errorCount and bounded errors.
/analyze also reports inventoryComplete and conflicts.complete/attempted/succeeded/
failed. The legacy conflicts.checked indicates that checking was requested; use
conflicts.complete before drawing a conclusion about absent conflicts. An export
that used a failed native-tree fallback is conservatively marked partial.

/windows?key checks the recorded process identity before and after enumeration.
/window optionally accepts key alongside hwnd to require the live recorded process
to own that window before acting. Explicit pid and raw hwnd requests retain their
existing semantics; callers using launch history should supply the launch key.

The optional http configuration object defaults to headerTimeoutSec=15,
bodyTimeoutSec=30, maxBodyBytes=8388608 and maxHandlers=16. Header/body deadlines
bound the whole input phase, including slow trickles; they do not shorten native
work or operation polling waits. Bad/duplicate lengths and Transfer-Encoding are
400; oversized bodies are413; incomplete-input deadlines are408; saturated handler
capacity is503. A rejected input does not dispatch an operation. Shutdown closes
accepted client sockets without waiting for unfinished native work.

For keyed window actions, identity and parent/child ownership are rechecked immediately
before posting. Validation and Windows message dispatch are not an atomic operation.

Unknown explicit foreign games are refused before contacting Nexus unless mapped in
`nexusDomains` or covered by an intentionally configured `nexusDomainDefault`.
Legacy download sidecars without `gameName` retain the managed-game assumption.
A mixed own/foreign launch of the same executable keeps the conservative busy lock
until native completion or the existing manual reset; no completion is guessed.
