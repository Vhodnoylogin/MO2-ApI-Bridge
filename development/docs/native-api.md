## Native host and managed test environments

The full-token `GET /api` reports the C++ virtual methods in the UIBase headers
used for this build. A missing live interface has an empty list. This identifies
the native surface of the loaded adapter. Use the routes and capabilities in
`/session` to decide which HTTP calls the current server accepts.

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
| GET /environment | R | sourceProfile? | live state, profile, lease and evidence for this server boot, optionally the saved source order |
| POST /environment/prepare | W! | bound request, sourceProfile, testProfile, runtime, vfsPins?, orderSha256?, copiedProfileMods?, saveFixture? | create a disposable profile and verify the requested environment |
| POST /environment/restore | W! | bound request | return to the original profile and remove only the verified temporary copy |

Use these routes only when `capabilities.environment` is `mo2-environment/1`
and `environmentScope` is `profile-vfs-deployment/1`. Hold exclusive permission
to use this instance. A lease identifies work within a single server boot.
It cannot replace permission, a queue reservation or a durable recovery record.

1. Resolve the instance, current boot and active profile as above. Check the
   environment for `idle` or a completed `restored` state. Do not take over another lease.
2. Save a fresh random `leaseId` of 32 lowercase hexadecimal digits before the
   first request. Both environment writes require this value, `expectedInstance`,
   `expectedServerBootId`, the *currently active* `expectedProfile`, a distinct
   `operationId` per change and the [acknowledgement](#irreversible-operations).
   Keep the same lease for prepare, each authorized launch and restore.
   If a reply is lost, look up the operation and read back the environment.
   Do not repeat a launch or create a second test profile to resolve uncertainty.
3. Prepare with an existing `sourceProfile`, an unused `testProfile` of the form
   `Autotest-YYYYMMDD-HHMMSS-xxxxxx` (six lowercase hex digits), and `runtime`
   equal to `se`, `vr-hardware` or `vr-virtual`. The source and originally
   selected profile may differ. The temporary copy has local settings and
   local saves. Its `saves` directory starts empty unless you explicitly request
   the pair described below. Unsupported options are refused.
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
   zero `evidence.vfs.mismatches`. Inspect `checked` and `items`. Only the
   specified paths and mandatory runtime checks were verified. Preparation
   starts no game. Any separately authorized launch must use the registered
   `SKSE` entry, a fresh operation, this lease and current session bindings,
   with no extra arguments or working directory. The server rechecks readiness.
6. Wait for all owned processes to exit. Where deployment has to be returned,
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
`enabledMods` and `enabledPlugins` list the requested names in the order
of the source documents. The sibling field `additionalPrimaryPlugins`
lists forced active plugins outside the request. Require the sibling
`activationVerified=true`. In a restored receipt this describes the
last verified selection in the temporary profile. Review any master
dependencies and VFS pins needed by the scenario separately.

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
