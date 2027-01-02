# Vortex Bridge 3.1.0

[Русский](README.ru.md) · [Agent guide](AGENTS.md) · [Report and CLI](API.md) · [Notices](NOTICE.md)

Find out which mod currently supplies a file, which other mods contain it
and whether Vortex's last deployment still matches the files on disk.
Research checks plugin dependencies, records, scripts and assets in the
physical game directory. You can inspect a saved report after closing Vortex.

## Install

Use Vortex 2.9.1 on Windows x64 with a Skyrim Special Edition or Skyrim VR
profile. Use NTFS hard-link deployment for confirmed winners. The application
uses the [Microsoft Visual C++ x64 runtime](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).
The ZIP includes the Qt library used by the application.

1. In Vortex, open **Extensions** and drop `vortex-bridge-3.1.0-windows-x64.zip`
   into the extension installer. Keep `index.js` and `info.json` together at
   the top of the extension directory. Enable the extension and restart Vortex.
2. Select the profile. Let any running installations, deployments and sorting
   finish. Choose **Vortex Bridge — Research** on the **Mods** toolbar or its
   overflow menu. The inspection reads the current deployment as it stands.
3. Select **View report**. Choose **Files**, **Research**, **Mods** or
   **Plugins**. Press **Ctrl+F** to search the selected section. Select a row
   to see the source comparison or the details behind a finding.

The Vortex package works independently of MO2. It includes its own Research
analysis. Do not install this ZIP into the game, an MO2 instance or the Vortex
game-mod staging folder.

## Read an example

If two mods supply `Data/meshes/example.nif`, compare the rule prediction,
manifest source and verified provider. `verified` requires the enabled source
and deployed file to be the same file, with matching current bytes and an
applicable manifest. A matching disabled mod is an alternative. It does not
become the winner. A copied replacement can have identical bytes while
showing `detached`. An in-place edit to a hard link changes both paths.
Without an installation digest the tool cannot prove original download bytes.

## Reports and limits

Each successful scan replaces `VortexBridge/latest.json` under the active
Vortex user data directory, usually `%APPDATA%\Vortex`. Copy that file outside
the extension if you want to retain an earlier result. Open it later with
`bin/vortex-bridge.exe`. The report can reveal local paths and mod names.
An unsuccessful scan leaves the previous result in place. Verify the timestamp.

Treat `pending`, an unverified source, missing order information or a changed
file as a reason to inspect the evidence. Predictions use explicit before/after
rules. Merged or redirected outputs, unknown destinations and other deployment
methods lack verified provider attribution. Archive order uses game defaults
and plugin names. Per-user INIs, MO2 generators and live game loading are
outside the scope of this report.

The extension does not install, deploy, purge, start games or reserve a session.
Close other managers before working on the same installation. Closing Vortex
can leave deployed files in the game directory. Check that state separately
before switching managers. To uninstall, remove the extension in Vortex.
Keep or delete the saved report separately.
