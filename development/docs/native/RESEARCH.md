# Research for MO2 API Bridge

Use the matching native Bridge for MO2 2.5.2 on Windows x64. Close MO2.
Remove any previous copy of this add-on from the plugins directory, then
extract this archive into **plugins** alongside the main Bridge files.
It adds the menu plugin `mo2aibridge-research.dll` and the worker under
`mo2aibridge/research/`. The worker starts only from Bridge.

**Research — Analyze Profile** checks the saved state of the active profile.
The optional API offers the same analysis without opening the report window.
Read individual findings, evidence and gaps before acting. A file match does
not establish in-game behavior. No game or AI model runs during inspection.

## По-русски

Для этого дополнения нужен нативный Bridge той же сборки. Закройте MO2,
уберите прежнюю версию дополнения из папки плагинов и распакуйте архив
в **plugins** рядом с файлами Bridge. В меню появится команда
**Research — анализ профиля**. Она проверяет сохранённое состояние текущего
профиля и показывает результат в MO2. Агент получает те же данные через API
без открытия окна. Для анализа не нужны запуск игры и модель ИИ.
Проверьте источники и непроверенные данные перед изменением сборки.

[API](../API.md) · [Notices](NOTICE.md) · [License](LICENSE)
