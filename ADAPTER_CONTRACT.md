# Контракт replay adapter

Python 3.10–3.12, stdlib. `Adapter.execute(request, workspace, emit)` — асинхронная
in-process capability из `replay/replay_adapters.py`, не выдуманный HTTP endpoint.
Инъекция через `run(..., adapter=...)` или `run_async(..., adapter=..., control=...)`.

Вход сохраняет точный `request`, параметры `model` с фактическим целым seed,
`identity` с непустыми `chatId/taskId/operationId`. `mock` интерпретирует только
локальный MockAdapter. Workspace принадлежит попытке; пути артефактов относительные.

Выход: `operationResult` по неизменному result v1, `assistantMessage` (boolean),
`response` (точный JSON). Метаданные сохраняются. Runner проверяет используемое
подмножество v1, причинные ID и терминальное состояние; это не полный JSON Schema
валидатор. Исходный envelope пишется в `adapter-response.json` до проверки,
ошибочный результат тоже сохраняется. Исключения адаптера не являются ответом модели.

`emit(event)` сохраняет снимок события с локальным номером, временем и `accepted`.
Чужие ID остаются в журнале, но не меняют task state. Журнал не реализует merge Маши.

## Отмена и ресурсы

Один case на чат одновременно; новая попытка/retry получает свежие task/operation ID.
`StopController.active` показывает identities; `stop(chatId=...,taskId=...,operationId=...)`
возвращает false для устаревшей/чужой identity. Вызов только на owning event loop.
Timeout выигрывает ничью с запланированным Stop; уже завершённый adapter выигрывает
одновременный Stop. Timeout: outcome `timeout`, v1 failed / `TIMEOUT`; Stop:
outcome `cancelled`, v1 cancelled / `USER_STOP`.

Adapter обязан кооперативно обработать asyncio cancellation и завершить cleanup
до возврата/повторного исключения. Runner отменяет и join-ит task и Stop waiter
перед sealing. Mock не создаёт потоков или процессов. Blocking native вызов,
detached `to_thread` и произвольный некооперативный код не поддерживаются этой
границей. Продуктовый process adapter должен владеть деревом процессов, завершать
его и ожидать cleanup при Stop/timeout/error — это ещё не реализовано и не проверено.

## Интеграция contract

`contract/merge.py`, verifier и proposal input events импортированы из работы
Марии (`@mnones`).
Точный импорт: `origin/mnones/feature-operation-result`,
`0370d0730715d4787ebfd5793adeff07ae6c0923` (коротко `0370d07`), весь `contract/**`
включая тесты и `contracts/operation-event-v2-proposal.schema.json`.
Builder сверяет неизменность импорта с Git.

Replay обеспечивает независимые expected, запуск/отмену/повторы, JSON boundary
и raw/evidence/report. `OperationResultAdapter(async_json_producer)` работает
без импорта классов Маши. Опциональный `MariaContractAdapter` вызывает
`contract.verifier.verify_attempts`: producer отдаёт JSON `attempts`, `assistantMessage`,
`response`; bridge передаёт `allowed_tools`, журналирует attempts и сохраняет
`sourceAttempts`. Реальный producer предоставляет интегратор.

Event v2 proposal добавляет eventId dedup, sequence, generation и proof,
привязанный к attemptId/generation. Это вход fold, не расширение result v1.
Миграция требует producer с этими полями; старому consumer нельзя молча передавать
v2 как v1. Envelope response/assistantMessage и timeout остаются в replay.
Runner не заявляет валидацию собственного lifecycle-журнала по proposal.

Verifier Маши поддерживает CSV/JSON/TXT, не Office; заголовки CSV не доказывают
правильность чисел — replay проверяет независимые csvRows. Merge может вернуть
`running` для ответа без файла; replay отвергает такой финальный ответ, а не
угадывает succeeded. Нужен producer корректного терминального JSON результата.

## r8

`--adapter r8` подключает UnavailableAdapter, не делает сетевых вызовов,
outcome unavailable / mechanical `not_evaluated` с причиной в raw. Реальный
разрешённый black-box API, Stop и cleanup должны быть выданы владельцем продукта.
Внутренние endpoint не используются. Наличие developer-лицензии в ТЗ не доказывает
доступность r8 стенда на текущем Linux.
