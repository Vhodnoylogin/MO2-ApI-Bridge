# MO2 ApI Bridge and MO2 Bridge Research

Choose the component by the question you want to answer.

| Question | Component | What it reads |
|---|---|---|
| Which file does the running manager see? | [MO2 ApI Bridge](plugin_mo2aibridge/) | The active MO2 instance through its local HTTP API |
| Which mods and plugins are saved in each profile? | [MO2 Bridge Research](mo2aibridge_research/) · `saved` | The instance configuration and profile order files |
| Which mod would supply a path in another profile? | Research · `project` | Physical Data files, mod folders and Overwrite, in priority order |
| Does the active profile agree with the saved one? | Research · `observe` | A saved export and native observations through Bridge |
| What did the generators leave on disk? | Research · `generators` | BodySlide projects and targets, Pandora behavior files, ParallaxGen checksums and plugin bindings |

The [Bridge plugin](../../docs/plugin/README.md) runs inside MO2. Its optional
[Research extension](../../docs/research/README.md) installs under `mo2aibridge/research`.
An agent reads `GET /session` and `GET /help`, submits a job through the local API
and can fetch selected results or cancel it. The worker runs separately and receives no
Bridge token. Use `Research.cmd` for disk inspection while MO2 is closed.

For developers, see the [HTTP contract](plugin_mo2aibridge/API.md) and
[Python data contracts](../../docs/research.md). The source package contains the CLI
(`__main__.py`), private worker (`worker.py`), saved file reader (`saved_profiles.py`),
provider index (`profile_layers.py`), live comparison (`observe.py`) and generator readers
(`generator_inputs.py`, `generator_builds.py`, `generator_behaviors.py`).
The host controls jobs in `plugin_mo2aibridge/research_jobs.py`.

## Два компонента

[Плагин Bridge](../../docs/plugin/README.ru.md) открывает локальный API внутри MO2.
[Дополнение Research](../../docs/research/README.ru.md) устанавливается в подпапку
`mo2aibridge/research`. Агент получает доступные режимы и справку через Bridge,
запускает задание, читает результаты по частям и может отменить обработку.

`saved` читает сохранённые профили, `project` рассчитывает поставщиков файлов,
`observe` сравнивает снимок с активным профилем. `generators` исследует данные
BodySlide, Pandora и ParallaxGen. Три дисковых режима доступны и при закрытом
MO2 через `Research.cmd`.

В [описании форматов](../../docs/research.md) приведены схемы JSON, значения
статусов и ограничения. При анализе отличайте прогноз `inferred` от наблюдения
`observed`. Код выхода `1` означает неполные данные.
