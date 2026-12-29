# MO2 ApI Bridge and MO2 Bridge Research

Choose the component by the question you want to answer.

| Question | Component | What it reads |
|---|---|---|
| Which file does the running manager see? | [MO2 ApI Bridge](plugin_mo2aibridge/) | The active MO2 instance through its local HTTP API |
| Which mods and plugins are saved in each profile? | [MO2 Bridge Research](mo2aibridge_research/) · `saved` | The instance configuration and profile order files |
| Which mod would supply a path in another profile? | Research · `project` | Physical Data files, mod folders and Overwrite, in priority order |
| Does the active profile agree with the saved one? | Research · `observe` | A saved export and native observations through Bridge |
| What did the generators leave on disk? | Research · `generators` | BodySlide projects and targets, Pandora behavior files, ParallaxGen checksums and plugin bindings |
| Which downloaded files are linked to this installation? | Research · `downloads` | Shared download flags, archive hashes, local installation evidence and enabled profiles |
| Which compatibility issues need attention across profiles? | Research · `compatibility` | [Research](mo2aibridge_research/compatibility/) checks plugin dependencies and records, assets, scripts, archives, configurations and generator outputs |

The [Bridge plugin](../../docs/plugin/README.md) runs inside MO2. Its optional
[Research extension](../../docs/research/README.md) installs under `mo2aibridge/research`.
An agent reads `GET /session` and `GET /help`, submits a job through the local API
and can fetch selected results or cancel it. The worker runs separately and receives no
Bridge token. All six modes use the running Bridge API. They never start the game.

For developers, see the [HTTP contract](plugin_mo2aibridge/API.md) and
[Python data contracts](../../docs/research.md). The source package contains the
private worker (`worker.py`), saved file reader (`saved_profiles.py`),
provider index (`profile_layers.py`), live comparison (`observe.py`) and generator readers
(`generator_inputs.py`, `generator_builds.py`, `generator_behaviors.py`).
The host controls jobs in `plugin_mo2aibridge/research_jobs.py`. The optional MO2 tool
in `plugin_mo2aibridge/research_ui.py` uses the same jobs to check the active profile.
The worker passes a
verified saved profile set to its own [compatibility analyzer](mo2aibridge_research/compatibility/).
Skyrim Autotest consumes reports over HTTP. The two products share three low-level readers
for MO2 profiles, VFS evidence and PEX declarations.

## Два компонента

[Плагин Bridge](../../docs/plugin/README.ru.md) открывает локальный API внутри MO2.
[Дополнение Research](../../docs/research/README.ru.md) устанавливается в подпапку
`mo2aibridge/research`. Агент получает доступные режимы и справку через Bridge,
запускает задание, читает результаты по частям и может отменить обработку.
В меню MO2 команда **Research — анализ профиля** запускает ту же проверку
совместимости для активного профиля и показывает результат в отдельном окне.

`saved` читает сохранённые профили, `project` рассчитывает поставщиков файлов,
`observe` сравнивает снимок с активным профилем. `generators` исследует данные
BodySlide, Pandora и ParallaxGen. В режиме `compatibility` анализатор Research
проверяет сборку во всех сохранённых профилях или в одном выбранном. `downloads`
сопоставляет загрузки с локальными установками и состоянием модов по профилям. Все шесть
режимов доступны через API работающего Bridge. Игра остаётся закрытой.

В [описании форматов](../../docs/research.md) приведены схемы JSON, значения
статусов и ограничения. При анализе отличайте прогноз `inferred` от наблюдения
`observed`. В `compatibility` поле `readComplete` показывает полноту чтения.
