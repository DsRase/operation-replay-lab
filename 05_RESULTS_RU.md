# Зафиксированные результаты

Источник исторических статусов — `handoff/verification.json`, команды и полные
логи — `evidence/final/`. Статусы относятся к сохранённому snapshot, а не к
текущим незакоммиченным изменениям.

- `portable_tests`: **fail**. Исторический root discovery: 58 tests, 1 failure,
  1 skip; discovery replay: 9 OK; tests: 20, 1 failure. Зафиксировано расхождение
  retry signals; лог `evidence/final/logs/01-root.stderr.log`.
- `mock_run`: **pass** для исторических шести mechanical cases; проверены
  сохранение request/model/seed, manifests и неизменность bytes при переоценке.
  Подтверждение: `evidence/final/02-mock-integrity.json`.
- `corruption`: **pass** как отрицательная проверка: исходный CSV pass,
  изменение 100 → 200 fail. `evidence/final/03-negative.json`.
- `clean_unpack`: **not_evaluated**; прежняя сборка была заблокирована сверкой
  baseline environment. `evidence/final/05-clean.json`.
- Реальный `r8`, `office_render`, `semantic`: **not_evaluated**.

Пример отчёта:
`evidence/final/run-ob_r6zti/evaluations/eval-89islmxy/report.html`
и соседний `report.md`. R8 unavailable сохранён отдельно под
`evidence/final/r8-unavailable/`; это не black-box прогон Плика.

После последующих исправлений и восстановления документации повторной проверки
не было. Текущий код и упаковка — `not_evaluated`; прежний ZIP устарел.
