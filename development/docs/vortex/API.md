# Vortex Bridge 3.1.0

## Inspect a profile

An extension running in the Vortex 2.9.1 renderer can request an observation.
The bundled action on the Mods toolbar uses the same code. There is no listener,
remote connection, access token or game launcher.

```js
const accepted = api.events.emit('vortex-bridge-inspect', (error, result) => {
    if (error) return onFailure(error.message);
    const {file, report} = result;
    if (report.schema !== 'vortex-bridge/report/1' || !report.managerRechecked)
        return onFailure('Unconfirmed profile');
    showSummary(file, report.game, report.profile, report.counts);
});
if (!accepted) onFailure('Vortex Bridge is unavailable');
```

Use your own UI callbacks and bound your wait. The inspection accepts no path,
profile override, activation change or deployment command. Only one inspection
runs at a time. A changed profile, activity, corrupt manifest, unstable file
tree or failed worker causes an error. An older saved report might still exist.

The extension checks the selected fields and manifests before and after the
worker, then replaces `VortexBridge/latest.json` in this instance's user data.
The UTF-8 JSON observation is a snapshot. Later changes require another scan.

## Read a saved report

Run from the extracted extension folder in PowerShell.

```powershell
$report = Join-Path $env:APPDATA 'Vortex\VortexBridge\latest.json'
& .\bin\vortex-bridge.exe --view $report
& .\bin\vortex-bridge.exe --file $report 'Data/meshes/example.nif' | ConvertFrom-Json
```

Use the path returned by the event for a custom user data directory.
Opening the executable with no arguments shows a file picker. `--file` accepts
a relative path under `Data/` or `Root/`. The default is `Data/`. Matching
ignores case and accepts either slash. Ambiguous and invalid paths fail.
The `vortex-bridge/file/1` response includes `source=saved-report`, the
instance, game, profile, capture time, deployment flags, `found` and `file`.
A missing row means only that the snapshot lacks this path. The CLI does
not look up a live file. Exit codes are 0 for success, 1 for an error and
2 for invalid arguments. JSON goes to standard output and errors to stderr.

## Report contract

| Field | Meaning |
| --- | --- |
| `schema` | `vortex-bridge/report/1` |
| `instance`, `game`, `profile`, `profileName`, `hostVersion` | Vortex identity, `skyrimse` or `skyrimvr`, stable profile ID, display name and reported host version |
| `capturedAt`, `managerRechecked` | UTC completion time and evidence that the host repeated the capture |
| `method`, `pending` | Selected deployment method and whether Vortex needs another deployment. Null means unknown. |
| `deploymentComplete` | No reported inventory, manifest, order or source gaps in this scope. This grants no launch permission. |
| `mods` | Installed IDs, installation folders, names, types, enablement, resolved explicit before/after rules and excluded paths |
| `plugins`, `pluginOrder` | Observed plugin state and positions, followed by the order used for analysis. The latter includes implicit game masters. |
| `issues`, `counts` | Overall gaps and counts grouped by file status |
| `files` | Physical files, declared paths and possible staged sources including disabled mods |
| `research` | Shared analysis with `observed`, `findings` and severity `counts` |
| `recommendations` | Suggested checks indexed by finding rule |
| `source`, `liveVerified`, `archiveBasis` | `physical`, `false`, `game-defaults-and-plugin-stems`. No claim about runtime loading. |

Each file row has a path, status, optional verified mod ID in `winner`,
manifest source folder and mod ID, a rule prediction and source evidence.
`sha256` describes the observed deployed bytes for a managed or contested
file. A staged source includes its hash, enablement, exclusion flag,
`sameFile` and `sameContent`. Unmanaged files without candidates may lack a
digest. `prediction.state` is `none`, `single`, `ordered`, `ambiguous`,
`cycle` or `unresolved`. Only a single eligible mod or one ordered after all
competitors can receive a predicted winner. Prediction and observation are
independent. A missing prediction does not erase a confirmed physical link.

| File status | Meaning |
| --- | --- |
| `verified` | Bound hard-link manifest, eligible source, matching NTFS identity, time and bytes with no deployment pending or rule contradiction |
| `inactive`, `unmanaged` | Only inactive candidates without deployment, or a physical file without an eligible managed claim |
| `undeclared`, `missing`, `missingSource` | Missing manifest row, deployed file or source file respectively |
| `unboundManifest`, `ambiguousManifest`, `unknownSource` | Inconsistent identity, more than one claim or unrecognized owner |
| `inactiveSource`, `pending` | Disabled or excluded owner, or deployment awaiting confirmation |
| `modified`, `detached`, `timestampChanged` | Different current bytes, equal separate file or a changed timestamp at the manifest's precision |
| `ruleMismatch`, `ruleCycle` | Manifest conflicts with the explicit rule order or its cycle |
| `merged`, `redirected`, `unsupportedMethod` | The link check cannot establish one provider for this output |

## Worker boundary

`--inspect` is an internal local pipe for the bundled extension. Supply one
trusted `vortex-bridge/input/1` object through standard input and close it.
The worker reads local paths from that object. Do not accept inputs from
other users or remote requests. The returned report has `managerRechecked=false`
until the extension validates it. It cannot replace a host observation.
The worker bounds inventory and output separately at 128 MiB. It visits up
to a million entries per pass and checks a five-minute deadline during file
work. The host cancels its own worker after six minutes. No partial result
is substituted after a timeout.
