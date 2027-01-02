# Bridge modules

| Module | Owns | Reads |
|---|---|---|
| [common](common/) | Shared C++ Research library, content readers, inventory, findings and supporting evidence | Paths and layers supplied by the host, plugins, BSA, PEX, meshes and configuration data |
| [mo2](mo2/) | MO2 plugins, local HTTP service, virtual file observations, environment management and Research worker | MO2 state, saved profile order, virtual and physical sources, Overwrite and downloads |
| [vortex](vortex/) | Vortex extension, standalone scanner and report viewer | The active profile, explicit rules, staged sources, deployment manifests and physical files |

The adapters decide which files are visible. The analysis library consumes that
decision. An MO2 projection, a Vortex rule prediction and a verified hard link
describe different evidence. Only the host that observed a provider can attest
to it. Neither product loads code from the other manager.

## Mod Organizer 2

[API](plugin_mo2aibridge/API.md) · [Agent guide](plugin_mo2aibridge/AGENTS.md) · [Build](../test/native/README.md)

Query `GET /session` and `GET /help` for the feature set. The optional worker
receives no HTTP access token. Research reads saved profiles (`saved`), projects
file providers (`project`), compares them with live evidence (`observe`),
examines generated outputs (`generators`), links downloads to installations
(`downloads`) and reports compatibility findings (`compatibility`).
The menu action and API use the same job system.

## Vortex

[Extension](vortex/extension/) · [Report format](../../docs/vortex/API.md) · [Agent guide](../../docs/vortex/AGENTS.md) · [Build and comparison](../test/vortex/README.md)

The extension captures active manager state, launches the local inspector and
checks for changes before publishing the result. The standalone viewer opens
existing reports without Vortex running. There are no game-launch or profile
mutation routes in this adapter.

## Reference sources

The Python implementation in `plugin_mo2aibridge` and `mo2aibridge_research`
is retained for the historical API and comparison tests. The MO2 packager
takes its current API and agent manuals from `plugin_mo2aibridge`. Both
products build the native analyzers from `common`. Neither ships Python.

## По-русски

Модули `mo2` и `vortex` получают сведения о файлах разными способами и
отвечают за достоверность этих сведений. Общее ядро `common` разбирает форматы
и выявляет проблемы. Так одна и та же проверка отсутствующей зависимости
работает в обоих менеджерах, даже если они по-разному разрешают конфликт.
[Инструкция MO2](../../docs/native/README.ru.md) · [Инструкция Vortex](../../docs/vortex/README.ru.md).
