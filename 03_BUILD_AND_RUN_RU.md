# Запуск и упаковка

Python 3.10–3.12, stdlib. Для распакованного handoff выполните
`00_START_HERE_RU.md`. Для рабочего репозитория команды приведены в `README.md`:
тесты из корня, затем mock с `--cases replay/cases.json`.

```bash
python3.12 run_replay.py --cases replay/cases.json --output evidence/reproduced
python3.12 run_replay.py --reevaluate evidence/reproduced/run-REPLACE
python3.12 run_replay.py --cases replay/cases.json --adapter r8 --output evidence/r8-reproduced
```

`run-REPLACE` заменяется фактическим каталогом. Переоценка создаёт новый
`evaluations/eval-*`, не перезаписывая raw. `--adapter r8` сейчас только
фиксирует unavailable, без сети. Exit 1 означает mechanical fail; exit 0
не означает смысловую приёмку или работоспособность r8.

Сборка выполняется отдельно, после проверки, из исходного Git-репозитория:

```bash
python3.12 tools/build_handoff.py --verification handoff/verification.json --output-dir dist
```

Каталог `dist/` должен существовать. Нужны Git-объекты `6242626`, `32a4244`,
`efe22e0`, `0370d07` и запись проверки по `handoff/verification.template.json`.
Builder сверяет baseline, starter, импорт и SHA логов, создаёт ZIP без обёртки,
manifest, patch и актуальный `COMMITS.txt` из Git. Markdown-документы идут
только в корень; runtime `evidence/**/report.md` сохраняется как результат.

Прежние hashes проверки не обновляются без повторного прогона. При расхождении
входов metadata отмечает текущую проверенность `not_evaluated`. Существующий
ZIP не перезаписывается. Текущая правка не сопровождалась сборкой.
