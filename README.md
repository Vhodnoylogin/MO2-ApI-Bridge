# MO2 ApI Bridge

[Русский](README.ru.md) · [HTTP API](development/src/main/plugin_mo2aibridge/API.md) · [AI agent guide](development/src/main/plugin_mo2aibridge/AGENTS.md) · [Research](development/docs/native/RESEARCH.md) · [SDK](development/src/test/native/README.md)

A Windows plugin that connects scripts and AI agents to Mod Organizer 2. [Download the latest published release](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/releases/latest) · [3.0.1 changes](development/docs/releases/3.0.1.md)

MO2 ApI Bridge is **free and open source** under the [MIT License](LICENSE). You can use, modify and redistribute it, including in modlists. Keep the copyright and license notices with copies.

## Source and release layout

```text
architecture/graph/                       graph, requirements, decisions and evidence
architecture/verification/                models, proofs and route checks
development/docs/                         engineering and test documentation
development/src/main/common/               Shared C++ inventory and Research analysis
development/src/main/mo2/                  C++ plugins and Research worker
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

## Install 3.0.1

Close MO2 2.5.2 on Windows x64. When upgrading, back up settings and move the previous `mo2aibridge` directory outside `plugins`. Extract `mo2aibridge-3.0.1-windows-x64.7z` into `plugins`. For profile analysis, extract `mo2aibridge-research-3.0.1-windows-x64.7z` there too. Both components run without Python. Keep Python support for other plugins.

Keep settings and connection files in `<MO2>/runtime/MO2ApIBridge/`. The client that requests a test owns the run directory and its save files.

[Configuration and rollback](development/docs/native/README.md) · [2.7.0 instructions](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/blob/v2.7.0/README.md)

## Build and verify

[Prepare the SDK and run native_bundle.ps1](development/src/test/native/README.md). Build tools and comparisons with the previous implementation require Python. The script checks both archives and their installation. Run live MO2 tests separately.

Repository: [Vhodnoylogin/MO2-ApI-Bridge](https://github.com/Vhodnoylogin/MO2-ApI-Bridge).
Developed with assistance from [Codex (OpenAI)](https://github.com/codex).

[Engineering notes](development/docs/engineering.md) · [Architecture and history](architecture/README.md)
