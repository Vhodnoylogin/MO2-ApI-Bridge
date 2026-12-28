# MO2 ApI Bridge

[Русский](README.ru.md) · [HTTP API reference](development/src/main/plugin_mo2aibridge/API.md) · [Testing](development/docs/testing/README.md)

A Windows plugin that connects scripts and AI agents to Mod Organizer 2. [Download the latest published release](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/releases/latest) · [What's new in 2.6.0](development/docs/releases/2.6.0.md)

MO2 ApI Bridge is **free and open source** under the [MIT License](LICENSE). You can use, modify and redistribute it, including in modlists. Keep the copyright and license notices with copies.

## Source and release layout

```text
architecture/graph/                       graph, requirements, decisions and evidence
architecture/verification/                models, proofs and route checks
development/docs/                         engineering and test documentation
development/src/main/plugin_mo2aibridge/  runtime Python package, locale, user documentation, MIT licence
development/tools/pack.py                 release packaging source
development/tools/research.py             saved profiles, file providers and read-only comparison
development/src/test/                     offline/live test source and synthetic fixtures
target/                                   ignored generated output
```

Start `develop` from `main` and each independent `dev/<feature_name>` from `develop`.
Merge completed features into `release_<version>`, merge that release into `main`,
then synchronize `develop` with `main`. Release archives contain only the runtime package, required user instructions and
licence. Build instructions, test fixtures and developer tools stay in this repository.
The original `Skyrim-Mods/mo2aibridge` history remains preserved.

[Profile research](development/docs/research.md) covers the optional standalone client.
Only that client requires Skyrim Autotest.

## Installation

Extract the release archive into `<MO2>/plugins/`, producing
`<MO2>/plugins/mo2aibridge/__init__.py`. MO2 derives the Python package name from the
installed directory, so it must be `mo2aibridge`. Copying the repository wholesale does
not install the plugin. For development, copy `development/src/main/plugin_mo2aibridge/` or create a
junction to it at that installed path. Restart MO2 to load changed code.

## Build and verify

Run these commands from the repository root.

```text
python development/src/test/run.py --offline
python development/tools/pack.py
```

The packer writes `target/release/mo2aibridge-<version>.zip`; an explicit output directory
may be passed as its argument. The packer writes only the ZIP and replaces a
previous ZIP after closing the new one. It includes runtime `.py` files, both user
READMEs, the API reference, `LICENSE` and translation JSON sections. Credentials, tokens, config,
logs, tests and bytecode must stay outside Git and the package.

Offline checks never probe the owner's manager. Optional Qt tests require PyQt6. Run
`python development/src/test/run.py` only when the intended live test manager is available; live
suites may change its disposable fixtures. A skipped suite is not runtime acceptance.
`MO2AIBRIDGE_LANG=ru` selects Russian check output.

Repository: [Vhodnoylogin/MO2-ApI-Bridge](https://github.com/Vhodnoylogin/MO2-ApI-Bridge).
Developed with assistance from [Codex (OpenAI)](https://github.com/codex).

[Engineering notes](development/docs/engineering.md) · [Architecture and history](architecture/README.md)
