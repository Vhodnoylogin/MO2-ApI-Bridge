# MO2 ApI Bridge

## Changes in 2.4.0

Version 2.4.0 adds `POST /analyze/paths` to inspect selected mod files, providers and conflict winners. Bridge checks the exact installed mod name and restores the selected profile if MO2 switches to a newly created clone.

MO2 ApI Bridge is **free and open source** under the [MIT License](LICENSE). You can use, modify and redistribute it, including in modlists. Keep the copyright and license notices with copies.

Version 2.3.9 adds required-
master checks and an optional deactivation cascade, preserves per-operation recovery
files, and reports separate native and saved mod activation evidence. See the
[runtime changelog](development/src/main/plugin_mo2aibridge/README.md) for the API details.

Release 2.3.8 protects launch records during native startup and
detects Bridge mutations during installation previews and verification. It also
adds a loaded-package build fingerprint, validates plugin changes before saving
them, and corrects VFS CSV, modal, launch, Nexus and HTTP edge cases.

Version 2.3.7 adds operation draining/exclusion, failure-safe retries,
update correlation/pacing, explicit reversal/snapshot evidence, selected game files
under original `fomod/` sources and read-only installation preview/current verification.
It also reads MO2 Qt modals, observes Skyrim process identity per launch, and
verifies batches of VFS file winners and loose-file hashes. A launch without a
usable MO2 process handle now returns an unconfirmed result. The Bridge logs
at WARN and above. See the runtime README for the full changelog.

A local HTTP API inside a running Mod Organizer 2, for scripts and AI agents.

**Version 2.3.6** fixes archive listing/extraction edge cases and distinguishes
historical installation receipts from current native metadata. Native installation
now saves an explicitly incomplete metadata checkpoint before strict source-ID
verification. Removal uses MO2's complete native model path, preserving unrelated
choices and refusing pending edits or known modlist locks before deletion.

The exact packaged runtime passed isolated MO2 2.5.2 checks with a synthetic ZIP
and positive source IDs: selected installation, metadata/provenance persistence,
native Installed accounting, removal with Uninstalled accounting, retries and
readback after actual manager restarts. These checks did not launch a game.
RAR4/RAR5 STORE fixtures were checked with real 7-Zip outside MO2; native RAR
installation and compressed/solid RAR coverage are not established by those fixtures.

[Русская версия](README.ru.md) · [API documentation](development/src/main/plugin_mo2aibridge/README.md)
· [Checks](development/docs/testing/README.md)

The opt-in native installation backend targets MO2 2.5.2. The caller chooses FOMOD
options and verifies recursive requirements/runtime compatibility; the Bridge executes
the explicit selection and verifies original-archive accounting. Independent mods and
their dependencies remain separate installations. Generated outputs use separate mods.

The architecture review separates pure archive/selection and provenance rules from
MO2 orchestration, gives 7-Zip scratch resources one owner, and preserves profile
bytes when changing plugin markers. Launch validation precedes process creation;
update decisions are isolated by Nexus game and reuse each successful page within
a sweep. No measured speedup is claimed.

## Source and release layout

```text
architecture/graph/                       graph, requirements, decisions and evidence
architecture/verification/                models, proofs and route checks
development/docs/                         engineering and test documentation
development/src/main/plugin_mo2aibridge/  runtime Python package, locale, user documentation, MIT licence
development/tools/pack.py                 release packaging source
development/src/test/                     offline/live test source and synthetic fixtures
target/                                   ignored generated output
```

Released source and tests belong on `main`; unfinished work uses the single `develop`
branch. End-user ZIPs contain only the runtime package, required user instructions and
licence. Build instructions, test fixtures and developer tools stay in this repository.
The original `Skyrim-Mods/mo2aibridge` history remains preserved.

## Installation

Extract the release archive into `<MO2>/plugins/`, producing
`<MO2>/plugins/mo2aibridge/__init__.py`. MO2 derives the Python package name from the
installed directory, so it must be `mo2aibridge`. Copying the repository wholesale does
not install the plugin. For development, copy `development/src/main/plugin_mo2aibridge/` or create a
junction to it at that installed path. Restart MO2 to load changed code.

## Build and verify

From the repository root:

```text
python development/src/test/run.py --offline
python development/tools/pack.py
```

The packer writes `target/release/mo2aibridge-<version>.zip`; an explicit output directory
may be passed as its argument. The packer writes only the ZIP and replaces a
previous ZIP after closing the new one. It includes runtime `.py` files, both user
READMEs, `LICENSE` and translation JSON sections. Credentials, tokens, config,
logs, tests and bytecode must stay outside Git and the package.

Offline checks never probe the owner's manager. Optional Qt tests require PyQt6. Run
`python development/src/test/run.py` only when the intended live test manager is available; live
suites may change its disposable fixtures. A skipped suite is not runtime acceptance.
`MO2AIBRIDGE_LANG=ru` selects Russian check output.

Repository: [Vhodnoylogin/MO2-ApI-Bridge](https://github.com/Vhodnoylogin/MO2-ApI-Bridge).
Developed with assistance from [Codex (OpenAI)](https://github.com/codex).

[Engineering notes](development/docs/engineering.md) · [Architecture and history](architecture/README.md)
