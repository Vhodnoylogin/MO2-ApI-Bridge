## Native host and managed test environments

The full-token `GET /api` reports the C++ virtual methods in the UIBase headers
used for this build. A missing live interface has an empty list. This identifies
the native surface of the loaded adapter. Use the routes and capabilities in
`/session` to decide which HTTP calls the current server accepts.

### Direct orchestration and reconnection

A model can use the local API without an Autotest runner. Keep one exclusive
queue ticket for the entire operation. The queue owns the ticket and the
binding to a game process. The model requests preparation, launches, checks
and restoration. Bridge performs and verifies the manager work. A game
adapter reports observations inside its own process.

**Before sending any change**, keep a private record outside the installation
of the manager PID and creation time, instance, boot, original and temporary
profile names, lease, route and fresh operation ID. Keep the request inputs
needed to verify the result. Never store tokens in that record or send them
to the game. An operation ID identifies one request on one route in one boot.
Use a new random ID for each change, including a deliberate restart.

#### Check the manager

Use `GET /session?include=ping`. Match `mo2Pid` and `mo2CreationTimeText` to
the intended Windows process. The time is a decimal FILETIME string in
100 ns ticks. Compare strings or exact 64-bit integers. Never use a float.
Check `instanceId`, `serverBootId`, the profiles root, `ping.game`
(`SkyrimSE` or `SkyrimVR`) and `ping.profile`.

With `environmentReservation="manager-reservation/1"`, a fresh idle handoff
requires all of the following. These checks provide no permission on their own.

| Observation | Required before handoff |
| --- | --- |
| Session | `mutation=null`, `mo2ClosePending=false` |
| Ping | `ok=true`, `busyKnown=true`, `busy=null` |
| Ping flags | `environmentReserved=false`, `programsActive=false`, `dialogsActive=false`, `researchActive=false` |
| `ping.downloadActivity` | Same process, boot and instance, fresh `idle`, `closeBlocked=false` |

A prepared lease reserves the manager even between launches. Reservation
also covers deployment return and File Watchdog sorting. Missing, stale,
mixed or unknown observations block handoff. Recheck at the point of use.
Only the owner can release the reservation through a verified restore.

#### Minimal session without saves

This example uses an already configured SE test profile and an authorized
game launch. It exercises the manager lifecycle only. Add the scenario's
required mods, order, providers and save options before preparation.
For VR use the verified VR source and the appropriate VR runtime.
The sample bodies below use field placeholders. Substitute values as JSON
strings, including a fresh 32-character lowercase hex lease and a run ID
of the form `YYYYMMDD-HHMMSS-xxxxxx` with six lowercase hex digits.
Generate each operation ID independently. Do not send placeholder values.

1. Require a free manager and `GET /environment` in `idle` or a confirmed
   prior `restored` state. Send `POST /environment/prepare` once.

<!-- model:prepare -->
```json
{
  "expectedInstance": "<instance>",
  "expectedServerBootId": "<boot>",
  "expectedProfile": "<original>",
  "sourceProfile": "<source>",
  "testProfile": "Autotest-<run>",
  "runtime": "se",
  "leaseId": "<lease>",
  "operationId": "<prepareId>",
  "protectConfigs": true,
  "originalSaves": true,
  "iUnderstandTheRisk": "yes-I-read-the-docs-and-accept-irreversible-changes"
}
```

2. Check the terminal result and reread `GET /environment`. Verify the
   prepared bindings, profile, VFS and protections as described below.
   After the queue has recorded the intended launch, send `POST /run` once.

<!-- model:run -->
```json
{
  "expectedInstance": "<instance>",
  "expectedServerBootId": "<boot>",
  "expectedProfile": "Autotest-<run>",
  "leaseId": "<lease>",
  "callerRunId": "<run>",
  "operationId": "<launchId>",
  "binary": "SKSE",
  "wait": false,
  "iUnderstandTheRisk": "yes-I-read-the-docs-and-accept-irreversible-changes"
}
```

3. Require `started=true`, `processHandleOwned=true` and a matching live game
   as described below. A successful loader start does not establish game
   readiness. Wait for the owned processes and any sorting to finish.
   During `running` or `restoring`, do not restart or release the lease.
   Check `launchOperationId` against the most recent dispatched launch.
   If using owned saves, complete the checkpoint procedure first.
4. Only after a fresh `prepared` check, a restart can use the same lease,
   run ID and profile with a **new** launch ID. Repeat the process checks
   and bind the new process independently. When finished, return the
   profile with `POST /environment/restore`. For a nonempty owned-save
   checkpoint add the verified client receipt specified below.

<!-- model:restore -->
```json
{
  "expectedInstance": "<instance>",
  "expectedServerBootId": "<boot>",
  "expectedProfile": "Autotest-<run>",
  "leaseId": "<lease>",
  "operationId": "<restoreId>",
  "iUnderstandTheRisk": "yes-I-read-the-docs-and-accept-irreversible-changes"
}
```

