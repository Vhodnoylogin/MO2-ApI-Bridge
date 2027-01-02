{
  "dateZone": "Europe/Moscow",
  "datePolicy": "Даты по московскому времени из переписки. completedOn — дата подтверждённого результата или пустая строка. open — требуется работа или проверка, superseded — поручение заменено, done — выполнено. Для заменённых целей указана дата отмены supersededOn.",
  "goals": [
    {
      "id": "BR-004",
      "goal": "Проверить автоматическую доставку контекста AGPK для Bridge.",
      "createdOn": "2026-12-16",
      "targetGameVersions": [],
      "completedOn": "2026-12-16",
      "status": "done",
      "evidence": "Диагностика 16.12. С 24.12 AGPK отключён."
    },
    {
      "id": "BR-005",
      "goal": "Сократить код и число файлов без потери ответственности классов и контрактов, измерить производительность и предложить расширение API.",
      "createdOn": "2026-12-16",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-16",
      "status": "done",
      "evidence": "abf95d0, 2cc8cee, architecture/graph/bridge-contracts-20261216.md"
    },
    {
      "id": "BR-006",
      "goal": "Реализовать точечный анализ файлов мода с отдельными сведениями диска и VFS через POST /analyze/paths.",
      "createdOn": "2026-12-16",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-16",
      "status": "done",
      "evidence": "8a909da"
    },
    {
      "id": "BR-007",
      "goal": "Провести аудит хронологии доказательств, контрактов, конфликтов, смены профиля и отзывчивости на изолированном MO2. Сравнить старые запросы с новым.",
      "createdOn": "2026-12-16",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-16",
      "status": "done",
      "evidence": "architecture/graph/product-evidence/bridge-live-1216.md"
    },
    {
      "id": "BR-008",
      "goal": "Подготовить планы и предварительные модели для шести согласованных исправлений, согласовать регистрацию требований без самостоятельной смены общей базы.",
      "createdOn": "2026-12-16",
      "targetGameVersions": [],
      "completedOn": "2026-12-16",
      "status": "done",
      "evidence": "architecture/graph/functional/bridge-six-w4.md, architecture/graph/product-plans/bridge-successors-w4-review.md"
    },
    {
      "id": "BR-009",
      "goal": "Отклонять неточное имя мода до чтения поставщиков файлов.",
      "createdOn": "2026-12-16",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-16",
      "status": "done",
      "evidence": "fa9bac9"
    },
    {
      "id": "BR-010",
      "goal": "Проверить границу потоков /analyze/paths. Вызовы MO2 выполнять в Qt, файловые проверки вне Qt, передавать только неизменяемые данные.",
      "createdOn": "2026-12-16",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "evidence": "В dev/native-bridge e8e24bc выборки MO2 выполняются в Qt до и после чтения. В очередь диска уходят только корень и список путей. В автономном испытании при удержании рабочего потока по 100 мс таймер Qt сработал по 20 раз в каждом из десяти случаев. Проверена видимость созданного в период ожидания файла."
    },
    {
      "id": "BR-011",
      "goal": "Проверять корень мода и всю цепочку каталогов при точечном чтении. Отличать отсутствующий файл от недоступного или перенаправленного пути.",
      "createdOn": "2026-12-16",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "evidence": "e8e24bc, check_paths.ps1 и path_probe.cpp. Проверены отсутствующий корень, Junction в корне, выше корня, внутри мода и в конечном имени, файл вместо каталога, Unicode и длинный путь. Неизвестное состояние отличается от доказанного отсутствия. Повторно используются только открытые обычные каталоги."
    },
    {
      "id": "BR-012",
      "goal": "Аннулировать весь пакет результатов при изменении профиля, порядка, плагинов или поколения операции Bridge во время чтения.",
      "createdOn": "2026-12-16",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "evidence": "e8e24bc. Единая с /vfs/verify выборка порядка плагинов. Автономный C++ тест аннулирует все 256 строк при смене профиля, порядка модов, поколения Bridge, активности, приоритета или порядка загрузки плагина, поставщика и цели. Неполная вторая выборка оставляет все строки без доказательств. Один порядок перечисления плагинов на результат не влияет."
    },
    {
      "id": "BR-013",
      "goal": "Проверить замену одноразового мода без подтверждения и с ним, включая исходные байты, метаданные, корзину и уборку.",
      "createdOn": "2026-12-16",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "evidence": "Основные сценарии замены прошли в 2.4.0. Полный набор критериев bridge-replace-oracle не подтверждён."
    },
    {
      "id": "BR-014",
      "goal": "Подтвердить полную эквивалентность 36 исходных HTTP-привязок, включая авторизацию, повторы и исключение параллельных изменений.",
      "createdOn": "2026-12-16",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "superseded",
      "supersededOn": "2026-12-25",
      "evidence": "Сравнение выполнено частично. 25.12 владелец поручил объединить и удалить лишние маршруты. Восстанавливать старый API не требуется."
    },
    {
      "id": "BR-015",
      "goal": "Завершить формальную приёмку всех шести пунктов по Workflow 4.",
      "createdOn": "2026-12-16",
      "targetGameVersions": [],
      "completedOn": "",
      "status": "superseded",
      "supersededOn": "2026-12-24",
      "evidence": "Пройден первый пункт. 24.12 владелец отключил этот процесс. Технические цели учитываются отдельно."
    },
    {
      "id": "BR-016",
      "goal": "Реорганизовать репозиторий независимо от AGPK, сохранить архитектуру, историю, доказательства и тесты, удалить лишние инструкции и отправить изменения в GitHub.",
      "createdOn": "2026-12-24",
      "targetGameVersions": [],
      "completedOn": "2026-12-24",
      "status": "done",
      "evidence": "1e3c8a4, architecture/README.md"
    },
    {
      "id": "BR-017",
      "goal": "Упростить классы, диалоги Qt и запуск программ, проверить установку, замену и восстановление в двух реальных MO2. Подготовить кандидат 2.4.0.",
      "createdOn": "2026-12-24",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-24",
      "status": "done",
      "evidence": "6c854ec, c3e3cfb. По 71 проверке SE и VR."
    },
    {
      "id": "BR-018",
      "goal": "Указать свободное распространение по MIT в репозитории и поставке.",
      "createdOn": "2026-12-24",
      "targetGameVersions": [],
      "completedOn": "2026-12-24",
      "status": "done",
      "evidence": "293fe10, LICENSE"
    },
    {
      "id": "BR-019",
      "goal": "Оценить полезность функций Bridge и ограничения автоматизации, определить приоритеты для 2.5.0.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "Обзор от 25.12 и согласованные замечания к нему."
    },
    {
      "id": "BR-020",
      "goal": "Оставить один штатный механизм установки с предварительной проверкой и проверкой результата.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "6db5fa8, /install/preview, /install, /install/verify"
    },
    {
      "id": "BR-021",
      "goal": "Дать агенту детерминированный разбор FOMOD до установки, включая варианты, требования, конфликты и итоговые пути.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "6db5fa8, /fomod/options, /fomod/validate, /fomod/plan"
    },
    {
      "id": "BR-022",
      "goal": "Копировать профиль с изменением локальных настроек и сохранений только в неактивной копии.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "/profiles/clone в v2.5.0"
    },
    {
      "id": "BR-023",
      "goal": "Обеспечить откат внесённых изменений, включая установку, удаление, замену и приоритеты.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "evidence": "Доступны обратные операции и восстановление отдельных состояний. API.md прямо ограничивает восстановление изменённых файлов и внешних эффектов."
    },
    {
      "id": "BR-024",
      "goal": "Показывать зависимости, проблемы мастеров и каскадные последствия переключения нескольких модов до применения.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "/dependencies, /diagnostics, /mods/preview, /plugins/state"
    },
    {
      "id": "BR-025",
      "goal": "Разделить получение снимка сборки и сравнение двух снимков.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "/snapshot и /snapshot/diff"
    },
    {
      "id": "BR-026",
      "goal": "Показывать содержимое Overwrite и конфликты файлов с учётом альтернативных поставщиков.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "v2.5.0, API.md, раздел Virtual Data and Overwrite"
    },
    {
      "id": "BR-027",
      "goal": "Дать агенту безопасный статический разбор архитектуры и импортов DLL без загрузки кода в MO2.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "/runtime/dll"
    },
    {
      "id": "BR-028",
      "goal": "Расширить диагностику DLL с учётом версии игры, SKSE, наличия зависимостей, метаданных и ошибок загрузки.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "evidence": "Подтверждены статические данные PE. Полная сверка с журналами SKSE не подтверждена."
    },
    {
      "id": "BR-029",
      "goal": "Проверить автоматический запуск внешнего LOOT через Bridge для анализа списка модов.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "evidence": "API.md описывает /run/preview и /run. Нет подтверждения сквозного получения результата LOOT."
    },
    {
      "id": "BR-030",
      "goal": "Вынести справочник маршрутов из README в API.md, разделить сложные операции на простые и проверить их реализацию.",
      "createdOn": "2026-12-25",
      "targetGameVersions": [],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "6db5fa8, development/src/main/plugin_mo2aibridge/API.md"
    },
    {
      "id": "BR-031",
      "goal": "Скачать и изучить исходники MO2, повторно сопоставить их с Bridge, добавить события и пакетное переключение модов, ускорить поиск поставщиков.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "Аудит MO2 2.5.2 от 25.12, /events, /toggle, /vfs/lookup"
    },
    {
      "id": "BR-032",
      "goal": "Объединить файлы и каталоги в /vfs, одиночное и групповое чтение плагинов в /plugins с выбором полей.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "v2.5.0"
    },
    {
      "id": "BR-033",
      "goal": "Показывать зарегистрированные программы MO2 и их параметры при предварительной проверке запуска.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "/programs, /run/preview. Проверено на SE и VR."
    },
    {
      "id": "BR-034",
      "goal": "Регистрировать, изменять и переименовывать программы MO2 с сохранением настроек.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "Проверки на SE и VR 25.12."
    },
    {
      "id": "BR-035",
      "goal": "Попарно проверить маршруты и внутренние функции, убрать логические и технические дубли и повторно проверить через очередь.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "Испытания кандидата 2.5.0 от 25.12."
    },
    {
      "id": "BR-036",
      "goal": "Передать набор маршрутов и готовность стендов Skyrim Autotest, получить оценку и уведомить Полигон.",
      "createdOn": "2026-12-25",
      "targetGameVersions": [],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "Передано 25.12, получена оценка 55 маршрутов."
    },
    {
      "id": "BR-037",
      "goal": "Закрепить постоянное разрешение на связь между чатами проекта.",
      "createdOn": "2026-12-25",
      "targetGameVersions": [],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "Общий AGENTS.md, Working across projects"
    },
    {
      "id": "BR-038",
      "goal": "Собрать 7z, опубликовать 2.5.0 на GitHub с описанием и списком изменений, исправить содержимое main и повторить публикацию с корневой лицензией.",
      "createdOn": "2026-12-25",
      "targetGameVersions": [],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "v2.5.0, 9e6b89b"
    },
    {
      "id": "BR-039",
      "goal": "Скачать опубликованный архив 2.5.0 и установить на четыре экземпляра MO2.",
      "createdOn": "2026-12-25",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-25",
      "status": "done",
      "evidence": "Отчёт об установке 25.12."
    },
    {
      "id": "BR-040",
      "goal": "Проверить четыре установки и выяснить причины перезаписи файлов профилей. Повторить запуск тестовых SE и VR через очередь с сохранением штатных изменений.",
      "createdOn": "2026-12-26",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-26",
      "status": "done",
      "evidence": "Два цикла на каждом тестовом экземпляре 26.12."
    },
    {
      "id": "BR-041",
      "goal": "Опубликовать архив, описание и историю изменений 2.5.0 на Nexus.",
      "createdOn": "2026-12-26",
      "targetGameVersions": [],
      "completedOn": "2026-12-26",
      "status": "done",
      "evidence": "Nexus 194799, публикация 26.12."
    },
    {
      "id": "BR-042",
      "goal": "Реализовать с Foundation и Autotest экспорт сохранённых профилей и проекцию Data, Root, Overwrite, приоритетов и поставщиков плагинов без повторной реализации парсеров.",
      "createdOn": "2026-12-27",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-27",
      "status": "done",
      "evidence": "d986113, 6544be9"
    },
    {
      "id": "BR-043",
      "goal": "Организовать разработку через develop, dev/* и release_*, сохранять историю и удалять интегрированные рабочие ветки.",
      "createdOn": "2026-12-27",
      "targetGameVersions": [],
      "completedOn": "2026-12-27",
      "status": "done",
      "evidence": "Общий AGENTS.md, Branches and releases"
    },
    {
      "id": "BR-044",
      "goal": "Убирать собственные временные копии, логи и дампы после проверок, хранить рабочие данные на D.",
      "createdOn": "2026-12-27",
      "targetGameVersions": [],
      "completedOn": "2026-12-27",
      "status": "done",
      "evidence": "Порядок уборки принят 27.12 и применялся в последующих испытаниях."
    },
    {
      "id": "BR-045",
      "goal": "Сравнить project с фактической VFS через observe на реальных SE и VR через очередь, включая длинные пути.",
      "createdOn": "2026-12-27",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "0ba3e0b, e41b3f7. Нет необъяснённых расхождений."
    },
    {
      "id": "BR-046",
      "goal": "Расширить совместный анализ физических слоёв, генераторов, BodySlide, OSP, Pandora, OStim, PG и архивов. Сверить входы повторно и сохранить совместимость чтения CRC.",
      "createdOn": "2026-12-28",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "1411bf6, 9a25149. Независимая сверка Foundation и Autotest."
    },
    {
      "id": "BR-047",
      "goal": "Сравнить прежние репозитории и рабочие копии, сохранить уникальную историю, тест и модели Lean, проверить и удалить старые копии Bridge.",
      "createdOn": "2026-12-28",
      "targetGameVersions": [],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "fe66dd4, 26c35ea. Сохранены 119 коммитов, проверены 23 утверждения Lean."
    },
    {
      "id": "BR-048",
      "goal": "Закрепить в общей инструкции чтение с любых дисков и размещение своих файлов в рабочем корне на D.",
      "createdOn": "2026-12-28",
      "targetGameVersions": [],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "Общий AGENTS.md, Working across projects"
    },
    {
      "id": "BR-049",
      "goal": "Увеличить лимит VFS до 256 путей с сохранением настроенных ограничений и проверить совместимость с Autotest на реальных SE и VR.",
      "createdOn": "2026-12-28",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "50ec323"
    },
    {
      "id": "BR-050",
      "goal": "Установить и проверить кандидат 2.6.0 на всех четырёх экземплярах через очередь.",
      "createdOn": "2026-12-28",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "Проверки 28.12, f5960f3."
    },
    {
      "id": "BR-051",
      "goal": "Подготовить и выпустить 2.6.0 на GitHub с архивом, описанием и чейнджлогом, синхронизировать develop и удалить ветку релиза.",
      "createdOn": "2026-12-28",
      "targetGameVersions": [],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "v2.6.0"
    },
    {
      "id": "BR-052",
      "goal": "Выделить Research рядом с плагином в src/main, описать для пользователей и агентов, устранить дубли лицензии и документации, передать Autotest новый путь без старого адаптера.",
      "createdOn": "2026-12-28",
      "targetGameVersions": [],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "6468cd1, README и API.md"
    },
    {
      "id": "BR-053",
      "goal": "Поставлять Research отдельным опциональным архивом для Bridge 2.6.5 с запуском и управлением через API агента.",
      "createdOn": "2026-12-28",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "6468cd1, af84de9"
    },
    {
      "id": "BR-054",
      "goal": "Отправить ветку кандидата 2.6.5 и установить расширение на четыре контура без публикации на этом этапе.",
      "createdOn": "2026-12-28",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "Установка 28.12 на SE, VR и обоих тестовых экземплярах."
    },
    {
      "id": "BR-055",
      "goal": "Разделить неполноту активного профиля и недоступные ссылки отключённых модов. Проверить все профили VR Test.",
      "createdOn": "2026-12-28",
      "targetGameVersions": ["Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "571e032, 834419a"
    },
    {
      "id": "BR-056",
      "goal": "Запускать полный анализ совместимости через API Research без Research.cmd и дублирования движка. Сверить профили SE и VR без игры.",
      "createdOn": "2026-12-28",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-28",
      "status": "done",
      "evidence": "c4b8e48, 0f21c39"
    },
    {
      "id": "BR-057",
      "goal": "Перенести движок и тесты совместимости в Research, оставить в Autotest клиент Bridge. Сравнить результаты до и после.",
      "createdOn": "2026-12-29",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-29",
      "status": "done",
      "evidence": "8e2ef9a, 7e10960. Совпадение по 39 профилям."
    },
    {
      "id": "BR-058",
      "goal": "Объяснить расхождение статусов загрузок SE и VR, различать общую метку архива и фактическую установку в конкретном экземпляре.",
      "createdOn": "2026-12-29",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-29",
      "status": "done",
      "evidence": "c0453f0. Режим downloads, проверено 1114 архивов."
    },
    {
      "id": "BR-059",
      "goal": "Передать Foundation исследование и установку подходящих для SE и VR версий через Bridge.",
      "createdOn": "2026-12-29",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-29",
      "status": "done",
      "evidence": "Foundation подтвердил обновление RaceMenu SE, PLANCK и Physical Collision VR, отдельные Address Library. Проверены 93 файла."
    },
    {
      "id": "BR-060",
      "goal": "Закрепить частые коммиты, отправку проверенных блоков в рабочие ветки и запрет выпуска без согласия владельца.",
      "createdOn": "2026-12-29",
      "targetGameVersions": [],
      "completedOn": "2026-12-29",
      "status": "done",
      "evidence": "Общий AGENTS.md, Branches and releases"
    },
    {
      "id": "BR-061",
      "goal": "Добавить в MO2 отдельную кнопку анализа активного профиля с отчётом, сохранить тихий вызов агента и объяснить границы детерминированного анализа.",
      "createdOn": "2026-12-29",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-29",
      "status": "done",
      "evidence": "545eb3e, bf5c3b7"
    },
    {
      "id": "BR-062",
      "goal": "Обновить четыре установки и поручить Foundation оценить полноту и полезность окна в сравнении с API.",
      "createdOn": "2026-12-29",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-29",
      "status": "done",
      "evidence": "Проверены 29 постоянных профилей, 9589 строк. Получены замечания Foundation."
    },
    {
      "id": "BR-063",
      "goal": "Передавать очереди состояние загрузок, защищать MO2 от закрытия при скачивании и автоматически продолжать ожидание после завершения, включая поздние загрузки.",
      "createdOn": "2026-12-29",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-29",
      "status": "done",
      "evidence": "d37b5c2, 12bd11f, 8f23242, 36cbdc4"
    },
    {
      "id": "BR-064",
      "goal": "Согласованно обновить четыре Bridge, тестовые Autotest 0.6.4 и очередь 0.5.5. Проверить связку через реальные MO2 без запуска игр со стороны Bridge.",
      "createdOn": "2026-12-29",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-29",
      "status": "done",
      "evidence": "Восемь контрольных загрузок, защита закрытия и восстановление на SE и VR."
    },
    {
      "id": "BR-065",
      "goal": "Проверить автономность Research и подготовить выпуск без обязательной зависимости от очереди или Autotest.",
      "createdOn": "2026-12-29",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "Шесть режимов работают самостоятельно. Подтверждено 30.12."
    },
    {
      "id": "BR-066",
      "goal": "Выпустить 2.6.5 с двумя архивами на GitHub, синхронизировать develop и удалить ветку релиза.",
      "createdOn": "2026-12-29",
      "targetGameVersions": [],
      "completedOn": "2026-12-29",
      "status": "done",
      "evidence": "v2.6.5"
    },
    {
      "id": "BR-001",
      "goal": "Исключить смену профиля во время отложенного закрытия MO2 и сообщать клиентам о предстоящем закрытии.",
      "createdOn": "2026-12-30",
      "dateSource": "acfd5f0",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "evidence": "81c315c, 41e202c",
      "status": "done"
    },
    {
      "id": "BR-002",
      "goal": "Показывать в Research поставщика модели и совпадения по пути и исходному CRC32 в перекрытых и отключённых модах, включая BSA.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "evidence": "5e4cfd6, 6c03040, 44cd2a7",
      "status": "done"
    },
    {
      "id": "BR-003",
      "goal": "Установить обновлённые Bridge и Research на четыре контура и сверить результаты анализа моделей с реальной VFS через общую очередь.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "evidence": "44cd2a7. Проверены 34 профиля. В VR Simple и Nudity подтверждены все 378 поставщиков моделей с расхождениями.",
      "status": "done"
    },
    {
      "id": "BR-067",
      "goal": "Опубликовать на Nexus основной Bridge и опциональный Research 2.6.5 с описанием и чейнджлогом без упоминания очереди и Autotest.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "Nexus 194799. Исходная поставка заменена ревизией 2."
    },
    {
      "id": "BR-068",
      "goal": "Разобрать карантин Research, направить запрос в поддержку и проверить состав архива.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "Запрос отправлен 30.12. Конкретный триггер сканера площадкой не подтверждён."
    },
    {
      "id": "BR-069",
      "goal": "Убрать встроенный Python, использовать установленный CPython 3.11+ x64 и указать официальный источник в разделе установки. Сократить описание файла.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "49f36dc, 45c28dc, проверка страницы 30.12."
    },
    {
      "id": "BR-070",
      "goal": "Заменить архивы 2.6.5 на GitHub и Nexus, убрать прежние файлы в архив, вернуть 2.3.9 в Old files и оставить 2.3.8 и старше в архиве.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "v2.6.5-r2, файлы Nexus 871085 и 871086, проверка 30.12."
    },
    {
      "id": "BR-071",
      "goal": "Изучить одноимённый плагин Nexus Site 2061 и сопоставить назначение и протоколы.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "Сравнение TCP и HTTP от 30.12. Переименование не поручалось."
    },
    {
      "id": "BR-072",
      "goal": "Сопоставить настройки разрешений Nexus с MIT и совместить переключатели с полным текстом лицензии.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "Сохранены восемь разрешений и MIT, 30.12."
    },
    {
      "id": "BR-073",
      "goal": "Опубликовать снимки интерфейса Research на странице мода.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "Четыре изображения и подписи проверены в галерее Nexus 194799."
    },
    {
      "id": "BR-074",
      "goal": "Установить скачанную с Nexus ревизию 2 на все контуры после безопасного выхода из разрешённого экземпляра SE.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "376 файлов совпали, прочитаны 30 профилей."
    },
    {
      "id": "BR-075",
      "goal": "Разобрать оставшиеся ветки и очистить завершённые ветки с сохранением истории и правил разработки.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "e434dbc, синхронизация main и develop после 2.7.0."
    },
    {
      "id": "BR-076",
      "goal": "Упростить код Bridge и Research, объединить индексы, чтение ресурсов и проверки состояния, устранить повторные обходы и измерить скорость.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "41e202c. На пяти профилях VR время сократилось с 208,0 до 157,9 с."
    },
    {
      "id": "BR-077",
      "goal": "Пересмотреть сигнатуры API и интеграцию Autotest, сократить число запросов и объём ответов.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "b5bfd5e, 3a48bf3. Совместный снимок session и ping, выбор полей, причины отсрочки закрытия."
    },
    {
      "id": "BR-078",
      "goal": "Проверить и описать происхождение внешних компонентов, версии, интерфейсы и сборку поставки Bridge.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "c0eba26, 9682c23. Общие модули закреплены за исходниками. Драйвер отсутствует в Bridge."
    },
    {
      "id": "BR-079",
      "goal": "Согласовать требование DevBench 1.44.0 в API и на Nexus, проверку драйвера и пересборку зависимостей с владельцем Autotest.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "Выполнено в Skyrim Autotest 0.7.0, Nexus 194830. Проверены архивы клиента. Это не зависимости Bridge."
    },
    {
      "id": "BR-080",
      "goal": "Оставить внутреннюю инструкцию агента на английском и описать безопасный выход из блокирующего экземпляра MO2.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "12692b8"
    },
    {
      "id": "BR-081",
      "goal": "Установить первый кандидат 2.7.0 на четыре контура, проверить SE и VR через очередь и уточнить текст установки.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "c16e43e, 63a2015"
    },
    {
      "id": "BR-082",
      "goal": "Установить итоговый кандидат 2.7.0 на четыре контура и проверить с Autotest 0.7.0 в реальном MO2.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "41e202c, проверка 30.12."
    },
    {
      "id": "BR-083",
      "goal": "Описать изменения и выпустить Bridge и Research 2.7.0 на GitHub и Nexus с обоими архивами, синхронизировать ветки и убрать релизную ветку.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "v2.7.0, 41e202c, Nexus 194799"
    },
    {
      "id": "BR-084",
      "goal": "Проверить установку релизных файлов на всех стендах и исследовать задержку проверки Research на Nexus.",
      "createdOn": "2026-12-30",
      "targetGameVersions": [],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "408 файлов совпали. В архиве нет исполняемых библиотек. Nexus завершил проверку со статусом Safe to use."
    },
    {
      "id": "BR-085",
      "goal": "Проверить релиз на четырёх MO2 с установленными Autotest 0.7.0 и Launch Queue 0.6.0 без запуска игр.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "Проверка 30.12 по 32 профилям."
    },
    {
      "id": "BR-086",
      "goal": "Передать результаты Foundation и получить разбор проблем сборок с вариантами исправлений.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "status": "done",
      "evidence": "Foundation проверил VR poison VFX, Dos-Sashwench.osp и расхождения CRC моделей. Изменять сборки не поручалось."
    },
    {
      "id": "BR-087",
      "goal": "Вести в goals.md JSON-реестр целей с датами постановки, завершения и версиями игры.",
      "createdOn": "2026-12-31",
      "targetGameVersions": [],
      "completedOn": "2026-12-31",
      "status": "done",
      "evidence": "7a76f6b"
    },
    {
      "id": "BR-088",
      "goal": "Восстановить цели из истории чата, включая незавершённые, с указанием подтверждений и границ проверки.",
      "createdOn": "2026-12-31",
      "targetGameVersions": [],
      "completedOn": "2026-12-31",
      "status": "done",
      "evidence": "Сверка сообщений с 16 по 31 декабря, истории Git и результатов испытаний."
    },
    {
      "id": "BR-089",
      "goal": "Оценить возможность полного переноса Bridge и Research на C++.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "evidence": "Статический анализ 31.12.2026. 42 модуля Bridge и 25 Research, ещё три модуля из readers.lock.json. MO2 предоставляет нативный интерфейс через mo2::uibase, Research уже отделён процессом. Сборка и загрузка C++ не проверялись. https://github.com/ModOrganizer2/modorganizer-uibase"
    },
    {
      "id": "BR-090",
      "goal": "Перенести поставляемый код Bridge и Research на C++ без зависимости от Python на стороне пользователя.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "acceptance": "Оба компонента работают без Python-обёртки, встроенного интерпретатора и запуска CPython. Сохранены отдельная установка Research и работа Bridge без него. Скрипты сборки и тестирования вне поставки могут использовать Python.",
      "evidence": "Нативные поставки в dev/native-bridge. В основном архиве 31 файл, в опциональном Research 6. Для исполнения Bridge и Research не нужен Python. Проверены отдельная установка, добавление и удаление Research, загрузка DLL и работа в изолированных MO2 без загрузчика Python. Для внешних менеджеров могут действовать их собственные требования. В BR-095 зафиксирована проверка обоих архивов 2e28a60 на четырёх стендах."
    },
    {
      "id": "BR-091",
      "goal": "Проверить совместимость нативного плагина с MO2 на минимальном прототипе до переноса всей реализации.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "evidence": "9607d32, проверка описана в 33fdb7f, development/src/test/native/README.md. Через Launch Queue 0.6.0 в MO2 SE Test и VR Test с отключённым plugin_python подтверждены две команды меню, привязка установщика, настройки, 16/16 наблюдений VFS, штатный выход с кодом 0 и восстановление стендов. Рабочий API и установка архивов остаются в BR-094.",
      "parentId": "BR-090",
      "acceptance": "Зафиксировать версии SDK, Qt, MSVC и лицензии. На MO2 2.5.2 x64 с Qt 6.7.1 подтвердить регистрацию IPluginTool и IPluginInstallerSimple, отдельный пункт Research, доступ к VFS, настройкам и штатное завершение без Python-кода Bridge."
    },
    {
      "id": "BR-092",
      "goal": "Зафиксировать эталон поведения Python-версии для сопоставления с C++.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "parentId": "BR-090",
      "acceptance": "Сохранить воспроизводимые тесты HTTP, ошибок, авторизации, повторов, Unicode, длинных путей, JSON-отпечатков и отчётов. Включить поставщиков PG из 44cd2a7. Измерить время, память и задержки интерфейса на одинаковых входах.",
      "progress": "Эталон зафиксирован. Новые функции проверяются отдельно.",
      "evidence": "Сверки доступны в development/src/test/native на dev/native-bridge. Сравнение 51 профиля с показателями времени и памяти опубликовано в README этой папки. Повторная полная сверка через локальный HTTP и клиент Autotest на 5 SE, 5 VR, 4 SE Test, 24 VR Test дала совпадающий JSON. В тестах присутствуют исходники PG, стабильность VFS, ограничение 256/257, Unicode, длинные пути и таймер Qt."
    },
    {
      "id": "BR-093",
      "goal": "Перенести Research в отдельный процесс C++ с прежними режимами анализа.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "parentId": "BR-090",
      "acceptance": "Сверить saved, project, observe, generators, downloads и compatibility. Сохранить проверку входов, отмену, ограничения данных и обратные запросы observe. Согласовать единый источник логики для bridge_vfs, mo2_profile и pex_format с Autotest.",
      "progress": "Реальные MO2 SE и VR без Python. Сверены шесть режимов и активное окно Research, полный отчёт через клиент Autotest. 427da63 и 6292bdb. Сверка общих форматов с readers.lock сохраняется.",
      "evidence": "427da63–869536e, dev/native-bridge. Все шесть режимов в отдельных MO2 SE и VR, отказ при изменении входов, отмена и обратная сверка VFS. Для 38 текущих профилей четырёх контуров клиент Autotest 0.9.0 через тестовый HTTP-сервер получил те же полные отчёты, что у Python 44cd2a7. Контракт и таблицы получены из readers.lock, без Python в комплекте."
    },
    {
      "id": "BR-094",
      "goal": "Перенести сервер и операции Bridge на C++ с сохранением внешнего API и поведения MO2.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "parentId": "BR-090",
      "acceptance": "Проверить чтение и изменения, FOMOD, работу с профилями и программами, VFS, защиту от закрытия при загрузках, журнал операций, локализацию и интерфейс Research. Сохранить разделение работы Qt и фоновых потоков.",
      "progress": "В 2e28a60 сверены 62 маршрута C++. Сохранены 58 прежних, добавлены чтение состояния среды, подготовка, подтверждение сохранений и восстановление.",
      "evidence": "В dev/native-bridge перенесены обработчики API, включая защищённое завершение, FOMOD, пользовательский интерфейс Research и управление средой. Настоящие отдельные MO2 SE и VR, клиент Autotest, все шесть режимов, поставщики и поиск CRC проверены в ходе переноса. Запросы к Nexus проверялись на локальных подстановках. Дополнения e8e24bc проверены автономно. Проверка точных архивов на четырёх контурах завершена в BR-095. Сверка списка маршрутов не означает живого испытания каждого параметра."
    },
    {
      "id": "BR-095",
      "goal": "Проверить переход на нативные архивы Bridge и Research и совместимость со смежными инструментами.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "parentId": "BR-090",
      "acceptance": "Сверить чистую установку и обновление с сохранением настроек без двойной регистрации. На четырёх контурах через общую очередь сравнить отчёты всех профилей и показатели с эталоном, проверить клиент Autotest и возврат к прежней версии. Обновить инструкции и требования к зависимостям по фактическим результатам.",
      "progress": "Проверена сборка 2e28a60, 0.0.0-native. SHA-256 Bridge 47910ac0ebae3189894df82166f25702d05177ba5a259c3d23f5312dc5a2c9a3 и Research dc0f9da927814788a840f4d4f3806f7f489175258d80e62aea1a0fe4638da08a. Проверены чистая установка, обновление с сохранением настроек, отдельная установка и удаление Research, откат. Реальные MO2 2.5.2 через Launch Queue 0.6.0, шесть режимов на каждом. Клиент Autotest 0.9.0 получил полные отчёты 5 SE, 5 VR, 4 SE Test и 25 VR Test. Воспроизведённые отчёты 44cd2a7 и нативные совпали после нормализации путей и JSON. От публичной 2.7.0 отличаются только дополнениями ParallaxGen. На четырёх экземплярах подтверждён возврат всех 102 файлов прежней поставки, настроек и профилей. Методика и ограничения в development/src/test/native/README.md ветки dev/native-bridge. Игру не запускали."
    },
    {
      "id": "BR-096",
      "goal": "Изучить тихий запуск внешних инструментов из Bridge без активации окон и перехвата фокуса, начиная с распаковки при установке мода.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "acceptance": "Воспроизвести краткое появление окна распаковки и определить его владельца — MO2, плагин или внешний процесс. Для каждого инструмента указать доступный способ тихого запуска и ограничения. На SE и VR отследить события смены активного окна за всю установку, включая короткие переключения. Проверить сохранение фокуса в стороннем приложении, целостность установки, доступность ошибок и обработку запросов, требующих участия пользователя.",
      "additionalScope": "CLAW сообщил о всплывающих окнах при установке трёх ZIP на четырёх MO2. Разделить preview, установку и verify, проверить обычный установщик и companion. Сохранить диалоги, требующие решения пользователя. Подсчёт повторных распаковок указан в BR-104.",
      "evidence": "ecbed75. Подтверждены окно распаковки MO2 и активация основного окна при сообщении об успехе. Внешний 7-Zip запускается без консоли. В C++ адресно исключена активация штатного прогресса и сообщения об успехе, сохранены вопросы, ошибки и запросы паролей. На SE и VR по две серии из пяти образцов, 806 проверок файлов на каждую редакцию, смены фокуса не было. Отдельный Windows OperationStatusWindow при отсутствии archives.txt и окна сторонних программ не покрываются этой гарантией."
    },
    {
      "id": "BR-097",
      "goal": "Подготовить MO2 ApI Bridge и Research на общей странице Nexus Mods 194799 к участию в Donation Points (Opt-in).",
      "createdOn": "2026-12-31",
      "targetGameVersions": [],
      "completedOn": "2026-12-31",
      "status": "done",
      "result": "По поручению владельца уточнены AI disclosure и File credits для 2.7.0. Nexus Mods подтвердил Opt-in на странице 194799 и в Mod Rewards, доля автора 100%.",
      "acceptance": "Сверить происхождение кода и материалов обоих архивов и страницы, включая три модуля из Skyrim Autotest, обложку и скриншоты. Подтвердить права на коммерческое использование или явное разрешение на DP для сторонних материалов, сохранить лицензии и указать источники. Сверить теги и описание роли ИИ с актуальными правилами Nexus. Устранить выявленные несоответствия и проверить доступность Opt-in в Mod Rewards. Решение о включении и подтверждение условий аккаунта оставить владельцу.",
      "sources": ["https://help.nexusmods.com/article/68-donation-points-system-terms-of-service", "https://help.nexusmods.com/article/180-ai-policy-changes-2026", "https://www.nexusmods.com/skyrimspecialedition/mods/194799"]
    },
    {
      "id": "BR-098",
      "goal": "Перенести в нативный Bridge общий протокол подготовки и восстановления игровой среды для Skyrim Autotest.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "Skyrim Autotest, поручение владельца",
      "acceptance": "Реализовать GET /environment и POST /environment/prepare, /environment/restore. Взаимно проверить instance, boot, профиль, PID, runtime, operationId и leaseId. Разрешать запуск только после доказанной готовности. Обеспечить восстановление до закрытия и смены профиля, отказ при чужом владении, устаревших данных и неоднозначном исходе. Проверить клиент Autotest без второго анализатора состояния.",
      "evidence": "518f33e, 8c3eed8, b6e19f1, 24d56d0, 5672926. Реальные изолированные MO2 SE и VR через очередь, клиент Autotest до 8737659, вместо SKSE отдельная испытательная программа. Проверено состояние restoring. Игровые выходы и восстановление после аварии не проверены.",
      "progress": "В a906460 автономно проверены потеря ответа, повторное чтение и отказ при изменении INI, приоритета или поставщика. В 2e28a60 клиент Autotest 7104935 отдельно от штатного игрового исполнителя подтвердил prepare, verify и restore по HTTP на всех четырёх контурах, включая контроль отказов на пользовательских данных и положительные проверки на копиях. В изолированных MO2 программа для проверки дважды запускалась по одной аренде, чужие операции и изменённые входы блокировались. Полный игровой цикл и аварийный выход за рамками этой проверки."
    },
    {
      "id": "BR-099",
      "goal": "Проверить и перенести поддержку Root Builder 5.1.1, готовой сборки без менеджера корня и режимов SE и VR.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "Skyrim Autotest",
      "parentId": "BR-098",
      "acceptance": "Сохранить проверки se-passive и vr-copy, конфигурации, контрольных сумм SKSE и источников Root, включая Overwrite. Для виртуального VR проверять штатный openvr_api.dll, для шлема сохранять выбранный маршрут. Проверять изменения после выхода, прерывание запроса и повторное чтение результата. Общие установки не менять при разработке.",
      "progress": "Оригинальный Root Builder 5.1.1 из 707262 и готовая сборка без менеджера проверены в отдельных MO2 SE и VR. В 2e28a60 пустой временный Overwrite позволил проверить se-passive при занятом исходном Overwrite. Оба VR отказались менять существующее развёртывание. На частном корне проверены 101 файл для vr-hardware и 18 для vr-virtual, штатный openvr_api.dll и отсутствие конфликтующих путей OpenComposite. Подтверждены отказ при изменении файлов, возврат после выхода тестовой программы и неизменность действующего развёртывания из 101 файла. При повторном запросе Bridge возвращает готовый результат без нового запуска. Потеря ответа смоделирована автономно при подтверждении контрольной точки сохранений."
    },
    {
      "id": "BR-100",
      "goal": "Интегрировать RootDNA с C++ Bridge по фактической структуре скачанного пакета.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "Skyrim Autotest",
      "parentId": "BR-098",
      "acceptance": "Проверить отдельно версию архива и версию плагина. Учесть определения конкретного профиля, точные пути, манифест, тип и назначение ссылок, конфликты, резервные копии, стороннее владение и взаимодействие с Root Builder. Сверить поведение при наличии и отсутствии File Watchdog.",
      "progress": "Архив 836534 версии 1.2, плагин 2.0.0. В 59ae6e7 и a906460 проверены контрольные суммы, манифест и конфликты. В 2e28a60 на отдельных MO2 SE и VR с File Watchdog и без него проверены определение, развёртывание и снятие реальной ссылки штатным кодом RootDNA, привязка профиля, занятость и чужой владелец. При одновременном наличии каталога Root Builder сам RootDNA отказал в просмотре и развёртывании. Bridge не подтвердил готовность без манифеста и вернул профиль."
    },
    {
      "id": "BR-101",
      "goal": "Интегрировать File Watchdog с C++ Bridge и отделить его работу от работы RootDNA.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "Skyrim Autotest",
      "parentId": "BR-098",
      "acceptance": "Проверить профили и маршруты вывода, привязку временного каталога, обработку завершения программ, признаки незавершённого переноса и конкурирующих операций. Сохранить пользовательские файлы и исключить повторную сортировку. Проверить самостоятельный и совместный режимы.",
      "progress": "Архив 860221 обозначен 4.3.1, внутренний package_daddy.package.json указывает 4.1.3. В отдельных MO2 SE и VR проверены маршруты, блокировки, незавершённая операция, сохранность прежнего вывода и совместные режимы с каждым менеджером. У штатной кнопки MO2 2.5.2 File Watchdog перенёс контрольный файл по профилю в обеих редакциях. В 2e28a60 при двух асинхронных вызовах /run в каждой редакции MO2 не передал onFinishedRun. При отдельном ожидании в SE имя программы пустое. Bridge сохраняет оставшийся вывод и аренду, требует восстановления и не повторяет чужую сортировку. Последующая реализация и проверка автоматической сортировки через /run описаны в BR-125."
    },
    {
      "id": "BR-102",
      "goal": "До разработки приложения изучить существующие расширения и штатные возможности Vortex.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "Владелец",
      "acceptance": "Составить обзор с источниками, версиями и лицензиями. Оценить расширения Skyrim SE и VR, активацию профилей, сортировку, установку, конфликты, доступ к развёрнутым файлам, API автоматизации и прототип Skyrim Autotest. Отметить, что подключать, что переиспользовать и какие пробелы остаются.",
      "evidence": "dev/vortex-assessment d317cf6, architecture/vortex-assessment.md. Изучены Vortex 2.9.1, API 1.0.0, механизмы развёртывания, профили и LOOT. Проверены 2 SHA-256 и 17 версий из 122 каталогов. Сопоставлены vortex-mcp, VEMO, Mod List Exporter и прототип Autotest 2bfbf4a. Сторонние расширения не устанавливались."
    },
    {
      "id": "BR-103",
      "goal": "Оценить отдельную поставку для Vortex с общим кодом C++ и Research.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "Владелец",
      "acceptance": "После BR-102 сопоставить отдельное приложение, расширение и их связку. Разделить общий анализ и специфические функции менеджеров. Определить достоверный источник состояния, ограничения доступа и правила при неполном развёртывании. Отдельно принять решение о реализации по результатам исследования.",
      "evidence": "dev/vortex-assessment d317cf6. Сопоставлены файловый анализатор, существующий MCP, собственное расширение и связка с отдельным процессом C++. Предложено сначала проверить доступное чтение MCP, для работы с приложением оставить небольшой адаптер Vortex и общий анализ в отдельном процессе. Установочные комплекты независимы. Вопрос о разработке продукта остаётся за владельцем."
    },
    {
      "id": "BR-104",
      "goal": "Сократить повторную распаковку архивов при установке через Bridge.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "CLAW",
      "parentId": "BR-096",
      "acceptance": "Проследить /install/preview, /install и /install/verify включая штатный вспомогательный плагин. Проверить повторное использование доказательств при неизменном архиве и выборе компонентов. При подмене файла, состава или параметров отклонять устаревший результат. Не пропускать проверку установленных файлов и источника.",
      "evidence": "1b14ad5–ecbed75. Кэш сведений о составе и контрольных сумм привязан к идентификаторам, SHA-256 архива и архиватора. Дочитываются только недостающие элементы. При неизменном выборе после preview в install и verify не потребовалось повторно извлекать файлы для контроля. Подмена при прежних размере и времени отклонена. Фактические файлы, источник и запись загрузки проверяются повторно."
    },
    {
      "id": "BR-105",
      "goal": "Сгруппировать неразличимые строки Research и выделить значимые отличия от базовой сборки.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim-Foundation",
      "dateSource": "31.12 принято в реестр по просьбе владельца. Ранее предложено при проверке Research.",
      "kind": "proposal",
      "acceptance": "Разделить ошибки, предметные действия и повторяющиеся наблюдения базы. Для каждой группы показать число строк, FormID, класс, метод или путь и доступ ко всем элементам. Не терять записи из API."
    },
    {
      "id": "BR-106",
      "goal": "Проверить и расширить поиск по всем доказательствам Research.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim-Foundation",
      "dateSource": "31.12 принято в реестр по просьбе владельца. Ранее предложено при проверке Research.",
      "kind": "proposal",
      "acceptance": "Искать по FormID, плагину, пути, источнику, классу, методу, свойству и цели внутри записи. Вывести счётчик фильтра и предоставить доступ ко всем проблемным ID, включая 14 записей VR poison VFX.esp."
    },
    {
      "id": "BR-107",
      "goal": "Улучшить объяснения диагнозов и рекомендации Research на языке MO2.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim-Foundation",
      "dateSource": "31.12 принято в реестр по просьбе владельца. Ранее предложено при проверке Research.",
      "kind": "proposal",
      "acceptance": "Показывать последствия, безопасный следующий шаг и границы уверенности. Различать чтение, успешный разбор, прогноз и наблюдение. Сохранить исходные данные JSON в карточке и доступ к ним через API."
    },
    {
      "id": "BR-108",
      "goal": "Показывать связь между VMAD, требуемыми функциями и конкретными копиями PEX.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim-Foundation",
      "dateSource": "31.12 принято в реестр по просьбе владельца. Ранее предложено при проверке Research.",
      "kind": "proposal",
      "acceptance": "Показывать все методы записи, выбранный поставщик, его основание и альтернативы. Свести связанные missing_script и missing_fragment_script без потери примеров. Проверить TIF__00060C8B, у которого две разные копии по отдельности содержат разные методы."
    },
    {
      "id": "BR-109",
      "goal": "Отличать условные интеграции скриптов от обязательных зависимостей.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim-Foundation",
      "dateSource": "31.12 принято в реестр по просьбе владельца. Ранее предложено при проверке Research.",
      "kind": "proposal",
      "acceptance": "Для PPB и SeverActions проверить ветвление по наличию плагина и неполноту статического анализа. Отмечать условность только при достаточных доказательствах. Не считать само наличие статического вызова доказательством ошибки."
    },
    {
      "id": "BR-110",
      "goal": "Сопоставлять отсутствующие ARMA с проигравшими и отключёнными вариантами плагинов.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim-Foundation",
      "dateSource": "31.12 принято в реестр по просьбе владельца. Ранее предложено при проверке Research.",
      "kind": "proposal",
      "acceptance": "Указывать имя и поставщика победившей записи, происхождение цели и наличие формы в других вариантах. Проверить HalfKhajiitPawsPatch, варианты 02 и 04, формы 005902 и 00AA08. Отмечать гипотезу несовпадения версий без автоматической замены мастера."
    },
    {
      "id": "BR-111",
      "goal": "Добавить устойчивые идентификаторы замечаний Research и сравнение проверок.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim-Foundation",
      "dateSource": "31.12 принято в реестр по просьбе владельца. Ранее предложено при проверке Research.",
      "kind": "proposal",
      "acceptance": "Показывать изменения по профилям, версиям, DLL и поставщикам, охват и непроверенный объём. Различать контрольные профили с одинаковыми счётчиками и разными DLL. Учитывать редакцию игры и источник данных."
    },
    {
      "id": "BR-112",
      "goal": "Уточнить проверку SPID по фактической версии и расположению конфигурации.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim-Foundation",
      "dateSource": "31.12 принято в реестр по просьбе владельца. Ранее предложено при проверке Research.",
      "kind": "proposal",
      "acceptance": "Разделять неподходящий каталог, неактивную цель и выход локального FormID за диапазон. Проверить примеры VR Poison Effects и Modesty Personality. Не изменять плагины и сохранения."
    },
    {
      "id": "BR-113",
      "goal": "Сверять результаты генераторов с активностью связанных плагинов и ресурсами за пределами манифеста.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim-Foundation",
      "dateSource": "31.12 принято в реестр по просьбе владельца. Ранее предложено при проверке Research.",
      "kind": "proposal",
      "acceptance": "Проверять ссылки на NIF из _pgpatcher_dups, состояние PG_1, связанные ACTI и настройки Seasons/DynDOLOD с отключёнными мастерами. Показать изменения геометрии отдельно от совпадений CRC, не советовать включение без проверки конфликтов."
    },
    {
      "id": "BR-114",
      "goal": "Различать дефект проекта BodySlide и реально отсутствующий ресурс брони.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim-Foundation",
      "dateSource": "31.12 принято в реестр по просьбе владельца. Ранее предложено при проверке Research.",
      "kind": "proposal",
      "acceptance": "Сопоставлять OutputPath и OutputFile в OSP с фактическими путями ARMA, наличием NIF и их текстурами. Отдельно показывать ошибки XML и состояние связанного ESP. Проверить Dos-Sashwench и отличия между Foundation и Nudity."
    },
    {
      "id": "BR-115",
      "goal": "Уточнить происхождение изменившихся исходников ParallaxGen при различиях версий архивов.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim-Foundation",
      "parentId": "BR-002",
      "dateSource": "31.12 принято в реестр по просьбе владельца. Ранее предложено при проверке Research.",
      "kind": "proposal",
      "acceptance": "Разделять текущего победителя, совпавших поставщиков в установленных слоях и проверенные варианты другой версии архива. Учитывать прогноз порядка BSA и случаи, когда текущая версия отличается от исторической. Сохранить проверку каждого выхода по CRC."
    },
    {
      "id": "BR-116",
      "goal": "Создать отдельный экземпляр Vortex для испытаний с независимыми данными.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "Владелец",
      "acceptance": "Разместить тестовый экземпляр и его пользовательские данные, скачивания, размещение модов и журналы отдельно на D. Проверить, что не захватывается основной процесс, не затрагиваются настройки, привязки, профили, сохранения и установка игр пользователя. Указать точный способ повторного запуска и границу изоляции.",
      "evidence": "dev/vortex-assessment 06176e9. В Local/BridgeVortex/instance создано отдельное хранилище Vortex 2.9.1, свои загрузки, каталоги размещения SE/VR и журналы. Повторно прочитаны пять настроек, не изменились регистрации NXM и проверенные данные. Порядок повторения в Local/BridgeVortex/README.ru.md. Проверен изолированный режим команд настройки. Графический интерфейс и развёртывание игры не запускались."
    },
    {
      "id": "BR-117",
      "goal": "Показывать текущий выбор программы в меню MO2 отдельно от совпадения списка.",
      "status": "done",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "createdOn": "2026-12-30",
      "completedOn": "2026-12-30",
      "source": "CLAW",
      "dateSource": "Дата подтверждённой реализации. Поручение передано через CLAW.",
      "evidence": "3c67e8a. Поле selectedProgram. Перенос проверен в MO2 SE и VR 31.12."
    },
    {
      "id": "BR-118",
      "goal": "Отличать подтверждённо отсутствующий плагин в FOMOD от неизвестного состояния.",
      "status": "done",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "createdOn": "2026-12-30",
      "completedOn": "2026-12-30",
      "source": "CLAW",
      "dateSource": "Дата подтверждённой реализации. Поручение передано через CLAW.",
      "evidence": "4bdac94. Сохранение этого поведения в C++ относится к BR-094."
    },
    {
      "id": "BR-119",
      "goal": "Проверить переносимость функций Bridge между поддерживаемыми играми MO2 без запуска игр, включая игры, которых нет у владельца.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Starfield", "Fallout 4", "Skyrim LE", "Skyrim SE", "Skyrim AE", "Skyrim VR", "Oblivion", "Fallout 3", "Fallout New Vegas"],
      "completedOn": "",
      "status": "open",
      "source": "Владелец",
      "acceptance": "Составить матрицу по каждой игре и группе методов. Отделять совместимость API и имитацию IOrganizer от загрузки настоящего плагина игры в MO2, работы с реальным профилем и проверки в самой игре. Проверить правила имён, архивов, структуры каталогов, порядка загрузки и форматов. Для отсутствующих игр использовать синтетические данные и доступные плагины. Не выдавать частичное покрытие за проверку запуска. Отдельно указать ограничения Research.",
      "progress": "0e53c58. В development/src/test/native/README.md матрица восьми адаптеров на четырёх наборах DLL. Проверены загрузка DLL до инициализации, синтетические профили, приоритеты и отказ неподдерживаемого анализа. Полная инициализация для других игр, игровые форматы BA2 и реальные профили вне SE и VR не подтверждены."
    },
    {
      "id": "BR-120",
      "goal": "Передать Bridge полное управление одноразовым тестовым профилем и итоговую проверку VFS для Autotest.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "Skyrim Autotest",
      "parentId": "BR-098",
      "acceptance": "Один prepare создаёт копию без пользовательских сохранений, проверяет исходные списки, локальные настройки и сохранения, параметры SE и виртуального VR, активирует профиль, сверяет пути, поставщиков и SHA-256 в VFS. Связать результат и последующий запуск с одной арендой. При restore вернуть прежний профиль и убрать только собственную копию. При неопределённости оставить доказательства для адресного восстановления.",
      "evidence": "518f33e, 24d56d0, 5672926. В выделенных MO2 SE и VR подготовка нового профиля через клиент Autotest, привязка VFS к аренде, повторные запуски безвредной программы, возвращение оригинала и отказ при изменённых входах прошли. Чужой файл заблокировал очистку до адресного восстановления. Дополнительные сценарии остаются отдельной целью BR-121. В f907135 исправлено сравнение имён обязательных мастеров SE. В 2e28a60 штатная запись списков MO2 до фиксации хешей устранила ложный отказ при повторном запуске. Последующее изменение даже комментария по-прежнему обнаруживается.",
      "clarification": "По уточнению владельца от 02.01.2027 жизненным циклом копии управляет Autotest через функции Bridge. Создание, активация, проверка и адресное удаление в MO2 остаются на стороне Bridge. Передача результатов описана в BR-129."
    },
    {
      "id": "BR-121",
      "goal": "Выделить отдельные возможности управляемой подготовки специальных тестов.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "",
      "status": "open",
      "source": "Skyrim Autotest",
      "parentId": "BR-098",
      "kind": "proposal",
      "acceptance": "Согласовать со Skyrim Autotest разрешённые источники и контрольные суммы пары ESS и SKSE, проверку отображения сохранений, снимки экрана, калибровку виртуального VR, изменения набора модов в копии и размещение тестовых плагинов. Исключить произвольную запись по путям из HTTP. Не предлагать неподдерживаемый сценарий как готовый.",
      "progress": "В a906460 реализованы отдельные возможности для пары ESS и SKSE исходного профиля, новых сохранений с контрольными точками, сокращения набора модов SE, зарегистрированных DLL и калибровки виртуального VR, снимков и режима двух контроллеров. На автономном HTTP проверены совместные сценарии с повторной авторизацией, архивированием и возвратом. Клиент Autotest 7104935 использован для поддерживаемых им опций. Для снимков и двух контроллеров использованы прямые HTTP-запросы. В 2e28a60 реальные изолированные MO2 прошли проверку тестовых пар, VFS двух зарегистрированных файлов, повторного запуска программы, двух контрольных точек и архива. Проверены применение калибровки только в чистой копии VR, защита старого снимка и параметры виртуальных контроллеров. Клиент 7104935 ещё не поддерживает два последних сценария, их проверяли прямыми вызовами API Bridge. В e48c353 второе хранилище Bridge заменено передачей пар клиенту по BR-129. Подтверждены создание и загрузка собственных сохранений в SE и виртуальном VR. Отдельно остаются игровые проверки импортированной пары, захвата кадра и поведения контроллеров."
    },
    {
      "id": "BR-122",
      "goal": "Описать структуру нативной версии приложения с учётом пожеланий по MO2, Research, Autotest, тихой установке, Vortex и другим играм.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Starfield", "Fallout 4", "Skyrim LE", "Skyrim SE", "Skyrim AE", "Skyrim VR", "Oblivion", "Fallout 3", "Fallout New Vegas"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "Владелец",
      "acceptance": "Определить поставки, общие исходники, границы менеджеров и игровых правил, владение сеансом и восстановление. Отделить предложения от проверенной реализации.",
      "evidence": "8f59c65, architecture/native-design.ru.md. Ссылки на исходники и проверки сверены. Описание не заменяет проверку поставок."
    },
    {
      "id": "BR-123",
      "goal": "Убрать повторные запросы о закрытии свободного MO2 у чатов проекта, включая CLAW. Разделить подтверждение простоя в Bridge и полномочия на закрытие.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "Владелец",
      "acceptance": "Отдельно описать блокировку очереди чужим простаивающим MO2. Учитывать уже выданное разрешение, запускать только штатное закрытие проверенного экземпляра, исключить ручные тесты, чужую заявку, передачу, фоновые операции, диалоги, задания, загрузки и неопределённость. Не повторять запрос при неясном исходе. После выхода продолжать с прежним билетом. Довести правило до CLAW и Skyrim Autotest.",
      "evidence": "В общем AGENTS.md проекта закреплено постоянное разрешение для простаивающих MO2 SE Test и VR Test, когда они блокируют порученную задачу. Для чужого игрового сеанса нужно отдельное согласие на этот сеанс. Правило передано CLAW и Skyrim Autotest. В dev/native-bridge cf8620a согласованы руководство агента, API и архитектура. Защита загрузок, операций и ручных сеансов сохранена."
    },
    {
      "id": "BR-124",
      "goal": "Поставлять в самом Bridge отдельную инструкцию для ИИ-агентов на английском, в том числе о штатном закрытии простаивающего MO2 без повторного согласования.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-31",
      "status": "done",
      "source": "Владелец",
      "acceptance": "Включить AGENTS.md в основной архив и показать, как прочитать его через API без репозитория и Research. Объяснить различия между разрешёнными тестовыми экземплярами и чужими игровыми сеансами. Указать условия блокировки, безопасную последовательность закрытия и продолжение по тому же билету очереди. Проверить доступ, состав архива и чтение на настоящем MO2.",
      "evidence": "cf8620a, 9c09182. В основном архиве отдельный AGENTS.md на английском. GET /help?topic=agents согласован с файлом и capabilities.agentHelp, проверены чтение и отказы в изолированном MO2 VR и на автономном HTTP без Research. Инструкция учитывает постоянное разрешение только для согласованных тестовых экземпляров."
    },
    {
      "id": "BR-125",
      "goal": "Обеспечить штатную сортировку File Watchdog при запуске через /run и подтвердить её на реальных MO2 SE и VR через общую очередь без запуска игр.",
      "createdOn": "2026-12-31",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2027-01-01",
      "status": "done",
      "source": "Владелец",
      "parentId": "BR-101",
      "acceptance": "Сохранить подтверждение запуска, дождаться завершения наблюдаемых процессов, использовать штатные команды File Watchdog. Подтвердить маршруты, журнал, содержимое, работу в обычном профиле и временной копии, отсутствие повторного переноса и сохранность чужих файлов.",
      "evidence": "dev/native-bridge 41bb450. Проверены MO2 2.5.2 и File Watchdog 4.3.1 с программой-стендом через Launch Queue 0.6.0. По восемь изолированных сессий на SE и VR. Сверены 120 из 120 файлов в 24 партиях. Проверены Overwrite, Runtime Staging, смешанный вывод, пустой результат, конфликты, повторы, контроль без плагина, Autotest 7104935 и отдельные сочетания с RootDNA и Root Builder. Игры и настоящие загрузчики SKSE не запускались. Доказательства в Builds/MO2-ApI-Bridge/native/41bb450/LIVE.ru.md и checks.json."
    },
    {
      "id": "BR-126",
      "goal": "Подготовить совместный выпуск нативных Bridge и Research 3.0.0 с проверкой интеграции Skyrim Autotest.",
      "createdOn": "2027-01-01",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "2027-01-02",
      "status": "done",
      "acceptanceReport": "Bridge 7d09da5, Autotest 30efcc5, Queue c999995. SE и VR без менеджера корня, с Root Builder и с RootDNA + File Watchdog. 12 выходов 0, 12 пар сохранений, 69 проверок VFS. Builds/Skyrim-Autotest/0.10.0/30efcc5-c999995/acceptance.json. Выпуск разрешён владельцем. GitHub v3.0.0, оба тестовых стенда обновлены. Завершение публикации Nexus передано владельцу.",
      "source": "Владелец",
      "acceptance": "Собрать оба архива, проверить обновление с 2.7.0, автоматическое обнаружение и управление тестовой средой штатным клиентом SE и VR. Зафиксировать границы проверок и получить одобрение выпуска.",
      "evidence": "2027-01-02. Кандидат 358ecf1, оба архива воспроизводимы. Проверены обновление с 2.7.0 с откатом, установка 37 файлов на каждом из четырёх MO2 и 40 профилей через Research. Совместные запуски с клиентом Skyrim Autotest 1b66537d50 через очередь 0.6.0 прошли в QASmoke на SE Test и RealmLorkhan с виртуальным шлемом на VR Test. Исходные сохранения и настройки DevBench возвращены без изменений. После приёмки восстановлен опубликованный Autotest 0.9.0, его connect не распознаёт нативный Bridge автоматически. Подробности и границы проверки в Builds/MO2-ApI-Bridge/3.0.0/358ecf1/ACCEPTANCE.ru.md и acceptance.json. Следующий кандидат e48c353 с Autotest 8a3b60de46 проверен временно на SE Test и VR Test. Режим агента прошёл в прогонах 20270102-032554-34d36f и 20270102-032056-a634d3. Загрузки до и после перезапуска подтверждены в BR-129. Исходные установки 358ecf1 возвращены. Приёмка e48c353 не включает повторную установку на два игровых экземпляра и не означает разрешения на выпуск."
    },
    {
      "id": "BR-127",
      "targetRelease": "3.1.0",
      "goal": "В следующем после 3.0.0 выпуске подготовить отдельное приложение для Vortex с общим кодом Research.",
      "createdOn": "2027-01-01",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "2027-01-02",
      "status": "done",
      "source": "Владелец",
      "acceptance": "Использовать выводы BR-102 и BR-103 и отдельный стенд BR-116. Проверить получение состояния через расширение Vortex, анализ общим ядром C++ и независимую поставку без зависимости от MO2.",
      "evidence": "Для Vortex 2.9.1 подготовлены расширение и приложение Windows x64. Установка ZIP и запуск анализа в отдельных экземплярах SE и VR проверены без библиотек MO2. Условия поставки Qt описаны рядом с приложением."
    },
    {
      "id": "BR-128",
      "goal": "Отделить изменяемые данные Bridge и результаты Autotest от установленных файлов и игрового контента.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "2027-01-02",
      "status": "done",
      "source": "Владелец",
      "parentId": "BR-126",
      "acceptance": "Вынести рабочие данные Bridge за пределы plugins. Хранить результаты Autotest в выбранном внешнем каталоге. Исключить Overwrite из путей постоянного хранения и не переносить пользовательские данные без разрешения.",
      "evidence": "eb9dcba и 8c9cc55. Для переносного MO2 путь <MO2>/runtime/MO2ApIBridge задан в plugins/mo2aibridge/runtime-layout.json. Bridge проверяет пересечения с контентом. Клиент Autotest сохраняет результаты в <runtime>/runs/<runId>. Совместная проверка путей и обновления с откатом описана в Builds/MO2-ApI-Bridge/3.0.0/e48c353/offline-validation.json. Новая схема относится к кандидату, старые файлы установленных версий не удаляются."
    },
    {
      "id": "BR-129",
      "goal": "Передать Autotest управление временными профилями через Bridge и хранение проверенных пар ESS и SKSE.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "2027-01-02",
      "status": "done",
      "source": "Владелец",
      "parentId": "BR-120",
      "acceptance": "Autotest выбирает донора и имя копии, запрашивает подготовку, подтверждает контрольные точки и сохраняет пары в runs/<runId>/saves. Bridge сверяет квитанцию и удаляет только свою копию по запросу восстановления. При несовпадении сохранить данные для разбора. Проверить загрузку в одном процессе и после перезапуска на SE Test и VR Test, затем verify-load без временного профиля.",
      "progress": "d826926, 8c9cc55, 91a8770 и e48c353. В client-save-pairs/2 нет второго архива Bridge. Проверены неполная пара, потеря ответа, неверная квитанция, подмена, повторное чтение и возврат временного plugins.txt по точному хешу. Ранние попытки и причины остановки отражены отдельно от итоговых результатов.",
      "evidence": "Совместная проверка e48c353 и клиента 8a3b60de46 через общую очередь 0.6.0. Прогоны 20270102-032330-51c987 и 20270102-031827-77345c. В SE Test и VR Test подтверждены две загрузки на издание, смена процесса, неизменность исходных настроек и сохранений, сверка восьми файлов по размерам и SHA-256, контрольные точки и квитанции. После возврата профилей независимый вызов verify-load из переносимого пакета подтвердил шаги 5 и 7 в каждой редакции. Подробности в Builds/MO2-ApI-Bridge/3.0.0/e48c353/ACCEPTANCE.ru.md и acceptance.json."
    },
    {
      "id": "BR-130",
      "goal": "Управлять запуском, повторным запуском и восстановлением напрямую через API Bridge без внешнего исполнителя Autotest.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "2027-01-02",
      "status": "done",
      "source": "Поручение владельца через чат Skyrim Autotest",
      "parentId": "BR-126",
      "acceptance": "Проверить на изолированных SE и VR потерю первого ответа, поиск операции по клиентскому ID, подтверждение дочернего процесса по времени создания и образу, контрольные точки и возврат. При смене сессии или неопределённости исключить автоматическое присвоение процесса и повторную отправку. Включить проверенный пример для модели.",
      "evidence": "5c36ade, b6a46b1, eeee1ef, 9b27c03, 6eb87a4 и 1126ff3. Пример в development/docs/native-api.md проверен на изолированном HTTP-сервере с настоящими процессами-заглушками. В SE, VR с настройками физического шлема и виртуальном VR отброшены и восстановлены только через GET все 27 ответов на POST. Проверены девять запусков с привязкой к PID, точному времени создания и образу, выход загрузчика перед дочерним процессом, два подтверждения сохранений на каждый режим, возврат профилей и отказ при неверных параметрах сеанса, операции или аренды. Отдельная проверка без сохранений читает JSON прямо из инструкции. Без MO2 и игр."
    },
    {
      "id": "BR-131",
      "goal": "Согласовать нативный Bridge 3.0.0 с Autotest 0.10.0 и Launch Queue 0.7.0 на C++.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "2027-01-02",
      "status": "done",
      "acceptanceReport": "Bridge 7d09da5, Autotest 30efcc5, Queue c999995. SE и VR без менеджера корня, с Root Builder и с RootDNA + File Watchdog. 12 выходов 0, 12 пар сохранений, 69 проверок VFS. Builds/Skyrim-Autotest/0.10.0/30efcc5-c999995/acceptance.json. Выпуск разрешён владельцем. GitHub v3.0.0, оба тестовых стенда обновлены. Завершение публикации Nexus передано владельцу.",
      "source": "Поручение владельца через чат Skyrim Autotest",
      "parentId": "BR-126",
      "acceptance": "Проверить статусы резерва, программ, диалогов, Research, загрузок и закрытия. Согласовать подтверждение принадлежности сеанса отдельному модулю SKSE без передачи ему токена. Проверить DevBench 1.46.0. Завершить совместную приёмку на обоих тестовых стендах через новую очередь. Публикация только по отдельному разрешению.",
      "progress": "2027-01-02. В изолированных SE и VR проверен доступ наблюдателя только на чтение, включая GET /launch/status. По результатам чата Skyrim Autotest на model-c8c9d0e1 ядро Autotest b5b61ee и C++ Queue 3e4510e распознали повторный запуск по отдельной цепочке процессов, выполнили сценарий и режим агента, восстановили 12 ответов без повтора POST. Передача блокировалась на подготовленном профиле, при загрузке, до наступления простоя и со старым номером состояния. После нового подтверждения получен тот же свободный экземпляр. В тестовых модах SE и VR DevBench 1.46.0 с одинаковым SHA-256 cbd5771927c4d3eed3f36788f4575f7b529d55e8377a38e5a3eb753792351e21. У тегов 1.44.0 и 1.46.0 совпали Config.cpp и Config.h. Совместная проверка новых версий на реальных стендах ещё не проводилась. Повторная совместная проверка кандидата release_3.0.0 7d09da5 с Autotest a7d69d5 и Queue 69f017b прошла на автономном сервере model-d39e2555. В каждой редакции проверены два запуска, шесть потерянных ответов, два подтверждения сохранений, два сценария, две команды агента и передача следующей заявке. В извлечённой поставке проверены шесть заданий Research и состояние занятости. При повторной сборке совпали оба архива. Подробности и контрольные суммы в Builds/MO2-ApI-Bridge/3.0.0/7d09da5/offline-validation.json."
    },
    {
      "id": "BR-132",
      "goal": "Пользователь определяет происхождение ресурса в MO2 или Vortex, установив только нужный продукт. Общий модуль C++ common читает игровые форматы и формирует доказательства. Модули mo2 и vortex зависят от него независимо. MO2 управляет сборкой через VFS. Расширение Vortex передаёт состояние, отдельное приложение сверяет развёртывание только на чтение. Приоритеты MO2 нельзя переносить на правила Vortex.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "2027-01-02",
      "status": "done",
      "source": "Владелец",
      "targetRelease": "3.1.0",
      "acceptance": "Оба продукта объясняют один конфликт в изолированных SE и VR. Байты сверены независимо. Отключённый источник виден, внешнее изменение и незавершённое развёртывание различимы. Архивы и инструкции проверены отдельно. Vortex работает без MO2. Данные владельца сохранены.",
      "relatedGoals": [
        "BR-127",
        "BR-137",
        "BR-138",
        "BR-139"
      ],
      "evidence": "Подготовлен кандидат 3.1.0. Оба продукта используют общий код Research. Подтверждены независимые поставки, один конфликт на SE и VR, смена действующего источника, обнаружение отсутствующего мастера, неполные данные и внешнее изменение. Проверки сведены в development/docs/testing/3.1.0.ru.md. Публикация отдельно по решению владельца."
    },
    {
      "id": "BR-133",
      "goal": "Владелец видит, что изменилось после одной операции. У каждого замечания есть устойчивый идентификатор, доказательства, локализованное объяснение и способ проверки. Повторы сгруппированы без потери деталей.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "",
      "status": "open",
      "source": "Владелец",
      "targetRelease": "3.2.0",
      "acceptance": "Два чтения без изменений дают пустую разницу. После установки мода отдельно видны новые, изменившиеся и устранённые проблемы. Поиск по пути, форме, классу или поставщику находит вложенные доказательства. Окно и API согласованы.",
      "relatedGoals": [
        "BR-105",
        "BR-106",
        "BR-107",
        "BR-111"
      ]
    },
    {
      "id": "BR-134",
      "goal": "Исследование DLL и SKSE, PEX и VMAD, ARMA, SPID, BodySlide и генераторов связывает симптом с конкретным входом. Учитываются версии, условные вызовы, проигравшие слои и архивы. Внешний LOOT можно вызвать для анализа по явной команде.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "",
      "status": "open",
      "source": "Владелец",
      "targetRelease": "3.3.0",
      "acceptance": "Для известных случаев Foundation воспроизводятся источник, запись, версия и границы установленного факта. Необязательная интеграция не выдаётся за пропавшую зависимость, дефект проекта не означает отсутствия модели. Анализ не меняет порядок загрузки.",
      "relatedGoals": [
        "BR-028",
        "BR-029",
        "BR-108",
        "BR-109",
        "BR-110",
        "BR-112",
        "BR-113",
        "BR-114",
        "BR-115"
      ]
    },
    {
      "id": "BR-135",
      "goal": "Пользователь оценивает план, применяет группу изменений, проверяет результат через VFS и Research и принимает либо отменяет его. Журнал восстановления хранится вне поставки.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "",
      "status": "open",
      "source": "Владелец",
      "targetRelease": "3.4.0",
      "acceptance": "Установка, обновление и удаление отменяются с подтверждением исходных байтов, метаданных, настроек и приоритетов. После прерывания доступен возврат. Чужая правка сохраняется и требует явного решения.",
      "relatedGoals": [
        "BR-013",
        "BR-023"
      ]
    },
    {
      "id": "BR-136",
      "goal": "Общие функции менеджера отделены от форматов и правил Skyrim LE, SE, AE, VR, Fallout 3, New Vegas, Fallout 4, Oblivion и Starfield.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim LE",
        "Skyrim SE",
        "Skyrim AE",
        "Skyrim VR",
        "Fallout 3",
        "Fallout New Vegas",
        "Fallout 4",
        "Oblivion",
        "Starfield"
      ],
      "completedOn": "",
      "status": "open",
      "source": "Владелец",
      "targetRelease": "3.5.0",
      "acceptance": "По каждой игре есть матрица возможностей с раздельными результатами для контрольных входов, менеджера и фактического запуска. Недоступная игра и неподдерживаемый формат помечаются явно. Для проверки общих функций запуск игры не нужен.",
      "relatedGoals": [
        "BR-119"
      ]
    },
    {
      "id": "BR-137",
      "goal": "Выделить C++ common и отдельный модуль MO2 Bridge.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "2027-01-02",
      "status": "done",
      "source": "Владелец",
      "targetRelease": "3.1.0",
      "acceptance": "Исключить UIBase, USVFS и чтение профилей MO2 из общих анализаторов. Проверить сохранение контрактов и поставки MO2.",
      "parentId": "BR-132",
      "evidence": "32 исходных файла common, 19 единиц компиляции. Проверка зависимостей, сборка двух продуктов и сопоставление полных отчётов с 3.0.1 по всем 40 сохранённым профилям. Совпали 12 186 замечаний, включая подробности и порядок."
    },
    {
      "id": "BR-138",
      "goal": "Реализовать расширение Vortex и независимое приложение только для чтения.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "2027-01-02",
      "status": "done",
      "source": "Владелец",
      "targetRelease": "3.1.0",
      "acceptance": "Снять состояние активного профиля, правила, отключённые моды, порядок плагинов, манифесты и реальные файлы. Не подтверждать устаревшие и неоднозначные данные.",
      "parentId": "BR-132",
      "evidence": "Vortex 2.9.1 передал состояние через API расширения из отдельной установки ZIP. На SE и VR проверены реальные развёртывания с жёсткими ссылками, манифесты, отключённый источник, неизвестная и заданная позиции Example.esp. Автономно проверены просмотр отчётов, смена состояния во время чтения и отказ при некорректных данных."
    },
    {
      "id": "BR-139",
      "goal": "Проверить общий конфликт SE и VR с отдельными установками двух менеджеров.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "2027-01-02",
      "status": "done",
      "source": "Владелец",
      "targetRelease": "3.1.0",
      "acceptance": "Проверить смену поставщика, отключённую альтернативу, расхождение байтов, незавершённое развёртывание и сохранность исходных данных. Проверить инструкции и чистую распаковку архивов.",
      "parentId": "BR-132",
      "evidence": "Для SE и VR независимо сверены победители Higher и Lower и контрольные суммы всех трёх источников, включая Disabled. Внешнее изменение, разрыв жёсткой ссылки, противоречивые правила и незавершённое развёртывание проверены отдельно. Игры не запускались. Проверены инструкции и чистая распаковка обеих поставок."
    },
    {
      "id": "BR-140",
      "goal": "Согласовать через одну очередь запуски MO2 и Vortex. Перед сменой менеджера подтвердить возврат физического каталога игры и общих пользовательских данных.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "",
      "status": "open",
      "source": "Вопрос владельца о синхронизации запусков. Предложение для совместной реализации с Launch Queue.",
      "acceptance": "У Vortex отдельная привязка к менеджеру. Не допускаются одновременные запуски и выдача места при незавершённом возврате. Проверены обе последовательности смены менеджера, оставшиеся жёсткие ссылки, смена PID, обрыв и восстановление. Ручные сеансы защищены.",
      "evidence": "Проект описан в architecture/manager-coordination.ru.md. В 3.1.0 поддерживается инспекция Vortex. Очередь 0.7.0 отклоняет допуск при открытом Vortex.",
      "relatedGoals": [
        "BR-132"
      ]
    },
    {
      "id": "BR-141",
      "goal": "Перенести пользовательские данные и папки модов Vortex в подкаталог проекта, сохранив установку программы на месте.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "2027-01-02",
      "status": "done",
      "source": "Владелец",
      "evidence": "Vortex/UserData и Vortex/Mods под корнем проекта. Прежние пути работают через NTFS junction. Сверены 1615 файлов пользовательских данных и 987 файлов модов, включая 29 файлов с несколькими ссылками. Приложение 2.9.1 осталось в каталоге установки. Отдельные испытательные хранилища изолированы."
    },
    {
      "id": "BR-142",
      "goal": "Перевести предварительный анализ модов MO2 на встроенные библиотеки без вызова 7z.exe.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "",
      "status": "open",
      "source": "Владелец",
      "acceptance": "Проверить выборочное извлечение ZIP, 7z и RAR, повторное чтение, отказы и отсутствие дочерних процессов. На отдельном MO2 проверить preview, install, verify и сохранение фокуса.",
      "evidence": "Автономно проверены 120 пользовательских архивов, 14 FOMOD и искусственные примеры. Живую установку этой редакции не проверяли."
    },
    {
      "id": "BR-143",
      "goal": "Предоставить в MO2 выбор встроенного развёртывания Root наряду с существующими способами.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "",
      "status": "open",
      "source": "Владелец",
      "acceptance": "Сохранить действующий способ по умолчанию. Проверить порядок Root, конфликт двух обработчиков, сохранность виртуальной Data и независимую работу File Watchdog."
    },
    {
      "id": "BR-144",
      "goal": "Учитывать версии физических файлов корня и их происхождение в общем журнале Bridge.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "",
      "status": "open",
      "source": "Владелец",
      "acceptance": "Выполнить критерии architecture/root-history.ru.md. Научиться отличать оригинал, исходное состояние, известного поставщика и неизвестную запись. Проверить аварийный возврат."
    },
    {
      "id": "BR-145",
      "goal": "Предоставить единый управляющий API модели для MO2 и Vortex.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "",
      "status": "open",
      "source": "Владелец",
      "acceptance": "Выполнить подготовку, запуск, повторный запуск, наблюдение и возврат на обоих менеджерах. Проверить три режима Persistent, Temporary и Restore previous, диагностику при открытии и разрыв связи."
    },
    {
      "id": "BR-146",
      "goal": "По возможности заменить служебные запуски EXE библиотеками в обоих менеджерах.",
      "createdOn": "2027-01-02",
      "targetGameVersions": [
        "Skyrim SE",
        "Skyrim VR"
      ],
      "completedOn": "",
      "status": "open",
      "source": "Владелец",
      "acceptance": "Для Research MO2 и анализа Vortex сравнить изоляцию, отмену и стабильность при переходе в процесс менеджера. Отделить явно открытый просмотрщик и пользовательские запуски от внутренних операций."
    }
  ]
}
