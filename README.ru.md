# MO2 ApI Bridge

[English](README.md) · [HTTP API](development/src/main/plugin_mo2aibridge/API.md) · [Для ИИ-агентов](development/src/main/plugin_mo2aibridge/AGENTS.md) · [Research](development/docs/native/RESEARCH.md) · [SDK](development/src/test/native/README.md)

Плагин для связи скриптов и ИИ-агентов с Mod Organizer 2 на Windows. [Скачать последнюю опубликованную версию](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/releases/latest) · [Изменения в 3.0.1](development/docs/releases/3.0.1.ru.md)

MO2 ApI Bridge — **бесплатный плагин с открытым исходным кодом** под [лицензией MIT](LICENSE). Его можно использовать, изменять и распространять, в том числе в составе сборок. При распространении сохраняйте уведомление об авторских правах и текст лицензии.

## Исходники и выпуск

```text
architecture/graph/                       граф, требования, решения и результаты проверок
architecture/verification/                модели, доказательства и проверка маршрутов
development/docs/                         документация разработки и проверок
development/src/main/common/               Общая модель файлов и анализаторы Research
development/src/main/mo2/                  плагины C++ и процесс Research
development/tools/                         сборка обоих архивов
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

## Установка 3.0.1

Закройте MO2 2.5.2 (Windows x64). При обновлении сохраните настройки и вынесите прежнюю папку `mo2aibridge` за пределы `plugins`. Распакуйте `mo2aibridge-3.0.1-windows-x64.7z` в `plugins`. Для анализа профилей распакуйте туда же `mo2aibridge-research-3.0.1-windows-x64.7z`. Оба компонента работают без Python. Оставьте поддержку Python для других плагинов.

Настройки и файлы подключения хранятся в `<MO2>/runtime/MO2ApIBridge/`. Каталогом прогона и его сохранениями управляет клиент, который запросил тест.

[Настройка и возврат к прежней версии](development/docs/native/README.ru.md) · [Инструкция для 2.7.0](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/blob/v2.7.0/README.ru.md)

## Сборка и проверка

[Подготовьте SDK и запустите native_bundle.ps1](development/src/test/native/README.md). Для сборки и сравнения с прежней реализацией нужен Python. Сборщик проверяет оба архива и их установку. Испытания на реальном MO2 проводятся отдельно.

Репозиторий: [Vhodnoylogin/MO2-ApI-Bridge](https://github.com/Vhodnoylogin/MO2-ApI-Bridge).
Разработано при участии [Codex (OpenAI)](https://github.com/codex).

[Инженерные заметки](development/docs/engineering.md) · [Архитектура и история](architecture/README.md)