5. Read `GET /environment`. Match the lease, original profile, restored
   state and verified return evidence. Then verify the queue's release
   conditions. The active profile after restore is the original profile.

#### A POST reply was lost

With `operationLookup="route-operation/1"`, a full client can recover the
server record without knowing its internal ID. Use exactly four URL-encoded
parameters. For example, after losing the first reply to the launch above use

```http
GET /operations?route=%2Frun&operationId=<launchId>&expectedInstance=<instance>&expectedServerBootId=<boot>
```

* On reconnect, first verify the same manager, creation time, instance and
  boot. For a profile switch compare the observed profile with the possible
  states of that one operation. The lookup itself is independent of the
  selected profile.
* HTTP 200 returns the same record as `GET /operations?id=<serverRecordId>`.
  Verify `serverBootId`, `route`, `operationId`, `id` and any `callerRunId`.
  A POST with HTTP 202 is pending. Poll GET until terminal with a deadline.
  Require `state="succeeded"`, successful `httpStatus` and `result.applied=true`.
  Confirm the current environment and, for a launch, live `launch` evidence.
  The original `result` never becomes a live process observation.
* HTTP 404 `operationNotObserved` can race admission. Retry **only the GET**
  within the deadline. Absence does not prove the POST failed. Never resubmit
  a launch on an ambiguous result. A changed boot, unresolved operation,
  unexpected bindings or timeout calls for recovery. Retain the ticket,
  journal and files. No process or lease is adopted across boots.
* After a lost checkpoint or restore reply, verify the matching checkpoint
  ID, pairs and receipt as applicable. A failed or refused operation is
  diagnostic evidence. Never treat it as successful cleanup.

#### Read-only queue observation

With `observerAccess=true`, the queue can read
`observer-mo2aibridge-token.txt` from the instance runtime. The same
`-<port>` suffix rule applies. Use only the local header `X-Token` and
check `X-Bridge-Access: observer`. This token permits only `GET /session`,
`GET /ping` and, when advertised, `GET /launch/status`. It grants neither
access to the operation log nor any write. Research access is independent.
Do not pass credentials via command lines, environment variables, logs or
the game adapter.

Require `launchBinding="lease-process/1"` and `launchStatus="bound-launch/1"`.
Use the identity from the exclusive ticket, never values supplied solely by
a game process. Send these five URL-encoded parameters.

```http
GET /launch/status?operationId=<launchId>&expectedInstance=<instance>&expectedServerBootId=<boot>&expectedProfile=Autotest-<run>&leaseId=<lease>
```

The reply projects a successful current `/run` record. Verify the operation
fields described above and `launch.operationRecordId == id`, `launch.key`,
`launch.operationId`, `launch.callerRunId`, `launch.profile`, `launch.leaseId`,
`launch.instanceId` and `launch.serverBootId`. HTTP 404 `launchNotObserved`
covers a pending, failed, stale or unbound launch. HTTP 400 covers malformed
selectors or a mismatched instance or boot. Neither grants control.

* Require `launch.process` to identify the expected loader with
  `evidence="startApplicationHandle"`. The loader may already have exited.
  Require exactly one matching `launch.gameChildren` entry with
  `role="game"`, `evidence="parentChain"`, `alive=true`, and
  `launch.gameAlive=true`. Match PID, `creationTimeText` and absolute
  `path` against the actual local peer and expected game. Check `parentPid`
  against the loader or verified related loaders in `launch.skseLoaders`.
  Missing or ambiguous evidence means wait within a deadline or recover.
* The response is an observation. It is reusable for checks and is **not**
  a one-time authorization. The queue must bind its local pipe peer, Windows
  identity and process nonce to this launch, consume authorization only once
  and recheck ownership before actions. Never grant a second session solely
  because the same PID, file name or nonce reappears.

### Reading paths in one mod

`POST /analyze/paths` compares two organizer observations around a physical
membership check. Both include the profile, mod identity and priority order,
plugin activation, priority and load order, and Bridge mutation generation.
The host also rechecks the ordered origins of each distinct path. A change
invalidates **every** row, including repeated paths. Discard the whole batch
on `snapshot.state="diverged"`. A failed second observation leaves
`snapshot.state="unknown"`, `mappingRechecked=false` and no usable rows.

A missing path below a verified mod root yields `looseMember=false`. A
missing root, an inaccessible component or a redirected directory or file
leaves `looseMember=null`. A stable native provider list is independent of
that uncertainty. Check `complete` and the individual statuses. These
observations cannot exclude changes between samples or other disk writers.

### Managing a test environment

| Method | Effect | Inputs | Result |
|---|---|---|---|
| GET /environment | R | sourceProfile?, devbench?, resources? or saves with launchOperationId or leaseId with checkProbe | live state and lease, optional source order and registry, or an owned save snapshot |
| POST /environment/prepare | W! | bound request, sourceProfile, testProfile, runtime, vfsPins?, orderSha256?, requiredMods?, pluginOrder?, protectConfigs?, originalSaves?, copiedProfileMods?, saveFixture?, ownedSaves?, vrCalibration?, stagedPlugins?, screenshots?, activationHandStartupFixture? | create a disposable profile and verify the requested environment |
| POST /environment/checkpoint | W! | bound request, launchOperationId, pairs | confirm the complete save set after exit and recheck readiness |
| POST /environment/restore | W! | bound request, saveReceipt? | return to the original profile and remove only the verified temporary copy |

