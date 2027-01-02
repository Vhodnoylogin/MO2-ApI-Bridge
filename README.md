# MO2 API Bridge and Vortex Bridge

[Русский](README.ru.md) · [3.1.0 changes](development/docs/releases/3.1.0.md) · [Latest published release](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/releases/latest)

Choose the package for your manager. Both products use the same C++ Research library and install independently.

| Manager | Purpose | Documentation |
|---|---|---|
| Mod Organizer 2 | Control the manager through its local HTTP API and inspect virtual files and saved profiles | [API](development/src/main/plugin_mo2aibridge/API.md) · [Agent guide](development/src/main/plugin_mo2aibridge/AGENTS.md) · [Research](development/docs/native/RESEARCH.md) |
| Vortex | Check the active profile's deployed files, conflicts and plugin dependencies. Open saved reports in the standalone viewer | [Setup](development/docs/vortex/README.md) · [Report format](development/docs/vortex/API.md) · [Agent guide](development/docs/vortex/AGENTS.md) |

The project source is available under the [MIT License](LICENSE). Retain the copyright and licence notices with copies. [Qt and other libraries](development/docs/vortex/NOTICE.md) have their own terms.

## Source and release layout

```text
architecture/graph/                       graph, requirements, decisions and evidence
architecture/verification/                models, proofs and route checks
development/docs/                         engineering and test documentation
development/src/main/common/              shared C++ Research library
development/src/main/mo2/                 MO2 plugins and Research worker
development/src/main/vortex/              Vortex extension and Windows application
development/tools/                        build and package scripts for both products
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

## Install 3.1.0 on Windows x64

### Mod Organizer 2

Exit MO2 2.5.2. Keep `<MO2>/runtime/MO2ApIBridge/`. On upgrade move the previous `mo2aibridge` directory and all prior Bridge DLLs outside `plugins`. Extract `mo2aibridge-3.1.0-windows-x64.7z` into `plugins`. For profile analysis, extract `mo2aibridge-research-3.1.0-windows-x64.7z` there too. [Configuration and rollback](development/docs/native/README.md).

### Vortex

Install `vortex-bridge-3.1.0-windows-x64.zip` under **Extensions** in Vortex 2.9.1. Restart Vortex, select a Skyrim SE or VR profile and choose **Vortex Bridge — Research** on the **Mods** toolbar. The ZIP includes Research. The separate Qt source archive is for developers. [Setup and limitations](development/docs/vortex/README.md).

Vortex Bridge 3.1.0 provides read-only inspection. Check for remaining deployed files before using another manager on the same game. [Manager coordination plan in Russian](architecture/manager-coordination.ru.md).

## Build and verify

[Build MO2 packages](development/src/test/native/README.md) · [Build Vortex and compare reports](development/src/test/vortex/README.md) · [Product concepts in Russian](concepts.md)

Python is used in development and testing. Both installed products work without it.

Repository: [Vhodnoylogin/MO2-ApI-Bridge](https://github.com/Vhodnoylogin/MO2-ApI-Bridge).
Developed with assistance from [Codex (OpenAI)](https://github.com/codex).

[Engineering notes](development/docs/engineering.md) · [Architecture and history](architecture/README.md)
