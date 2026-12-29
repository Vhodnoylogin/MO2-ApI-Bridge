# MO2 ApI Bridge

[Русский](README.ru.md) · [HTTP API reference](development/src/main/plugin_mo2aibridge/API.md) · [Testing](development/docs/testing/README.md) · [Dependencies](development/docs/dependencies.md)

A Windows plugin that connects scripts and AI agents to Mod Organizer 2. [Download the latest published release](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/releases/latest) · [2.7.0 changes](development/docs/releases/2.7.0.md)

MO2 ApI Bridge is **free and open source** under the [MIT License](LICENSE). You can use, modify and redistribute it, including in modlists. Keep the copyright and license notices with copies.

## Source and release layout

```text
architecture/graph/                       graph, requirements, decisions and evidence
architecture/verification/                models, proofs and route checks
development/docs/                         engineering and test documentation
development/src/main/plugin_mo2aibridge/  MO2 plugin, HTTP reference and translations
development/src/main/mo2aibridge_research/ optional worker for the Bridge Research API
development/tools/                         packagers for both archives
development/src/test/                     offline/live test source and synthetic fixtures
target/                                   ignored generated output
```

Start `develop` from `main` and each independent `dev/<feature_name>` from `develop`.
Merge completed features into a temporary `release_<version>` branch created from
`develop`. Verify the merge and remove the merged feature branch locally and remotely.
Test the combined candidate there. Fixes start from the release tip on a separate
`dev/<change_name>` branch and follow the same verification and cleanup process.
After explicit approval merge the release into `main` and synchronize `develop`.
Check both branches before deleting the release branch. Keep the release tag.

Release archives contain only the runtime package, required user instructions and
licence. Build instructions, test fixtures and developer tools stay in this repository.
The original `Skyrim-Mods/mo2aibridge` history remains preserved.

[Compare the two components](development/src/main/README.md) or read the
[Research guide](development/docs/research/README.md). The optional extension
requires [CPython 3.11 or newer for Windows x64](https://www.python.org/downloads/windows/).
Download the Windows installer (64-bit). Only Research needs a separate Python installation.
Skyrim Autotest
can request the same report through Bridge.

## Installation

Extract the release archive into `<MO2>/plugins/`, producing
`<MO2>/plugins/mo2aibridge/__init__.py`. MO2 derives the Python package name from the
installed directory, so it must be `mo2aibridge`. Copying the repository wholesale does
not install the plugin. For development, copy `development/src/main/plugin_mo2aibridge/` or create a
junction to it at that installed path. Restart MO2 to load changed code.

To add Research, close MO2 and extract `mo2aibridge-research-2.7.0-windows-x64.7z`
to the same `plugins` directory. Verify `mo2aibridge/research/manifest.json`.
Use matching versions of both archives. For updates replace the `research` folder
as a unit. The base plugin works on its own.

## Build and verify

Run these commands from the repository root.

```text
python development/src/test/run.py --offline
python development/tools/pack.py
```

The main packer produces a ZIP in `target/release`. Pass an output directory as
the first argument to change it. To build both installation archives in 7z format,
use [the packaging instructions](development/docs/testing/README.md#package-check).
The plugin guides come from `development/docs/plugin`. Both packages include the
root MIT notice. No release includes local tokens, settings, logs or tests.

Offline checks never probe the owner's manager. Optional Qt tests require PyQt6. Run
`python development/src/test/run.py` only when the intended live test manager is available; live
suites may change its disposable fixtures. A skipped suite is not runtime acceptance.
`MO2AIBRIDGE_LANG=ru` selects Russian check output.

Repository: [Vhodnoylogin/MO2-ApI-Bridge](https://github.com/Vhodnoylogin/MO2-ApI-Bridge).
Developed with assistance from [Codex (OpenAI)](https://github.com/codex).

[Engineering notes](development/docs/engineering.md) · [Architecture and history](architecture/README.md)