The client chooses the source, names the temporary copy, requests its
creation and activation, controls restarts and explicitly requests the
final return. Bridge uses MO2's configured profiles directory. It checks
the lease before removing the temporary copy. An exit event never authorizes
profile deletion. A failed prepare rolls back only its own verified changes.
No environment request accepts a profile directory or an output path.

These routes require the full token, the Skyrim SE or VR adapter and VFS
verification. Check for `capabilities.environment="mo2-environment/1"` and
`capabilities.environmentScope="profile-vfs-deployment/1"`. Check each
optional capability only when its input is needed. Hold exclusive permission
to use this instance. A lease identifies work within a single server boot.
It cannot replace permission, a queue reservation or a durable recovery record.

1. Resolve the instance, current boot and active profile as above. Check the
   environment for `idle` or a completed `restored` state. Do not take over another lease.
2. Save a fresh random `leaseId` of 32 lowercase hexadecimal digits before the
   first request. All environment writes require this value, `expectedInstance`,
   `expectedServerBootId`, the *currently active* `expectedProfile`, a distinct
   `operationId` per change and the [acknowledgement](#irreversible-operations).
   Keep the same lease for prepare, every authorized launch, checkpoint and restore.
   If a reply is lost, look up the operation and read back the environment.
   Do not repeat a launch or create a second test profile to resolve uncertainty.
3. Prepare with an existing `sourceProfile`, an unused `testProfile` of the form
   `Autotest-YYYYMMDD-HHMMSS-xxxxxx` (six lowercase hex digits), and `runtime`
   equal to `se`, `vr-hardware` or `vr-virtual`. The source and originally
   selected profile may differ. The temporary copy has local settings and
   local saves. Its `saves` directory starts empty unless you request a verified
   pair or the mapping probe for new saves. Unsupported options are refused.
4. To pin the source order, send `orderSha256` with three SHA-256 strings keyed
   by `modlist.txt`, `plugins.txt` and `loadorder.txt`. Each entry of `vfsPins`
   specifies either `{"path":"Data-relative/name","absent":true}` or a
   Data-relative `path`, an expected absolute provider file `real` and its
   `sha256`. Bridge resolves providers itself. Virtual VR also requires
   `SKSE/Plugins/OpenCompositeInput.dll` and `Root/openvr_api.dll` to be absent
   in those VFS locations. All pins together must fit `vfsBatchPathLimit`.
5. Require a successful terminal operation. Its `result` must match the instance,
   boot, lease, runtime and test profile. Require `state="prepared"`,
   `ready=true`, `evidence.profileReady=true`, `evidence.vfsReady=true` and
   zero `evidence.vfs.mismatches`. Bridge checks the exact set and relative
   priority of active managed mods against the copy before and after the VFS
   audit. Foreign content, separators and Overwrite are outside that mod list.
   Inspect `checked` and `items`. Only the
   specified paths and mandatory runtime checks were verified. Preparation
   starts no game. Any separately authorized launch must use the registered
   `SKSE` entry, a fresh operation, this lease and current session bindings,
   with no extra arguments or working directory. The server rechecks readiness.
6. Wait for all owned processes to exit. With `ownedSaves`, follow the
   [checkpoint procedure](#new-saves-and-restarts-in-the-same-lease) before
   restarting or restoring. For other runs requiring deployment return,
   `state="restoring"`, `ready=false`, `reason="deploymentReturnPending"`
   and `recoveryRequired=false` mean to wait and poll within a deadline.
   Recheck the same lease before any further action. During this phase another
   launch, a change of profile and a close are unsafe.
7. Restore once the post-run checks have completed. Require `state="restored"`,
   `ready=true`, the original active profile and `evidence.profileRestored=true`.
   Only then can a client release the session or arrange a handoff. A refused
   prepare can return `blocked` after rollback. If `recoveryRequired` is
   true, preserve the lease, operation IDs and observed state for recovery.
   Never delete unverified files or close a manager to clear a refusal.

During dispatch of a program in this server boot, `GET /procs` can return a
snapshot with `mutation.op="run"`. The process handle may still be pending.
Wait for the operation to finish and check the session and processes again
before considering a handoff or a close.

### Game root and output ownership

Read `evidence.rootBuilder`, `evidence.rootDNA` and
`evidence.fileWatchdog` before relying on a prepared environment. These
integrations are optional. The host accepts an already deployed loader,
a verified RootDNA deployment or the supported Root Builder workflow.
An existing build of unknown ownership must be resolved by its owner.

- In SE the host temporarily suspends Root Builder 5.1.1 autobuild and
  redirect, checks that enabled mods have no pending root payloads and
  restores the original settings afterwards. VR supports the pinned
  copy configuration. The host compares the copy plan to the deployment,
  rechecks the inputs and backups after exit and returns only changes
  it can attribute to the lease. It never requests a blanket Clear.
- Use separate MO2 installations to test RootDNA and Root Builder. The
  verified RootDNA package refuses preview, deployment and removal when
  it finds Root Builder in the plugins directory. Its check uses the
  directory entries, including disabled plugins. File Watchdog can be
  tested with either manager.
- For RootDNA the host verifies the source profile definition, live link
  targets, markers, removal policy, recorded backups and foreign ownership.
  If the operator registered a stock game copy, inspect `stockGame`. The
  stock executable must have the expected name and size. `sameBytes`
  independently reports whether its digest matches the active executable.
- File Watchdog uses the current profile's output routes. Bridge drops an
  inherited Watchdog output assignment only in the test copy. It checks
  for outstanding operations across profiles, requires an isolated empty
  Overwrite and refuses `stagedPlugins` when File Watchdog is active.
  Use an installed test mod for such a setup.

When RootDNA or File Watchdog is enabled, `implementation.declaredVersion`
identifies the version declared by the pinned plugin code. Its sibling
`sha256` maps checked source names to hashes. A download label can differ
from this version. These checks cannot establish that external callbacks
will run, or guarantee recovery after a manager crash.

### File Watchdog after a launch

On Skyrim SE and VR, look for `capabilities.fileWatchdogSort="fw-sort/1"`.
It indicates the host can request routing. Before starting the game or
its loader through `POST /run`, Bridge verifies File Watchdog 4.3.1, the
selected profile, its output assignment, journal and operation locks.
Leave Overwrite and any bound Runtime Staging output empty of files
except the staging mod's own metadata. Shared output layouts require
manual handling. Other tools do not trigger this sorting path.

* A refusal before dispatch returns `applied=false`, `started=false`,
  `reason="fileWatchdogRefused"` and details in `fileWatchdog.reason`.
* The initial launch receipt can say `fileWatchdog.state="pending"` even
  with `wait=true`. Replaying the same request returns that original
  receipt. Poll `GET /operations?id=<operation.id>` and read
  `launch.fileWatchdog`, or match the launch key in `GET /procs`.
  Keep the same server boot and profile. A terminal dispatch or a loader
  exit alone does not confirm routing.
* Wait for `verified=true` and either `sorted` or `noOutput`. The former
  supplies `stagingFiles`, `overwriteFiles`, `journalSha256` and an
  `outputs` map of mod names to file counts and inventory digests.
  `noOutput` covers just the two observed input locations. A missing
  receipt supplies no proof of sorting.
* If a post-launch check reports `blocked`, inspect `reason`, the
  original files, destination mods, journal and any `recoveryDirectory`.
  That directory can contain only part of an interrupted transfer.
  Do not retry a move,
  remove a file or switch profiles to clear `recoveryRequired`.

MO2 2.5.2 does not deliver the expected executable name to File Watchdog
on the asynchronous organizer path. After confirming exit of the retained
process family and observing an idle organizer, Bridge invokes the plugin's
own **Sort staging** and **Clean OW** commands as needed through its hidden
tool dialog. It does not synthesize a global finish event or run unrelated
maintenance. A second launch, an input outside the observed time window,
a different destination file or an unexpected ownership change invalidates
the check. Timestamps alone cannot establish authorship. Keep other writers
out of the two input directories during a run.

In a normal profile the output stays in the profile's File Watchdog mods.
For a disposable lease, `evidence.fileWatchdogRun` reports the latest
outcome and `archiveDirectory` on a sorted receipt points to the preserved
output and journal under `runtime/MO2ApIBridge/watchdog-results`.
Wait through `restoring` with `reason="deploymentReturnPending"` before
continuing to `prepared` or `awaitingCheckpoint`. Check the final
environment separately before releasing a lease or closing MO2.

### Obtaining the source order

When `capabilities.environmentSourceOrder` is `profile-order/1`, use the
full token to request `GET /environment?sourceProfile=<name>` before
preparation. Encode one exact profile name as a UTF-8 query value. Supply
`expectedInstance`, `expectedServerBootId` and `expectedProfile` for the
currently selected profile, which can differ from the source. This read
requires a free environment and leaves the active profile unchanged.

Check the session bindings, `idle` or `restored`, and `sourceOrder.profile`.
The three SHA-256 values in `sourceOrder.orderSha256` cover the bytes of
the saved order documents held open together. Pass the object unchanged
as `orderSha256` on prepare. A mismatch stops preparation. The game
adapter supplies `sourceOrder.primaryPlugins`. This list describes the
adapter's primary plugins, without asserting their live activation.

With `environmentSourceDevBench="source-devbench/1"`, add `devbench=1`
to the source query. The optional `sourceOrder.devbench` record contains
`real`, `sha256` and `mod` (null for Overwrite). It requires one loose
`SKSE/Plugins/devbench.dll` in the source's active mods or Overwrite.
An unmanaged copy in game Data or multiple candidates prevent a unique
answer. This is a saved-profile lookup. Pass the path and digest in a
VFS pin to check the actual winner after activation.

### Selecting a subset for a disposable SE profile

Use this only when `capabilities.environmentCopiedProfileMods` is
`se-reduction/1`. Obtain the source order above. Pass all three hashes,
`runtime="se"` and `copiedProfileMods` on prepare. Its only fields are
`enabledMods`, `enabledPlugins` and a nonblank `reason` of up to 4096
characters. Each array lists 1 to 256 distinct, exact names. Both lists
describe subsets of the active source. Their order in the request does
not change source priority. Hidden, missing or inactive selections fail.
A missing plugin marker can represent an implicit master only when the
game adapter lists it as primary and it occurs in the source load order.

Bridge edits the order files in the new profile before selecting it. It
preserves unmanaged entries, separators, comments, BOMs and line endings.
The host compares active managed mods by priority and active plugins by
load order with this plan before reporting readiness. Extra active
plugins must belong to the game adapter's primary list. After activation
MO2 may also register inactive plugin rows. An unexpected active plugin,
order change or registration of an unknown plugin blocks preparation.

On prepare and restore, compare `evidence.profile.copiedProfileMods` to
your intent. Its `sourceHashes` identify the donor. The `projectedHashes`
identify the three generated documents before MO2 selects the copy.
During preparation MO2 writes the selected copy's plugin lists in its own
format, including required masters and inactive registrations. The host
checks the result against MO2 and pins those bytes in `evidence.profileOrder`.
A later change still blocks a launch or a save checkpoint.
`enabledMods` and `enabledPlugins` list the requested names in the order
of the source documents. The sibling field `additionalPrimaryPlugins`
lists forced active plugins outside the request using the spelling from
`sourceOrder.primaryPlugins`. MO2 can list a master such as `update.esm`
as `Update.esm` in the live order. This exception applies only to
recognizing primary masters. Supply the exact source names in both
selection arrays. Require the sibling
`activationVerified=true`. In a restored receipt this describes the
last verified selection in the temporary profile. Review any master
dependencies and VFS pins needed by the scenario separately.

### Skyrim plugin list after exit

Skyrim can rewrite the temporary `plugins.txt` with its own two comment
lines and LF line endings. Bridge checks the pinned directory, file
identity and timestamps against the lifetime of a single confirmed game
process. It restores the MO2 header and CRLF line endings only if the
result has the exact pre-launch SHA-256. The check covers every plugin
name, active flag and position. It never updates the source profile.
If the list differs in any other way, retain the files for review.

After a recognized rewrite, the next successful check reports the hash
of the game's file in `evidence.profile.pluginsRewriteSha256`.
`evidence.profileOrder` retains the prepared hashes.

### Copying a verified save pair

Check `capabilities.environmentSaveFixture` for `source-profile-pair/1` only
when a scenario needs this feature. On prepare, supply `saveFixture` with
exactly three strings.

| Field | Meaning |
|---|---|
| `saveStem` | Shared filename without extension, 1 to 250 ASCII letters, digits, underscores or hyphens. Windows device names are invalid. |
| `essSha256` | Expected SHA-256 of `<saveStem>.ess` as 64 hexadecimal digits |
| `skseSha256` | Expected SHA-256 of `<saveStem>.skse` in the same format |

The only source is the selected `sourceProfile`'s local `saves` directory.
Bridge checks the two files and creates independent copies under the new
profile before selection. Each file must be nonempty and at most 2 GiB.
No alternate directory, extra file or link is accepted in place of the pair.
An external fixture directory needs a separate workflow.

Compare `evidence.profile.saveFixture` against the request on prepare,
recheck and restore. Expect the same stem, lowercase hashes,
`sourceVerified=true`, `copyVerified=true` and `localDirectory` equal to the
absolute path of the private `saves` directory. On restore the copy result
describes the last check before removal. The original is checked again.
Only the game-side client can confirm visibility and successful loading.

If either file changes or a new save appears, stop. Inspect the returned
`state`, `recoveryRequired` and operation record even for an HTTP 500.
Keep the files and the lease. A failed operation ID always returns its
original outcome. After the conflict is resolved, recheck the instance,
boot, current profile and lease before requesting restore with a new
operation ID. Never remove a newly created save to clear a failed check.

### Active requirements and original files

For a live activation check, require `environmentRequirements="profile-requirements/1"`.
Send `requiredMods` (exact active managed mod names), `pluginOrder` or both
on prepare. `pluginOrder.active` lists the required subsequence in load
order. An optional `inactive` list requires registered inactive plugins.
A missing plugin cannot prove that assertion. Optional `lastActive` must
match the last requested active plugin and the last active plugin in MO2.
Compare the supplied fields unchanged in `evidence.requirements`, require
`verified=true` and match both SHA-256 values to `evidence.observedOrder`.
These checks run again before dispatch and after every checkpoint.

For `environmentConfigProtection="source-mod-configs/1"`, send
`protectConfigs=true`. Bridge holds the source profile's active mod
configuration files open for reading across launches, including files in
mods omitted from a reduced copy. This covers INI, TOML and JSON except
`meta.ini`. Check `evidence.configProtection` for `verified`, `files`,
`bytes`, `sha256` and `protectionActive`. The last value changes from true
to false on successful return. Keep writable test settings in registered
staging when a plugin needs to rewrite them.

With `environmentOriginalSaves="original-saves/1"`, request
`originalSaves=true`. Compare `evidence.originalSaves` during preparation
and restoration. Require `verified=true`, the same `sha256` and the same
`roots`. Each entry reports `state` (`directory` or `absent`), `files`,
`directories`, `bytes` and `sha256`. The entries cover `source-profile`,
`original-profile` when distinct, `documents-saves` and
`documents-mo2-alias`. These are the two profile save folders and the
game's physical `Saves` and `__MO_Saves` folders in Windows Documents.
An absent folder is never created to satisfy a check. New or changed
files prevent a claim of restoration. Preserve them for review.

When combining `ownedSaves` and `originalSaves=true`, require
`environmentProbeCheck="physical-alias/1"` and
`originalSaves.physicalProbeAbsent=true`. Use
`GET /environment?leaseId=<lease>&checkProbe=1` with the same
`expectedInstance`, `expectedServerBootId` and active `expectedProfile`.
Match the lease, marker and `physicalProbeAbsent=true` for each launch.
This checks the private mapping probe and rules out a physical shadow
while the game is running. The client still checks what the game sees.

### New saves and restarts in the same lease

Require `environmentOwnedSaves="client-save-pairs/2"` for a new run that
can produce saves. Request `ownedSaves` with `mode="devbench-files"` and
`devbenchSha256`. Omit `saveFixture`. The host adds a VFS check for
`SKSE/Plugins/devbench.dll` and retains the verified provider path for the
lease. A conflicting explicit pin, unsupported mapping or missing provider
blocks the scenario. Test game-side mapping support separately for each
runtime before relying on it.

1. Read `evidence.profile.ownedSaves`. On prepare expect an isolated
   `localDirectory`, `pairs=[]`, null `launchOperationId` and
   `checkpointLaunchOperationId`. The host writes one probe before launch.
   Its `mapping` contains the 32-digit lowercase hexadecimal `marker` and
   `nonce`, the SHA-256 of the ASCII nonce and `preparedBeforeLaunch=true`.
   Verify `probeVerified`. The game client must independently confirm that
   the game can read `__MO_Saves/Autotest_Map_<marker>.probe`. Never send
   the expected nonce as the answer to that check.
2. For each permitted `POST /run`, set `callerRunId` to the test profile
   name with the initial `Autotest-` removed. Keep the new launch
   `operationId`. The previous checkpoint remains visible until a newer
   one succeeds. The states `running`, `restoring` and `awaitingCheckpoint`
   with `reason="saveCheckpointPending"` all have `ready=false`. Activity
   in MO2 alone cannot establish that the game ran or exited.
3. Use `GET /environment?saves=<leaseId>&launchOperationId=<operationId>`
   with the full token. This specific read can also run during gameplay.
   Match the instance, boot, profile, lease and latest launch. Require both
   `complete=true` and `probeVerified=true` in the owned save record before
   using its `candidates`. A plain status read during this phase does not
   verify the probe. A bound record with `complete=false`,
   `probeVerified=false`, `reason="incompleteSaveObservation"` and
   `candidates=[]` can occur between the ESS and SKSE writes. Wait and
   retry only the GET within the caller's deadline. Keep checking all
   launch bindings. Never count this response as zero saves or confirm
   it. A persistent failure needs review.
4. Match each new candidate to a save event from this run. A name must
   start with `Autotest_<run>_`, with hyphens in the run ID converted to
   underscores. The rest of the name is required. The full stem allows
   up to 160 ASCII letters, digits, underscores and hyphens. Each candidate
   has `saveStem`, `essSha256`, `skseSha256`, `essBytes` and `skseBytes`.
   Bridge checks headers, sizes, identities and digests twice at least
   150 ms apart. It accepts at most eight pairs, up to 256 MiB per file.
   A ninth pair, a partial write, a replaced file or any unrelated entry
   invalidates the observation. Never truncate the list.
5. After process exit, wait for `awaitingCheckpoint`. Read the candidates
   again and submit the entire confirmed array unchanged as `pairs` to
   `POST /environment/checkpoint`, including all earlier pairs. Send
   `launchOperationId` for the last launch and a **new** `operationId`
   for the checkpoint. An empty array needs a complete, empty observation
   and no unaccounted game events. A successful checkpoint returns
   `prepared` after the profile, saves, deployment and VFS pass again.
   If the reply was lost, read the operation and `GET /environment`.
   Require the same lease, `prepared`, the exact pairs and the matching
   `checkpointLaunchOperationId`. Do not blindly resubmit.
6. Restart only after confirmation. A final restore also requires a
   checkpoint for every dispatched owned-save launch. The client owns
   the run results. Before restoring, copy only confirmed pairs from the
   verified private profile to a dedicated run directory outside MO2,
   the mod, the game and Overwrite. Verify the sizes and SHA-256 values
   of both files at the destination. Persist the client receipt locally.
7. For a nonempty checkpoint, send `saveReceipt` in `POST /environment/restore`
   with exactly `checkpointLaunchOperationId` and the complete `pairs`
   array in checkpoint order. Otherwise omit the field. Never supply a
   destination path. A missing or incorrect receipt preserves the profile.
   Bridge rechecks identities and bytes before removing the private copies.
   It does not store a second archive. The receipt acknowledges the client's
   statement, not an independent inspection of the client's directory.
8. On a lost reply, read the operation and `GET /environment`. Require
   `restored` on the same lease and original profile. Compare `localDirectory`,
   `mapping`, `checkpointLaunchOperationId` and `pairs`. Expect
   `clientReceiptAccepted=true` only for nonempty pairs. The private path is
   historical evidence. Read the client's verified result for later checks.

### Registered resources

With `environmentResources="mo2-environment-resources/1"`, the operator can
create `<MO2>/runtime/MO2ApIBridge/environment-resources.json` outside the installation.
Only register trusted local files. The server accepts an ID and expected
digest over HTTP. It takes the absolute source path from the local registry.
The following example uses placeholder paths and digests.

```json
{
  "schema": "mo2-environment-resources/1",
  "entries": [
    {
      "kind": "vrCalibration",
      "resourceId": "headless-vr",
      "source": "D:/Fixtures/SkyrimPrefs.ini",
      "sha256": "0000000000000000000000000000000000000000000000000000000000000000"
    },
    {
      "kind": "stagedPlugin",
      "resourceId": "sample-test",
      "source": "D:/Fixtures/Sample.dll",
      "destination": "SKSE/Plugins/Sample.dll",
      "sha256": "1111111111111111111111111111111111111111111111111111111111111111"
    }
  ]
}
```

Use UTF-8 JSON up to 256 KiB with up to 256 entries. Each ID begins with
an ASCII letter or digit. The remaining characters can also include
`.`, `_` and `-`. IDs have at most 64 characters, cannot end in a dot
and must be unique ignoring case. Use the exact spelling when requesting
a resource. Use 64 lowercase hexadecimal digits per SHA-256 digest.

Before preparing a lease, call `GET /environment?resources=1` with the full
token. You can include `sourceProfile` in the same query. Check
`resources.state` for `loaded`, `absent` or `invalid`. The inventory shows
the registered IDs, kinds, hashes and any plugin destinations. It omits
source paths. Listing an entry does not verify its bytes. The host checks
selected files during preparation and on recheck. Other scenarios do not
require a registry.

| Capability | Optional prepare input | Scope and evidence |
|---|---|---|
| `environmentVrCalibration="registered-preferences/1"` | `vrCalibration` with `resourceId` and `sourceSha256` | Only `vr-virtual`. Read a registered UTF-8 INI no larger than 1 MiB. Require `bOneTimeCalibrationCompleted=1` and a decimal `fCharacterHeightOffset` under `[VR]`. Existing calibration keys in the donor preferences block this request. |
| `environmentStagedPlugins="registered-overwrite/1"` | Nonempty `stagedPlugins` array with `resourceId`, `sha256` and `destination` per item | Each registered DLL goes to one unoccupied `SKSE/Plugins/<name>.dll` under Overwrite. Each file must be nonempty and at most 256 MiB. The combined VFS limits still apply. |

### DevBench settings

With both `environmentDevBenchConfig="registered-json/1"` and
`environmentStagedPlugins="registered-overwrite/1"`, register a
`stagedPlugin` for exactly `SKSE/Plugins/devbench/config.json`. The source
must be a UTF-8 JSON object up to 1 MiB with unique keys and `alwaysActive`
set to true. Send the same three fields over HTTP as for a DLL.

Register a separate copy even if the desired file already wins. DevBench
can rewrite its settings on startup. For an occupied Overwrite destination,
add `beforeSha256` to the **local registry entry** with the original SHA-256.
It may equal the source hash. Preserve every setting except `alwaysActive`.
Omit this field only for an empty destination. Swaps require one volume.

Bridge retains the original by handle as `devbench-config.original` beside
the registry. Check `beforeSha256` on both receipts. On return, `removed`
refers to the staged copy. Require `vfsRestored` as well.

After the tracked loader and game exit, Bridge rechecks the staged file.
It accepts an in-place rewrite only within the observed lifetime of a
single game child. The JSON must preserve every value. It may add missing
defaults `disableVanityCamera=true`, `allowMemoryWrites=false`,
`autoDismissMenus=[]` and `allowedOrigins=[]`. Bridge records the observed
`devBenchRewriteSha256` in the item, reinstates the registered bytes and
checks them before a checkpoint or another launch. On an unrecognized
edit or replacement, preserve both files for recovery. After a host crash,
stop automated runs and check the retained digest against the registration
before restoring the original with MO2 closed.

### Resource receipts

For calibration compare `evidence.profile.vrCalibration` with the request.
`heightOffset` is a string retaining the source precision. The parser
accepts an optional sign, one to three integral digits and an optional
fraction of one to eight digits. Check `sourceVerified` and
`preferencesVerified`. The fields `beforePresent`, `beforeSha256` and
`preparedSha256` describe the donor preferences and final private copy
before profile selection. An absent input uses the digest of empty bytes.

For test plugins inspect `evidence.stagedPlugins`. Before launch, require
`sourceVerified`, `copyVerified` and `vfsVerified` on every requested row.
On restore, require `removed` and `vfsRestored` on every row. The host
compares the original VFS observations after switching back. It leaves
foreign files and replacements intact, including replacements with the
same bytes.

### Capture and virtual controller preferences

* With `environmentScreenshots="profile-counter/1"`, request
  `screenshots={"mode":"native"}` only for capture into the client's
  private output directory with cleanup enabled. Bridge writes the
  disposable `[Display]` counter and requires the default screenshot
  base name. It holds read handles denying writes and deletion of
  existing BMP, PNG, JPG, JPEG and DDS files in the game root and its
  `Screenshots` subdirectory. Check `evidence.profile.screenshots` for
  `initialIndex`, `protectedFiles`, `originalsVerified=true`,
  `preferencesVerified=true` and `defaultBaseNameVerified=true`.
  `protectionActive` stays true across restarts and turns false after
  restoration. Bridge never claims a new image in a shared directory.
  The capture client must verify the frame, artifact and destination.
* With `environmentActivationHand="virtual-vr-wands/1"`, an explicit
  `activationHandStartupFixture=true` applies only to `vr-virtual`. Omit
  the field for other tests. It sets `bActivateWithBothWands=1` under
  `[VRInput]` in the copy of `skyrim.ini` and `skyrimprefs.ini`.
  Check `evidence.profile.activationHandStartupFixture` for
  `setting="bActivateWithBothWands:VRInput"`, `value=true`,
  `sourceVerified=true` and `preferencesVerified=true`. The two
  `files` entries in that order give `name`, `sourcePresent`,
  `sourceSha256` and `preparedSha256`. Missing originals use the empty
  digest convention above. The receipt confirms settings only. Actual
  controller input requires a separate in-game observation.

### Native installation evidence

Use `/fomod/plan` to re-evaluate choices on the active profile. Review the
actual mappings before installation. Missing and unknown dependencies have
different meanings. In particular a plugin omitted from the active list may
be visible to a FOMOD installer configured to search disabled mods.

`extractedMembers` counts new archive members read into temporary storage
by Bridge for evidence. It excludes MO2's actual installation. Repeated calls
may reuse verified source hashes. The service still checks the archive identity
and reads the installed payload again on verification. A zero count says
nothing about whether MO2 extracted the selected files into the new mod.
A matching payload can have `verified=false` when original download IDs
are unknown. Preserve partial receipts and investigate before retrying.

### Update checks

The native `GET /updates` requires full access. It uses the official Nexus
file list over HTTPS. MO2 2.5.2's public list callback leaves out timestamps
required for a decision. For eligible pages only, the client uses the same
local Nexus integration as MO2. Neither a remote URL nor an API key is an
HTTP input. Redirects are disabled. An explicit unsupported host or account
setting stops the request. Without a positive Nexus ID there is no remote
request.

The local snapshot includes other installations from each requested game and
mod ID. Several archives with the same file ID can coexist in Downloads.
If the directory or relevant metadata cannot be read, check
`downloadsReadComplete` and `downloadReadIssues`. Incomplete evidence cannot
authorize a version decision. The daily reserve applies to new requests.
A reply already obtained is reusable within the same check, including the
last allowed reply. Later checks re-read current inputs.

### Background installation

For an explicit file selection, use `/install/preview`, `/install` and
`/install/verify`. Use only new targets. Do not repeat a partial install.
On MO2 2.5.2 check `profileArchiveListPresent` in the target or preview
response before a focus-sensitive task. If the value is not true, MO2 may
open a Windows Shell status window when it first saves the profile's archive
list. Bridge does not populate missing files in the user's profile.

The console archiver and Research worker run without a console window.
The native companion suppresses only its matching extraction progress and
the host's installation success notice. See `native.progressWindowSuppressed`,
`native.successNoticeSuppressed` and `native.activationGuard` in the receipt.
Qt may log a rejected activation request. Interactive questions, errors,
third-party plugins and arbitrary programs started through `/run` can still
open windows. Do not hide them or assume a default answer.

The preview can reuse a matching archive manifest. `extractedMembers`
counts the members read by the inspection step. It does not measure MO2's
actual installation. Verification independently compares the current
inventory, file hashes, source identity, .meta and live Downloads row.
A missing source ID can leave these bytes correct and `verified=false`.
A stale Downloads row can require a refresh. MO2 can recycle orphan .meta
files during that refresh. Bridge declines to trigger it if such a file
is present. Investigate the source before requesting another operation.
