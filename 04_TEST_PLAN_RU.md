# План проверки

Команды трёх unittest discovery и mock находятся в `README.md` и
`00_START_HERE_RU.md`. Сохранять полный stdout/stderr, exit code и hashes входов.

Обязательные проверки:

- Шесть cases из `replay/cases.json`: файлы CSV/DOCX/PPTX и lifecycle операций.
- Независимое число CSV: исходный файл проходит, изменение 100 → 200 даёт FAIL
  (`demo_corruption.py`); expected не извлекается из producer.
- Пустые и отсутствующие файлы, неправильные package/XML и обязательные блоки
  дают FAIL. Хороший текст не заменяет файл.
- Обычный ответ без содержательных ожиданий не получает смысловой PASS.
- Timeout, Stop, tool_error различимы; отмена ожидает cleanup.
- Два чата не смешивают состояние; поздняя/чужая identity не отменяет задачу.
- Retry использует другой seed и сохраняет все попытки, включая первый FAIL.
- Переоценка сохраняет raw bytes и старые оценки; повреждение manifest выявляется.
- Новый hidden case подаётся через `--cases` без изменения runner.
- Чистая распаковка запускается без Git/PYTHONPATH; сверяются manifest и состав ZIP.

Основные тесты: `replay/test_runner.py`, `tests/test_replay_lifecycle.py`,
`tests/test_build_handoff.py`, starter `test_operation_result.py`, импортированные
`contract/test_*.py`. Наличие теста не является доказательством его прохождения.
Реальный r8, Office render и отдельная смысловая вычитка требуют доступного
стенда/проверяющего; пока `not_evaluated`. Новые тесты сейчас не запускались.
