# MO2 Bridge Research 2.6.5

[Русский](README.ru.md)

Research adds background profile analysis to the local Bridge API on Windows x64.
Agents can start, inspect and cancel reports. It never launches MO2, a game
or a generator, switches profiles or enables mods.

## Install

1. Close MO2. Extract `mo2aibridge-2.6.5.7z` to `<MO2>\plugins`.
2. Extract `mo2aibridge-research-2.6.5-windows-x64.7z` to the **same directory**.
   Check for `mo2aibridge\research\Research.cmd` beside `manifest.json`.
   The worker includes Python x64 and the required Skyrim Autotest modules.
3. Restart MO2 and enable the main Bridge plugin. Research is discovered by Bridge.
   It has no separate MO2 menu entry, network port or background service.

Use matching versions. Version 2.6.0 cannot host this extension. To update or
uninstall it, close MO2 and replace or remove only `mo2aibridge\research`.
Keep personal exports outside that folder.

## Use from an agent

Use the normal authenticated Bridge connection. For a read-only client, set
`"researchAccess": true` in `mo2aibridge-config.json` and restart the server.
Use its separate research token in `X-Token`. Never paste a token into chat.

1. Check `GET /session` → `capabilities.research.available` and read `GET /help`.
2. Call `POST /research/start` with `{"mode":"saved"}`. Keep the returned `id`.
3. Poll `GET /research/status?id=<id>&select=summary` until `terminal:true`.
   On `done` read `complete`. Use `select=/profiles/0/profile` for one field
   or omit `select` for the full result. On `failed` read `error`.
4. Start another job with `{"mode":"project","savedId":"<id>","view":"vfs","paths":["Data/Skyrim.esm"]}`.
   Compare the active profile with `{"mode":"observe","savedId":"<id>","paths":["Skyrim.esm"]}`.
   To inspect generator inputs use `{"mode":"generators","profile":"Default"}`.
   Read only the findings with `select=/findings&offset=0&limit=20`.
5. Cancel a job with `POST /research/cancel` and `{"id":"<id>"}`.
   The last three jobs are held in memory until the server restarts or replaces them.

The API always uses its own MO2 instance. A new saved report is required after
a change to the order documents. Submit one job at a time. For full field definitions,
target checks and limits read the **Optional Research extension** section of `GET /help`.

## Command line

Open PowerShell in `mo2aibridge\research` and run `.\Research.cmd --help`.
For offline use, the Research archive alone can also be extracted to a tools folder.
A separate Python installation is unnecessary.

## Read profiles without starting MO2

Replace the example values with the directory containing `ModOrganizer.ini`
and an exact profile name. For a global instance, the configuration and
`ModOrganizer.exe` can be in different folders.

```powershell
$instance = 'D:\MO2'
$profile = 'Default'
.\Research.cmd saved --instance $instance
.\Research.cmd project --instance $instance --profile $profile --path 'Data/Skyrim.esm'
.\Research.cmd generators --instance $instance --profile $profile
```

- `saved` reads the order documents for every profile unless you pass `--profile`.
  Inspect the markers, SHA-256 values and missing or unknown states in the result.
- `project` reads the physical layers. Find the requested path in
  `profiles[].selected`. The first provider wins in the projection.
  Use `--view vfs` to predict MO2's loose Data tree. The default physical view
  separates `Root/`. Neither view proves archive membership or deployment of Root files.
- `project` and `generators` skip links and junctions. If `modlist.txt` explicitly
  disables the mod with `-`, look for `redirected` in `alternativeIssues`.
  This sets `alternativesComplete` to `false` and leaves the active check unchanged.
  Links in enabled or unlisted mods, Data and Overwrite still make the check
  incomplete. For a multi-profile projection, read each `profiles[].complete`
  and its two issue lists. The overall check requires all selected profiles to pass.
- Use `--output` with `saved` for a reusable export. Choose a new folder under an
  existing directory outside the MO2 and game trees. This writes `saved.json`
  and prints a short summary. Otherwise JSON goes to standard output.

```powershell
$export = 'D:\Reports\example-snapshot'
.\Research.cmd saved --instance $instance --profile $profile --output $export
```

## Compare with a running Bridge

The CLI needs a running Bridge only for `observe`. In the plugin's
`mo2aibridge-config.json` set `"researchAccess": true`, preserving other settings.
Restart MO2 and select the profile you exported. Check the port in the Bridge tool.
Use the current **research token file** in `plugins\mo2aibridge`. If Bridge selected
another port, use the matching `research-mo2aibridge-token-<port>.txt` file.

```powershell
$port = 8930
$token = 'D:\MO2\plugins\mo2aibridge\research-mo2aibridge-token.txt'
$saved = Join-Path $export 'saved.json'
.\Research.cmd observe --saved $saved --profile $profile --port $port --token-file $token
```

The client calls `127.0.0.1`. It checks the active instance, profile, server
session and change cursor. Leave MO2 idle during the request. On a mismatch
check the profile and port, refresh the export where needed and try again.
Pass the file path only. Never paste a token into a command or hand over the
full token. Anyone who can read the full token may control MO2.

Read `activationDifferences` and `snapshot`. To request file origins, add
`--paths paths.json` with a UTF-8 JSON array such as `["Skyrim.esm","textures/example.dds"]`.
Use paths relative to Data here. For file verification use `--pins pins.json` instead,
with entries containing `path`, absolute `real` and lowercase `sha256`, or
`{"path":"example.nif","absent":true}`. See `files` or `verification` respectively.

## For scripts and agents

| Command | JSON schema | Source |
|---|---|---|
| `saved` without `--output`, or the resulting `saved.json` | `mo2-bridge/saved/1` | `saved` |
| `project` | `mo2-bridge/project/1` | `inferred` |
| `generators` | `mo2-bridge/generators/1` | `physical`, no BSA lookup |
| `observe` | `mo2-bridge/observed/1` | `observed` |

Parse stdout as UTF-8 JSON and keep stderr separate. Exit `0` means the requested
read completed, `1` means partial results, `2` means an input or service error.
Check `complete` and individual statuses. A complete read can contain differences
or unknown states. It cannot certify in-game compatibility. Reports may contain
local paths, profile names and comments. Review them before sharing.

The [source and data contracts](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/blob/main/development/docs/research.md)
cover the Python API for generator evidence. The archive contains a reader subset
of Skyrim Autotest. Full compatibility analysis is a separate Autotest feature.
See `manifest.json` for file hashes and component versions. The included MIT
`LICENSE` covers both projects. The embedded Python notices are in `python/LICENSE.txt`.
