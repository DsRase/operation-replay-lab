# Воспроизводимый regression replay Плика

Декларативные сценарии, независимые механические проверки файлов,
timeout/Stop/retry, сохранение исходных ответов и сборка handoff.
Python 3.10–3.12, только стандартная библиотека; установка pip-пакетов не нужна.

Формат сценариев: `CASE_SCHEMA.md`. Интеграция: `ADAPTER_CONTRACT.md`.
Архитектура: `02_ARCHITECTURE_RU.md`; старт из ZIP: `00_START_HERE_RU.md`.

В рабочем репозитории команды выполняются из его корня:

```bash
python3.12 -m unittest discover -v
python3.12 -m unittest discover -s replay -v
python3.12 -m unittest discover -s tests -v
python3.12 run_replay.py --cases replay/cases.json --output evidence/reproduced
python3.12 demo_corruption.py
```

Новые сценарии передаются через `--cases path/to/cases.json` без изменения runner.
Переоценка: `python3.12 run_replay.py --reevaluate evidence/reproduced/run-REPLACE`,
где run-REPLACE — фактический каталог запуска. Raw и их hashes не меняются;
новая оценка записывается в `evaluations/eval-*`. Все попытки retry остаются
в отчёте. CLI exit 1 означает хотя бы один mechanical fail; exit 0 не означает
успех r8, визуального отображения или качества ответа.

## Сборка handoff

Из рабочего Git-репозитория нужны объекты `6242626`, `32a4244`, `efe22e0`
и `0370d07`. Запись проверки — `handoff/verification.json`, формат —
`handoff/verification.template.json`. `reviewed_files` содержит SHA-256 входов
на момент проверки; `checks` — точную команду, наблюдение, путь лога в
`evidence/final/` и его SHA-256. После изменений прежние hashes и результаты
не заменяются текущими без повторной проверки. Для снимка входов:

```bash
python3.12 -c 'import json; from tools.build_handoff import inputs, sha; print(json.dumps({n: sha(b) for n,b in inputs().items()}, ensure_ascii=False, indent=2))'
```

После проверки, при существующем каталоге `dist/`:

```bash
python3.12 tools/build_handoff.py --verification handoff/verification.json --output-dir dist
```

Builder создаёт `dist/Гутник_PLIC_YYYY-MM-DD.zip`, не перезаписывает существующий
архив и печатает его SHA-256. `manifest.sha256.json` покрывает содержимое, кроме
самого manifest. При изменении входов относительно проверки в metadata остаются
исторические статусы, а текущая проверенность — `not_evaluated`.

В распакованном ZIP команды запуска выполняются из `source/runner/`:
там сохранены starter, `replay/`, `contract/`, `contracts/` и `tests/`.
Используйте те же команды выше; новые evidence появятся под `source/runner/evidence/`.
Корневые `tests/` — копия, запускать следует каноническую рядом с модулями.
Сверьте manifest и выполните тесты/mock из чистой распаковки без Git и PYTHONPATH.
Повторная сборка handoff из ZIP требует исходного Git-репозитория.

## Происхождение данных

`contract/**` и event v2 proposal импортированы из работы Марии (`@mnones`),
SHA `0370d0730715d4787ebfd5793adeff07ae6c0923`, без изменения реализации.
Result v1 остаётся входным контрактом. Наличие импорта не доказывает интеграционный PASS.

Baseline пользователя в `evidence/baseline/` сверяется с `efe22e0`.
Раннее состояние `32a4244` извлекается отдельно в
`evidence/original-baseline/<commit>/`; различия и hashes записываются в
`evidence/baseline-provenance.json`. Исходные evidence не переписываются.
Старые `evidence/runs/`, `evidence/corruption/` и `evidence/final/` описывают
исторические запуски, а не проверенность текущего working tree.

## Ограничения и состояние проверки

- Историческая проверка portable tests завершилась с fail в retry-тесте
  (`evidence/final/logs/01-root.stderr.log`). Последующие исправления требуют
  повторного прогона; clean unpack и ZIP-аудит — `not_evaluated`.
- Реальный r8 API не подключён: `--adapter r8` возвращает unavailable /
  `not_evaluated` без сети. Windows/macOS native не проверены.
- DOCX/PPTX проверяются как package/XML; нативное открытие и Office render
  не проверены. Смысл ответов — `not_evaluated`, общего балла качества нет.
- Адаптер требует кооперативной asyncio cancellation; универсальное завершение
  некооперативного кода и дочерних процессов не реализовано.
- Дополнительные шесть stretch-сценариев не реализованы. Snapshot фиксирует вход,
  но не гарантирует одинаковые UUID, timings или будущие ответы модели.
- Read-only raw и manifest обнаруживают случайные изменения, но не заменяют
  подпись и внешнее доверенное хранение digest.
- Builder исключает cache/venv/.git, ссылки и ключевые типы файлов. Состав
  evidence проверяется отдельно: в поставку не входят приватные документы,
  токены, установщик и лицензия Плика. Внешние runtime-пакеты не поставляются.
