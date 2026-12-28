# MO2 ApI Bridge

[English](README.md) · [Маршруты HTTP API](development/src/main/plugin_mo2aibridge/API.md) · [Проверки](development/docs/testing/README.ru.md)

Плагин для связи скриптов и ИИ-агентов с Mod Organizer 2 на Windows. [Скачать последнюю опубликованную версию](https://github.com/Vhodnoylogin/MO2-ApI-Bridge/releases/latest) · [Что нового в 2.6.0](development/docs/releases/2.6.0.ru.md)

MO2 ApI Bridge — **бесплатный плагин с открытым исходным кодом** под [лицензией MIT](LICENSE). Его можно использовать, изменять и распространять, в том числе в составе сборок. При распространении сохраняйте уведомление об авторских правах и текст лицензии.

## Исходники и выпуск

```text
architecture/graph/                       граф, требования, решения и результаты проверок
architecture/verification/                модели, доказательства и проверка маршрутов
development/docs/                         документация разработки и проверок
development/src/main/plugin_mo2aibridge/  рабочий Python-пакет, переводы, инструкции, лицензия MIT
development/tools/pack.py                 исходник упаковщика
development/tools/research.py             профили, поставщики файлов и сверка в режиме чтения
development/src/test/                     исходники проверок и синтетические примеры
target/                                   игнорируемые результаты сборки
```

От главной ветки `main` создаём `develop`, а от неё для каждой независимой задачи — `dev/<feature_name>`.
Готовые изменения объединяем в `release_<version>`. Ветку релиза вливаем в `main`,
затем синхронизируем `develop` с `main`. Архив релиза содержит рабочий пакет, необходимые инструкции и лицензию.
Инструкции сборки, тестовые примеры и инструменты разработки остаются в репозитории.
Исходная история `Skyrim-Mods/mo2aibridge` сохранена.

[Исследование профилей](development/docs/research.md) описывает автономный клиент.
Skyrim Autotest нужен клиенту, сам плагин работает независимо от него.

## Установка

Распаковать архив выпуска в `<MO2>/plugins/`, получив
`<MO2>/plugins/mo2aibridge/__init__.py`. MO2 выводит имя Python-пакета из установленной
папки: она должна называться `mo2aibridge`. Копирование всего репозитория плагин не устанавливает.
При разработке скопировать `development/src/main/plugin_mo2aibridge/` или создать на неё junction
по указанному пути установки. Перезапустить MO2 для загрузки нового кода.

## Сборка и проверка

Выполните команды из корня репозитория.

```text
python development/src/test/run.py --offline
python development/tools/pack.py
```

Упаковщик создаёт `target/release/mo2aibridge-<version>.zip`; другой каталог можно передать
аргументом. Упаковщик создаёт только ZIP и заменяет предыдущий архив после
завершения записи нового. В состав входят рабочие `.py`, оба пользовательских README, справочник API,
`LICENSE` и JSON-секции переводов. Токены, настройки, журналы, тесты и байткод
храните вне Git и архива.

Автономные проверки не обращаются к менеджеру владельца. Дополнительные Qt-проверки
требуют PyQt6. `python development/src/test/run.py` запускать только с предназначенной для проверки
тестовой MO2: живые наборы могут менять её временные данные. Пропуск набора не означает
проверку работы плагина в MO2. `MO2AIBRIDGE_LANG=ru` включает русский вывод проверок.

Репозиторий: [Vhodnoylogin/MO2-ApI-Bridge](https://github.com/Vhodnoylogin/MO2-ApI-Bridge).
Разработано при участии [Codex (OpenAI)](https://github.com/codex).

[Инженерные заметки](development/docs/engineering.md) · [Архитектура и история](architecture/README.md)
