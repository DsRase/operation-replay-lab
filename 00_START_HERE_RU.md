# Начало работы из handoff ZIP

Нужен Python 3.10–3.12; команды ниже используют Python 3.12. Зависимости —
стандартная библиотека, pip и глобальные пакеты не нужны. Из корня чистой
распаковки выполните одну последовательность:

```bash
python3.12 --version
cd source/runner
python3.12 -m unittest discover -v
python3.12 -m unittest discover -s replay -v
python3.12 -m unittest discover -s tests -v
python3.12 run_replay.py --cases ../cases/cases.json --output ../../evidence/reproduced
python3.12 demo_corruption.py
```

При ошибке тестов сохраните полный stdout/stderr и код возврата. Демонстрация
corruption должна различить исходное и изменённое число; её ожидаемый
механический FAIL не является ошибкой самого контура.

Отчёт запуска находится в новом `evidence/reproduced/run-*/evaluations/eval-*`:
`report.html`, `report.md`, `summary.json`. Смысл и Office render остаются
`not_evaluated`. Подробности и команды для рабочего репозитория — `README.md`
и `03_BUILD_AND_RUN_RU.md`. Текущие правки ещё не проверены и ZIP не пересобран.
