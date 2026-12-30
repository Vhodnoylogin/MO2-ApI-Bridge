# MO2 Bridge Research 2.7.0

[Русский](README.ru.md) · [API reference](../../src/main/plugin_mo2aibridge/API.md#optional-research-extension)

Research adds six read-only modes to MO2 ApI Bridge on Windows x64. An agent can
investigate every saved profile of a Skyrim SE or VR instance without switching
profiles or starting the game. You can check the active profile directly in MO2.

## Install and connect

Research requires a separate installation of **CPython 3.11 or newer for Windows x64**.
Get the **Windows installer (64-bit)** from [python.org](https://www.python.org/downloads/windows/).
Use the standard installation with its standard library. No pip packages are needed.
The main Bridge plugin works with MO2's own Python support.

1. Close MO2. Install `mo2aibridge-2.7.0.7z` and then
   `mo2aibridge-research-2.7.0-windows-x64.7z` in the same MO2 `plugins` directory.
   Verify `mo2aibridge/research/manifest.json`. For an update, replace the entire
   `research` folder to remove the old interpreter. Keep the parent plugin's configuration.
2. Start MO2 and enable Bridge. No extra service or port is required.
   To remove it, close MO2 and remove the `research` folder. The base plugin still works.
3. Use the loopback port shown in Bridge. Send the current token in `X-Token`.
   For read-only access set `"researchAccess":true` in `mo2aibridge-config.json`
   before starting Bridge. Give the client only the value of `research-mo2aibridge-token.txt`
   or the corresponding port-specific file, including the `research-` prefix.
   Keep tokens out of logs and chat. The regular token also permits changes and launches.
4. Check `GET /session` for the expected `profilesPath` and
   `capabilities.research.available:true`. Check `modes` and `protocolVersion:2`
   **inside** `capabilities.research`. Read `GET /help` for all request fields.

### If Bridge cannot find Python

Check `capabilities.research.reason`. For `pythonUnavailable`, restart Bridge after installing
Python. Bridge checks Windows CPython registrations and standard installation folders.
For a custom location, set `"researchPython": "D:/Apps/Python312/python.exe"` in
`mo2aibridge-config.json` using the actual full path to your installation, then restart
Bridge. An invalid override disables automatic selection. Clear the setting to restore it.
The selected version appears in `capabilities.research.pythonVersion`. The worker runs
in a separate process with user packages and startup scripts disabled.

## Analyze the active profile in MO2

With Bridge running, choose **Research — Analyze Profile** from the MO2 tools menu.
The window starts a background compatibility check of the active profile's saved files.
Keep the profile and its files unchanged until it finishes. Closing the window during
analysis cancels its own job. Another request already running in Bridge stays untouched.

Check input coverage first. Filter the table by category or search the reported values
by file, rule, FormID, class, path or provider. The counter shows matches and total rows.
The evidence column helps distinguish entries with the same file and rule.
Select a finding to read its evidence and rule-based recommendation. **Copy JSON** copies
the full report, which can contain local paths. Nothing is exported automatically.
An agent can read the same job using the displayed ID and the API while Bridge retains it.
The analyzer runs locally without a language model. Risks and review items need interpretation.

### Trace a ParallaxGen model

Select a finding such as `pg_original_changed` or `pg_original_unresolved`, then choose a
model in the list above its details. Search for a path, mod, archive or eight-digit CRC32
to narrow the list. The input is the predicted provider with the inspected PG output layer
excluded. The current winner includes that layer. Another copy appears only when its
Data-relative path and CRC32 match the original recorded in `ParallaxGen_Diff.json`.
Check the label beside each copy. A disabled mod can explain a missing input without
being part of the active profile. These matches do not prove which copy the generator
used. Check the intended setup before changing mods or priorities.

## Check a build via the API

Send `POST /research/start` with a JSON body. This checks every saved profile of the connected instance.

```json
{"mode":"compatibility"}
```

To check just one, add `"profile":"Default"` with the exact profile name. For another
instance, connect to that instance's Bridge. Keep the manager idle while reading.

1. Keep the returned `id`. Poll `GET /research/status?id=<id>&select=summary`
   every few seconds until `terminal:true`. The job can run for up to 30 minutes.
2. On `state:"done"` read `summary.readComplete` and `summary.profiles`.
   Each entry has `profile` and `counts`. Zero counts may be omitted.
   Check `error`, `risk`, `review` and `gap` even when reading completed.
3. Request `GET /research/status?id=<id>&select=/profiles/0/findings&offset=0&limit=25`.
   Add `&level=risk&q=example.esp` to filter before paging. `sourceIndices` gives
   original row numbers for follow-up requests. The search covers only reported
   values. Active light plugin overflow findings include up to 256 FormIDs each.
   Use `total` to page through the first profile. Change the zero-based index for
   another profile. Use `select=/recommendations` to look up advice by `rule`.
   Omit `select` for the entire `skyrim-autotest/compatibility/1` report in `result`.
4. To stop a job send `POST /research/cancel` with `{"id":"<id>"}`. Wait for a terminal
   state. `failed` includes an error message. `timedOut` and `cancelled` have no report.
   If the profile, files or session changed, wait for stable inputs and start a fresh job.

The Research analyzer reads plugins, dependencies, records, resources,
script bindings, DLL metadata, BSA candidates, supported installer data and generator
outputs. Check `/projectionIssues` and per-profile `observed` data for coverage.
Archive order is inferred. The report has `source:"saved"` and `liveVerified:false`.
A complete static read cannot establish that a game will run correctly.

## Other modes

Use the same start, status and cancel requests for all modes.

| Body | Result |
|---|---|
| `{"mode":"saved"}` | Order files, hashes and plugin states for all profiles. Optional `profile` selects one. |
| `{"mode":"project","view":"vfs","paths":["Data/Skyrim.esm"]}` | Predicted loose file providers. The default `physical` view also accepts `Root/...`. |
| `{"mode":"generators"}` | One profile's BodySlide, Pandora and ParallaxGen evidence. Defaults to the active profile. |
| `{"mode":"downloads"}` | Compare the shared Downloads state with installed mod folders and saved profile activation. Add `"archives":["Example.7z"]` to hash specific files. |
| `{"mode":"observe","paths":["Skyrim.esm"]}` | Active profile snapshot, activation differences and live VFS observations. Use `pins` instead of `paths` for verification. |

Only a completed `saved` job can supply `savedId` to another mode. The saved profile set
and input files are checked again. Bridge keeps the last three jobs in memory per server
session. One job runs at a time. Every mode except `compatibility` times out after 120 seconds.
For large builds, choose one profile and read results in pages. Do not share reports
without reviewing local paths, file data and comments.

The manifest records file hashes, the Python requirement and the revision of the three
shared readers for profiles, VFS and PEX. See `LICENSE` for redistribution terms.
