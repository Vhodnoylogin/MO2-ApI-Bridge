# MO2 ApI Bridge

[Русский](README.ru.md) · [HTTP API reference](../../src/main/plugin_mo2aibridge/API.md) · [AI agent guide](../../src/main/plugin_mo2aibridge/AGENTS.md)

A Windows plugin that connects local scripts and AI agents to Mod Organizer 2. Enable Python plugin support in MO2. The target manager version is 2.5.2.

## Install

Copy the `mo2aibridge` folder into `<MO2>\plugins\` and restart MO2. It appears under
**Settings → Plugins → Tool → MO2 ApI Bridge** and in the tools menu.

**Optional Research extension.** Install [CPython 3.11 or newer for Windows x64](https://www.python.org/downloads/windows/)
using the Windows installer (64-bit). Bridge itself uses MO2’s existing Python support.
With MO2 closed, extract the matching Windows x64
Research archive to the same `plugins` folder. Check for `mo2aibridge\research\manifest.json`.
Replace only that subfolder when updating the extension. After restarting, an agent can
discover Research in the session capabilities and request static compatibility analysis through Bridge.
To check the active profile yourself, choose **Research — Analyze Profile** in the MO2 tools menu.
See the included `research/README.md`.
When upgrading from a bundle that included Python, update both files and replace
the entire `mo2aibridge\research` subfolder. If automatic detection fails, set
`researchPython` in `mo2aibridge-config.json` to the full path to your installed
`python.exe` and restart Bridge. No pip packages are required.

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | on | start the bridge together with MO2 |
| `port` | 8930 | port on `127.0.0.1` |
| `language` | `auto` | message language: `auto`, `ru`, `en` |

Use the tools menu to inspect the address and status, start the bridge manually or stop it. Changes to `enabled` take effect when MO2 restarts.

Enable the bundled **MO2 ApI Bridge Native Installer** in the same instance. Archive processing requires **7-Zip**. If it is outside the standard directories and `PATH`, add the path of `7z.exe` to the `sevenZip` array.

## Settings

The port and the language are set in MO2's plugin settings dialog. Everything else — main-thread
timeouts per kind of work, list lengths in replies, where to look for `7z.exe`, Nexus domains per
game name — lives in `mo2aibridge-config.json` next to the plugin. The file is created on first
start from the built-in defaults; whatever it lacks falls back to the defaults, so an old file
survives new keys. A broken file does not bring the bridge down: the reason is logged and the
defaults are used.

The defaults contain no machine-specific paths: the `7z.exe` candidates are assembled from the
`ProgramFiles` and `ProgramFiles(x86)` environment variables and complemented by a `PATH` search.

## Connection and logs

The server listens on `127.0.0.1` and creates `mo2aibridge-token.txt` in the plugin directory on startup. If the port is busy, it tries the next available ports. A fallback port appears in the filename, for example `mo2aibridge-token-8931.txt`.

Share the token only with trusted clients. It grants control over the mod setup and access to registered programs. Each server start creates a new token. Normal shutdown removes the token file. Check `mo2aibridge.log` for diagnostics.

For a read-only client, set `"researchAccess": true` in `mo2aibridge-config.json`
and restart the Bridge server. Supply only the separate `research-mo2aibridge-token.txt`
(or the corresponding port-specific file). See [research access](../../src/main/plugin_mo2aibridge/API.md#research-access).

## Translations

Copy `locale/en` to a directory named after the new language code. Translate the JSON string values, keeping keys and placeholders intact. Missing translations fall back to English.

## Package layout

| Area | Modules |
|---|---|
| Integration | `__init__.py`, `plugin.py`, `services.py`, `base.py`, `busy.py` |
| Directory and plugin refresh completion | `refresh.py` |
| Transport | `runtime.py`, `operations.py`, `winapi.py` |
| Native MO2 mod and download lists, translated status labels | `nativelists.py` |
| Live downloads and Launch Queue notifications | `downloadactivity.py`, `downloadchannel.py` |
| State and files | `reading.py`, `inspection.py`, `vfsverify.py`, `peinfo.py` |
| Installation | `archives.py`, `fomod.py`, `install.py`, `installationaudit.py`, `nativeinstall.py`, `provenance.py` |
| MO2 models | `mods.py`, `profiles.py`, `loadorder.py`, `plugingraph.py` |
| Native mod removal, saved choices and archive recovery | `modremoval.py` |
| User interface and processes | `nativeui.py`, `modalui.py`, `launch.py`, `programs.py`, `research_jobs.py`, `research_python.py`, `research_ui.py` |
| Research finding filters | `findingsearch.py` |
| Nexus | `updates.py`, `updatepolicy.py` |
| Settings, languages and logs | `config.py`, `mo2settings.py`, `jsonio.py`, `i18n.py`, `journal.py` |

## License

This plugin is free and open source under the [MIT License](../../../LICENSE).
