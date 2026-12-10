# Technical limitations

Runner проверяет используемое подмножество OperationResult v1, причинные ID,
терминальное состояние и независимые artifact expectations. Это не полный
JSON Schema validator и не автоматический судья смысла.

Event v2 proposal и импортированный merge/verifier не превращают собственный
lifecycle-журнал replay в продуктовый поток событий. Producer и mapping
capabilities должны быть согласованы отдельно; внутренние модули Плика не
угадываются. Verifier contract поддерживает CSV/JSON/TXT, не Office render.

Retries сохраняют все исходы, включая неудачный; успешная поздняя попытка не
стирает ранний FAIL. Кооперативная cancellation не гарантирует остановку
blocking native вызова, detached thread или процесса.

Evidence append-only и manifests защищают от незаметной случайной правки,
но владелец файлов может заменить и данные, и hashes. Для доверенной передачи
нужно внешнее хранение digest/подписи. Builder зависит от исходного Git и
исторических объектов, поэтому из одного handoff ZIP повторно не собирается.

Текущая проверенность, native/r8/render/privacy ограничения —
`05_RESULTS_RU.md`, `06_SECURITY_AND_PRIVACY_RU.md`, `07_LIMITATIONS_RU.md`.
