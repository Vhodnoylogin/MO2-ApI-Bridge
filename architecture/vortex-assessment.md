# Vortex integration assessment

**Scope** — 31 December 2026. Review for BR-102 and BR-103 before deciding
whether to build a separate Vortex product. No Vortex executable, extension,
API dependency or other third-party code has been added to the MO2 archives.

## Recommendation

Start with a read-only adapter in Vortex if the owner commissions a working
integration. Use the host extension API to obtain a consistent inventory.
An independent C++ process can check the physical evidence and run the same
analysis as Research. Keep this pairing in its own distribution. A file-only
reader can consume a dated export while Vortex is closed. It cannot establish
current readiness, a live profile or permission to change the deployment.

For example, consider a user asking which mod supplies a mesh. The active
profile names enabled mods. A rule can predict the winner. The last deployment
can still refer to a different mod. An external edit can change the bytes
again. A useful answer identifies all four observations and indicates which
ones agree. The pre-existing MO2 projection assumes an ordered list of layers.
It would lose information if fed an arbitrary sort of Vortex rules.

## Evidence and versions

The local Windows distribution identifies itself as Vortex **2.9.1**.
The SHA-256 of `Vortex.exe` was
`d93fbf17b44afd6b9ae721b95deb7372e0cab59e19d60f7f64d7b41d3251adbe`.
For `resources/app.asar` it was
`ec3a29d58ea65a1ca84e456742c894a19efe96920a6710063d221d451a26d59a`.
These identify the inspected build. They carry no claim about later versions.

