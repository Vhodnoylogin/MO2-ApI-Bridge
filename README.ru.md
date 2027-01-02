# MO2 API Bridge и Vortex Bridge

[English](README.md) · [Изменения в 3.1.0](development/docs/releases/3.1.0.ru.md) · [Последняя опубликованная версия](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/releases/latest)

Выберите пакет для своего менеджера. Оба используют одно ядро Research на C++ и устанавливаются независимо.

| Менеджер | Назначение | Документация |
|---|---|---|
| Mod Organizer 2 | Управление сборкой через локальный HTTP API, проверка виртуальных файлов и сохранённых профилей | [API](development/src/main/plugin_mo2aibridge/API.md) · [Для агентов](development/src/main/plugin_mo2aibridge/AGENTS.md) · [Research](development/docs/native/RESEARCH.md) |
| Vortex | Проверка развёрнутых файлов, конфликтов и зависимостей плагинов активного профиля. Просмотр отчёта в отдельном приложении | [Установка](development/docs/vortex/README.ru.md) · [Формат отчёта](development/docs/vortex/API.md) · [Для агентов](development/docs/vortex/AGENTS.md) |

Исходный код проекта распространяется под [лицензией MIT](LICENSE). При распространении сохраняйте уведомление об авторских правах и текст лицензии. Для [Qt и других библиотек](development/docs/vortex/NOTICE.md) действуют их собственные условия.

## Исходники и выпуск

```text
architecture/graph/                       граф, требования, решения и результаты проверок
architecture/verification/                модели, доказательства и проверка маршрутов
development/docs/                         документация разработки и проверок
development/src/main/common/              общие анализаторы C++ Research
development/src/main/mo2/                 плагины MO2 и процесс Research
development/src/main/vortex/              расширение Vortex и приложение Windows
development/tools/                        сборка и упаковка обоих продуктов
development/src/test/                     исходники проверок и синтетические примеры
target/                                   игнорируемые результаты сборки
```

От главной ветки `main` создаём `develop`, а от неё для каждой независимой задачи — `dev/<feature_name>`.
От `develop` создаём временную ветку `release_<version>` и объединяем в ней готовые изменения.
После проверки слияния сразу удаляем вошедшую ветку разработки локально и на GitHub.
Кандидат проверяем в ветке релиза. Для исправлений создаём отдельную `dev/<change_name>`
от текущей вершины ветки релиза и повторяем проверку и очистку.
После явного одобрения релиза вливаем его в `main` и синхронизируем `develop`.
Проверяем обе ветки, удаляем ветку релиза и сохраняем тег.

Архив релиза содержит рабочий пакет, необходимые инструкции и лицензию.
Инструкции сборки, тестовые примеры и инструменты разработки остаются в репозитории.
Исходная история `Skyrim-Mods/mo2aibridge` сохранена.

## Установка 3.1.0 для Windows x64

### Mod Organizer 2

Закройте MO2 2.5.2. Сохраните настройки в `<MO2>/runtime/MO2ApIBridge/`. При обновлении вынесите за пределы `plugins` старую папку `mo2aibridge` и все DLL предыдущей версии Bridge. Распакуйте `mo2aibridge-3.1.0-windows-x64.7z` в `plugins`. Для анализа профилей распакуйте туда же `mo2aibridge-research-3.1.0-windows-x64.7z`. [Настройка и возврат к прежней версии](development/docs/native/README.ru.md).

### Vortex

Установите `vortex-bridge-3.1.0-windows-x64.zip` в разделе **Extensions** Vortex 2.9.1. Перезапустите Vortex, выберите профиль Skyrim SE или VR. На вкладке **Mods** вызовите **Vortex Bridge — Research**. Анализ входит в ZIP. Отдельный архив исходников Qt устанавливать не нужно. [Инструкция и ограничения](development/docs/vortex/README.ru.md).

Vortex Bridge 3.1.0 только читает состояние сборки. Перед работой другого менеджера с той же игрой проверьте, какие файлы остались после развёртывания. [Порядок согласования запусков](architecture/manager-coordination.ru.md).

## Сборка и проверка

[Сборка MO2](development/src/test/native/README.md) · [Сборка Vortex и сравнение результатов](development/src/test/vortex/README.md) · [Концепты](concepts.md)

Python используется для инструментов разработки и проверок. Установленные продукты работают без него.

Репозиторий: [Vhodnoylogin/MO2-ApI-Bridge](https://github.com/Vhodnoylogin/MO2-ApI-Bridge).
Разработано при участии [Codex (OpenAI)](https://github.com/codex).

[Инженерные заметки](development/docs/engineering.md) · [Архитектура и история](architecture/README.md)
