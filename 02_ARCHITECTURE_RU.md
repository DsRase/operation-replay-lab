# Архитектура replay

`run_replay.py` — CLI; `replay/runner.py` читает declarative cases, запускает
попытки, управляет timeout/Stop/retry и сравнивает результат с независимым
`expected`. Формат входа — `CASE_SCHEMA.md`.

`replay/replay_adapters.py` отделяет runner от producer. Локальный mock создаёт
синтетические ответы и файлы; JSON adapter не требует классов продуктового
модуля. `contract/` содержит импортированный merge/verifier, подключаемый через
bridge. Result v1 не изменяется; event v2 остаётся отдельным proposal.

Идентичность попытки: `chatId/taskId/operationId`. В одном чате операции
последовательны, разные чаты могут работать одновременно. Retry меняет seed
и идентификаторы попытки, сохраняя предыдущие результаты. Терминальные исходы
различают success, failed, timeout, cancelled, tool_error, adapter_error и
unavailable; точное отображение в result описано в `ADAPTER_CONTRACT.md`.
Отмена кооперативная: task отменяется и ожидается перед sealing evidence.

`replay/replay_evidence.py` сохраняет raw, hashes, отдельные evaluations и
статические экранированные HTML/Markdown отчёты без общего балла качества.
Переоценка сначала сверяет raw manifest. Read-only и hashes обнаруживают
изменения, но не заменяют внешнюю подпись. CSV проверяется по ячейкам,
DOCX/PPTX — по package/XML и заказанным блокам; это не визуальный render.

## Таблица интеграции

| Символ/событие лаборатории | Capability-граница Плика | Нужный адаптер | Риск | Проверка после переноса |
| --- | --- | --- | --- | --- |
| Adapter.execute | Разрешённый запуск операции; точный модуль требует решения ведущей сессии | JSON producer через выданный API | Несовместимый envelope | Терминальный result v1 и точные request/model |
| StopController.stop | Отмена задачи чата; путь требует решения ведущей сессии | Stop по chat/task/operation ID | Отмена чужой задачи, поздние события | Два чата, устаревшие ID, cleanup |
| timeout/retry | Жизненный цикл операции; путь требует решения ведущей сессии | Кооперативная отмена либо владеющий процессами adapter | Утечки ресурсов, потеря первой попытки | Timeout отличается от Stop; все seed и попытки сохранены |
| artifact validators | Выдача файлов; путь требует решения ведущей сессии | Относительные пути workspace и bytes | Пустой/чужой файл, неверное число | Отрицательные CSV и Office package cases |
| MariaContractAdapter | Контракт результата/событий; путь требует решения ведущей сессии | JSON attempts и allowed_tools | Смешение result v1 и event v2 | Проверка producer и proposal отдельно |
| raw/evaluations | Экспорт evidence; путь требует решения ведущей сессии | Локальный snapshot | Перезапись или раскрытие данных | Hash до/после переоценки, privacy review |