- [Vortex v2.9.1](https://github.com/Nexus-Mods/Vortex/tree/v2.9.1)
  includes the implementation. Its [license](https://github.com/Nexus-Mods/Vortex/blob/v2.9.1/LICENSE.md)
  identifies GNU GPL v3. The [API package](https://github.com/Nexus-Mods/Vortex/blob/v2.9.1/packages/vortex-api/package.json)
  identifies `@nexusmods/vortex-api` 1.0.0, GPL-3.0-only.
  Use the [event reference for this tag](https://github.com/Nexus-Mods/Vortex/blob/v2.9.1/packages/vortex-api/docs/EVENTS.md).
- [vortex-games](https://github.com/Nexus-Mods/vortex-games) describes the
  division between game discovery and cross-game features.
  Its [license](https://github.com/Nexus-Mods/vortex-games/blob/master/LICENSE.md)
  is GPL v3. The table records individual versions from local
  `resources/app.asar.unpacked/bundledPlugins/*/info.json` among 122
  directories. No separate license field appeared in the listed manifests.
  The repository license alone cannot identify every bundled module's terms.
  Use the installed host. Do not redistribute these files in Bridge.
- For the internal module names below, inspect the application's
  `renderer.js.map` entries under `src/extensions`, and `main.cjs.map`
  entries for command-line and state initialization. These implementation
  details locate the evidence. Private store layouts can change and should
  stay behind version-specific checks.

## What already exists

| Host support and version | How it can help | What the adapter must still establish |
| --- | --- | --- |
| `game-skyrimse` 1.0.7, `game-skyrimvr` 1.0.4 | Resolve the managed game and tools, including the different Skyrim and SKSE executables | Bind the chosen discovery path to the instance. Inspect actual runtime version. An SE game identifier alone cannot distinguish runtime releases. |
| `game-skyrim` 1.0.1, `game-fallout3` 1.0.4, `game-falloutnv` 1.2.0, `game-fallout4` 1.0.8, `game-oblivion` 1.0.4, `game-starfield` 0.1.0 | Reuse game registration and path resolution | Require per-game format support before running content checks. |
| `profile_management`, `local-gamesettings` 0.1.5, `gamebryo-savegame-management` 0.2.1 | Selectors expose profile ID, game and enabled mods. The host manages profile-specific settings and saves. | Observe active and pending selections. Verify where settings and saves are actually mapped. Never import a personal profile for a smoke test. |
| `gamebryo_plugin_management`, integrated LOOT | Obtain plugin enablement, deployment and order. Observe sorting state. | Compare persisted order and primary masters separately. Do not sort a user's profile as an inspection step. |
| `installer_fomod_ipc`, `installer_fomod_native`, `installer_fomod_shared`, `script-extender-installer` 1.1.14 | Keep installer interaction and mod-type destinations with Vortex. | An install event alone does not prove the selected components, active profile or successful deployment. |
| `mod-dependency-manager` 0.3.0, `new-file-monitor` 0.1.0, `mod_management/util/activationStore` | Capture conflict rules, external changes and the last deployment manifest. | Keep unresolved rules, file overrides and merges distinct. Check instance ID, target and bytes of each winning file. |
| `hardlink_activator`, `move_activator`, `symlink_activator`, `null_activator` | Ask the selected method how files are deployed per destination. | A hard link can have two names and one file identity. Treat redirects, moved sources, no deployment, unmanaged files and stale manifests separately. |
| `gamebryo-archive-support` 0.1.0, `fnis-integration` 0.1.0 | Discover host archive and generator support. | Preserve analysis of archive members, generated resources and their original inputs. A generator registration does not prove its output is current. |
| `mod-report` 0.0.7, `mo-import` 0.0.2 | Compare report contents and migration assumptions. | No live dual-manager synchronization or import of a working MO2 setup is required. |

## Existing automation and reporting

- [vortex-mcp](https://github.com/alandtse/vortex-mcp) is the strongest
  alternative to writing an agent-facing controller. The reviewed package
  declares 1.2.0 and GPL-3.0-only. Its documented tools cover profiles,
  enabled mods, downloads, plugin details, load order, rules, loose conflicts,
  missing deployments and orphans. It also offers operations such as profile
  changes and deployment. Evaluate the read tools first against the same
  inventory. A deployment request alone cannot stand in for a verified
  recovery receipt. The project documents a shared permission boundary for
  writes. Do not pass full control credentials to a reporting worker.
  No MCP extension was installed for this survey.
- [VEMO 0.0.4](https://www.nexusmods.com/skyrimspecialedition/mods/172076)
  is a standalone TXT and CSV exporter. Use its reconstructed order as an
  independent comparison. A static export is insufficient evidence of
  subsequent profile changes. Its Nexus permissions include restrictions
  on asset use in sold files. No VEMO files are bundled or required.
- [Mod List Exporter for Vortex 1](https://www.nexusmods.com/skyrimspecialedition/mods/180303)
  reports installed, active mods for the selected profile, including load
  order where applicable. An active-only CSV omits disabled alternatives
  and hashes of deployed files. Its author requires permission for modification
  and restricts redistribution. Keep it an optional manual comparison.
- The Skyrim Autotest prototype at `2bfbf4a6d67bc6e11f0c9b47575a199a6abed967`
  already defines `skyrim-autotest/vortex-inspection/1`.
  `development/plugins/vortex/src/main/inspect.js` checks the active instance,
  profile, enabled mods, explicit plugin order, pending work and deployment
  method. It reads `getModPaths` and `getManifest` for each mod type, hashes
  selected files and rereads the manifest and state. It rejects unresolved
  redirects and merges. `development/common/src/main/skyrim_autotest/vortex_inspect.py`
  verifies exported evidence. Reuse the schema and contract tests with that
  project, avoid a second implementation in Autotest. The prototype has
  no general proof of unmanaged files, profile isolation or automatic rollback.

These are source, manifest and documentation observations. No external
extension's reported capabilities have been certified against this machine.
Review distribution and license terms again if importing any component.

## Which form to ship

| Option | Useful coverage | Missing evidence or cost |
| --- | --- | --- |
| Standalone C++ reader | Recheck explicitly supplied inventories and file bytes, inspect archives offline | Cannot tell whether the running manager still agrees with an export. Direct state database writes are excluded. |
| Existing MCP extension alone | Broad control and inspection with low integration effort | Need to test evidence completeness, version changes, credential scope and recovery. No assumption of a transaction spanning deployment and teardown. |
| Custom Vortex extension alone | In-process selectors, mod types, notifications and native manager UI | Long scans compete with the UI and would duplicate shared analysis. |
| Small extension plus independent C++ worker | Host knows the active state. Worker handles expensive analysis. Clear boundaries for testing and distribution. | Two versioned components to bind and test. Prefer an existing read adapter if it passes the same checks. |

An optional Vortex package should have its own identity, installation guide
and capability list. It should work without either MO2 or its plugin binaries.
Share C++ code for normalized evidence, safe local reads, fingerprints, BSA
and mesh analysis, plugin records, diagnostics and paged results. Keep MO2's
Qt and UIBase bindings, USVFS, modlist projection, Root Builder lifecycle
and guarded window close on the MO2 side. The Vortex adapter owns selectors,
rules, mod types, activation methods, deployment and purge events. It must
not apply MO2 priorities or claim MO2 VFS verification.

## First integration experiment

1. Use a new private instance. Prevent NXM registration. Do not borrow a
   real manager session or act on a discovered personal installation. Select
   a private game directory only after separately verifying its isolation.
2. Capture the instance, profile ID, game, deployment method, mod destinations,
   enabled and disabled suppliers, conflict rules, explicit plugin order,
   installation identities and outstanding activity. Use the host's
   `profile-will-change`, `profile-did-change`, `will-deploy`, `did-deploy`,
   `will-purge`, `did-purge` and `did-install-mod` events to invalidate stale
   results. An event may be missed. Check the state again after reading.
3. Wait for `await-activation` within a deadline. For each mod type compare
   staging, the activation manifest, physical files and external changes.
   Record path, source, method and stable identity, calculate digests and
   repeat the identity check. Reject changed inputs. Report file-level
   gaps for missing, modified, redirected, merged or ambiguous evidence.
   Keep unmanaged files visible.
4. Check a collision, a file-specific override, a disabled alternative,
   an external edit, a pending deployment and a profile switch mid-read.
   Compare with Vortex and the Autotest export. Start with a read-only
   snapshot. A trial passes only if every declared winner has evidence
   and every unknown stays explicit.
5. Consider write operations only after proving exclusive ownership,
   rollback of a private deployment, cancellation, recovery across a
   restart and preservation of unrelated files and settings. No game
   launch or automatic purge is part of this assessment.

## Reopen the isolated test store

The [Windows fixture builder](../development/src/test/check_vortex_state.py)
uses the installed program in its command-line settings mode. Source evidence
in the local 2.9.1 main bundle is `main.ts` (private Electron paths),
`cli.ts` (arguments), `Application.ts` (startup and get/set handlers) and
`logging.ts`. The Windows build owns the private store format. The test
never opens its database directly.

From the repository root in a 64-bit Python 3.11+ environment, supply
an existing physical workspace parent and a new child directory. Example
for PowerShell, where the variables point at the installed Vortex directory,
the desired private child directory, and two existing game roots to observe.

```powershell
$probe = 'development/src/test/check_vortex_state.py'
$paths = @($application, $privateInstance, '--observe-game', $se, '--observe-game', $vr)
python -I -B -X utf8 $probe create @paths
if ($LASTEXITCODE) { throw 'Check the failed initialization before reuse' }
python -I -B -X utf8 $probe verify @paths
```

Use `verify` alone on subsequent checks. It refuses an unrecognized
folder, a different build, linked files or another running Vortex. The
fixture uses Vortex's test-mode paths and `--user-data` for the child
process only. Test mode suppresses the normal single-instance lock, which
is why the process check is necessary. The disposable root holds its
state and logs in `state`, downloads in `downloads`, and staging in
`staging/skyrimse` and `staging/skyrimvr`. Association with NXM is off,
the update channel is `none`, and no personal games are selected.

On 2026-12-31 the initial attempt to set several quoted paths in one
invocation exited before writing the private state. Separate calls and a
combined readback worked. Creation and an independent verification each
confirmed five settings, unchanged NXM handler values and 16,626 filesystem
observations. The check compares the personal state database, profile and
settings files by hash, and checks saves and game trees by names, file IDs,
sizes and timestamps. It does not establish game deployment isolation for
a future GUI session. No Vortex UI, deployment, game, extension installation
or changes to personal settings were requested by this probe. Do not
start the normal Vortex UI under the assumption that a private settings
store also isolates the Windows Documents folder or the real game root.
