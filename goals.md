{
  "dateZone": "Europe/Moscow",
  "datePolicy": "createdOn — дата постановки цели. Для восстановленных целей dateSource указывает первый подтверждённый этап работы, если точная дата поручения неизвестна. completedOn остаётся пустой строкой до достижения цели.",
  "goals": [
    {
      "id": "BR-001",
      "goal": "Исключить смену профиля во время отложенного закрытия MO2 и сообщать клиентам о предстоящем закрытии.",
      "createdOn": "2026-12-30",
      "dateSource": "acfd5f0",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "evidence": "81c315c, 41e202c"
    },
    {
      "id": "BR-002",
      "goal": "Показывать в Research поставщика модели и совпадения по пути и исходному CRC32 в перекрытых и отключённых модах, включая BSA.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "evidence": "5e4cfd6, 6c03040, 44cd2a7"
    },
    {
      "id": "BR-003",
      "goal": "Установить обновлённые Bridge и Research на четыре контура и сверить результаты анализа моделей с реальной VFS через общую очередь.",
      "createdOn": "2026-12-30",
      "targetGameVersions": ["Skyrim SE 1.7.104.0", "Skyrim VR 1.4.15.0"],
      "completedOn": "2026-12-30",
      "evidence": "44cd2a7. Проверены 34 профиля. В VR Simple и Nudity подтверждены все 378 поставщиков моделей с расхождениями."
    }
  ]
}
