# Отчёт по regression replay

Реализованы declarative runner, JSON adapter boundary, независимые проверки
CSV и Office package/XML, timeout/Stop/retry по identity, сохранение raw и
отдельная переоценка, HTML/Markdown runtime отчёты и handoff builder.
Контракты: `CASE_SCHEMA.md`, `ADAPTER_CONTRACT.md`; архитектура —
`02_ARCHITECTURE_RU.md`. Команды — `README.md` и `00_START_HERE_RU.md`.

Исторический mock дал шесть mechanical pass; corrupted CSV выявлен как fail.
Исторический unittest suite имеет fail в retry-тесте. Реальный r8, смысл,
Office render и clean unpack — `not_evaluated`. Источники и оговорки —
`05_RESULTS_RU.md`; текущие изменения не перепроверялись.

При сборке builder генерирует `COMMITS.txt` внутри сдачи (в корне ZIP)
из фактического `git log` и текущего статуса рабочего дерева; корневой
`COMMITS.txt` репозитория не используется как вход сборки.
Рабочие изменения не включены в HEAD. Builder также создаёт
`patches/source-from-start.patch`, `patches/untracked-files.json` и записывает
HEAD/dirty status в `handoff.json`; это отделяет историю коммитов от snapshot.
Прежний ZIP остаётся старым до отдельной пересборки.
