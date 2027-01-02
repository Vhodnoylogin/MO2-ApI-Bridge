# MO2 API Bridge for Windows x64

This development build targets Mod Organizer 2.5.2 with Qt 6.7.1. It uses the
manager's own Qt and UIBase libraries. Bridge and Research need no Python
installation. Other MO2 plugins can still require the Python proxy.

## Install or switch editions

1. Exit this instance of MO2. Save a private backup of its existing Bridge
   files outside the plugins directory. Remove the previous edition from
   the plugin search path. In particular, do not leave the old
   `mo2aibridge/__init__.py` or its Research directory in place.
2. Extract the main archive into the MO2 **plugins** directory. You should
   see `mo2aibridge-native.dll`, `mo2aibridge-installer.dll` and the
   `mo2aibridge` directory. Leave its contents unchanged. Bridge keeps its
   settings and working files in `<MO2>/runtime/MO2ApIBridge/`, beside
   the plugins tree. Keep this directory across upgrades. To migrate an
   older installation, copy your `mo2aibridge-config.json` there before
   starting MO2 if there is no current configuration. Review registrations
   before copying [environment-resources.json](API.md#registered-resources).
   Finish recovery first if `devbench-config.original` exists. Never copy
   tokens. The old `researchPython` setting is ignored.
3. For optional profile analysis, extract the matching Research archive
   into the same **plugins** directory. Start MO2 and open **MO2 ApI Bridge**
   in the tools menu. Check the instance and the selected profile. Only
   give a local client the access it needs. Keep tokens private.
4. To roll back, exit MO2, move these DLLs and the data directory outside
   the plugin search path, and restore your prior edition and its settings
   without old tokens. Leave other MO2 plugins and the Python proxy alone.

The [AI agent guide](AGENTS.md) explains how to handle an idle MO2 blocking
a launch and when the owner's standing permission applies.
See the [local HTTP manual](API.md) for permissions, operation receipts and
features. The optional worker runs in a separate process. Archive inspection uses the
archive.dll and 7z.dll shipped with MO2 2.5.2. No separate archiver is needed.
If these components do not match the tested build, archive inspection stops.
Interactive prompts, other plugins and programs launched from MO2 may still
require attention. See [notices](NOTICE.md) and [license](LICENSE).
