# MO2 ApI Bridge

[English](README.md) · [Маршруты HTTP API](development/src/main/plugin_mo2aibridge/API.md) · [Проверки](development/docs/testing/README.ru.md) · [Зависимости и версии](development/docs/dependencies.md)

Плагин для связи скриптов и ИИ-агентов с Mod Organizer 2 на Windows. [Скачать последнюю опубликованную версию](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/releases/latest) · [Изменения в 2.7.0](development/docs/releases/2.7.0.ru.md)

MO2 ApI Bridge — **бесплатный плагин с открытым исходным кодом** под [лицензией MIT](LICENSE). Его можно использовать, изменять и распространять, в том числе в составе сборок. При распространении сохраняйте уведомление об авторских правах и текст лицензии.

## Исходники и выпуск

```text
architecture/graph/                       граф, требования, решения и результаты проверок
architecture/verification/                модели, доказательства и проверка маршрутов
development/docs/                         документация разработки и проверок
development/src/main/plugin_mo2aibridge/  плагин MO2, справочник HTTP и переводы
development/src/main/mo2aibridge_research/ дополнение Research для API Bridge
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

[Назначение компонентов](development/src/main/README.md) ·
[Инструкция Research](development/docs/research/README.ru.md).
Для Research установите [CPython 3.11 или новее для Windows x64](https://www.python.org/downloads/windows/).
Выберите Windows installer (64-bit). Основному Bridge отдельный Python не требуется.
Клиент Research для Skyrim Autotest может получить тот же отчёт через API Bridge.

## Установка

Распаковать архив выпуска в `<MO2>/plugins/`, получив
`<MO2>/plugins/mo2aibridge/__init__.py`. MO2 выводит имя Python-пакета из установленной
папки: она должна называться `mo2aibridge`. Копирование всего репозитория плагин не устанавливает.
При разработке скопировать `development/src/main/plugin_mo2aibridge/` или создать на неё junction
по указанному пути установки. Перезапустить MO2 для загрузки нового кода.

Для подключения Research закройте MO2 и распакуйте `mo2aibridge-research-2.7.0-windows-x64.7z`
в тот же каталог `plugins`. Проверьте наличие `mo2aibridge/research/manifest.json`.
Версии архивов должны совпадать. При обновлении заменяйте подпапку `research`
целиком. Основной плагин можно использовать самостоятельно.

## Сборка и проверка

Выполните команды из корня репозитория.

```text
python development/src/test/run.py --offline
python development/tools/pack.py
```

Основной упаковщик создаёт ZIP в `target/release`. Другой каталог можно передать
первым аргументом. Оба установочных архива в формате 7z собираются
[по инструкции](development/docs/testing/README.ru.md#проверка-архивов).
Инструкции для плагина берутся из `development/docs/plugin`, лицензия MIT
для обоих архивов — из корня проекта. Токены, настройки, журналы и тесты
остаются за пределами архивов.

Автономные проверки не обращаются к менеджеру владельца. Дополнительные Qt-проверки
требуют PyQt6. `python development/src/test/run.py` запускать только с предназначенной для проверки
тестовой MO2: живые наборы могут менять её временные данные. Пропуск набора не означает
проверку работы плагина в MO2. `MO2AIBRIDGE_LANG=ru` включает русский вывод проверок.

Репозиторий: [Vhodnoylogin/MO2-ApI-Bridge](https://github.com/Vhodnoylogin/MO2-ApI-Bridge).
Разработано при участии [Codex (OpenAI)](https://github.com/codex).

[Инженерные заметки](development/docs/engineering.md) · [Архитектура и история](architecture/README.md)
