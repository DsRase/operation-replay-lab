# Декларативные replay cases

Актуальная граница — `replay/runner.py`; файл описывает его вход, а не новую
JSON Schema вместо неизменного `contracts/operation-result-v1.schema.json`.
Вход — непустой JSON-массив объектов. Обязательны объекты `mock` и `expected`;
существующий формат `id/request/mock/expected` сохранён. Неизвестные поля case
и ожиданий отвергаются. Hidden case передаётся через `--cases`, runner менять не нужно.

- `id`: идентификатор сценария; `request`: исходная строка или JSON-запрос,
  сохраняется без перефразирования.
- `chatId`: непустая строка; по умолчанию отдельный чат. В одном чате исполнение
  последовательное, разные чаты могут работать одновременно.
- `model`: объект параметров. `seed` — целое число, по умолчанию 0. Прочие
  параметры передаются и сохраняются без придуманного соответствия реальной модели.
- `timeoutSeconds`: конечное неотрицательное число, по умолчанию 30.
- `stopAfterSeconds`: конечное неотрицательное число, запланированный mock Stop.
- `retry`: например `{"seeds":[17,29],"on":["timeout","tool_error","failed"]}`.
  Все seed, включая исходный, различаются. По умолчанию повторяются timeout,
  tool_error, adapter_error, failed. Для cancelled нужно явное включение.
  Все попытки остаются в отчёте; повтор не стирает первый fail.

`mock` поддерживает `state`, `assistantMessage`, точный JSON `response`, v1
`errors`, `delaySeconds`, `raiseError`, `artifacts`, синтетические `events`.
`bySeed` — словарь переопределений по десятичной строке seed. Артефакт задаёт
относительный `path`, starter `fixture` либо UTF-8 `text`, необязательные
`delaySeconds` и отрицательный `missing`. Mock не является эталоном ожиданий.

`expected` поддерживает `state`, `assistantMessage`, `errorCodes`, `artifacts`.
Пустой `artifacts` требует отсутствия заявленных артефактов; пропуск поля не
проверяет список. `semanticStatus` принят для legacy-совместимости, но не меняет
итоговый смысловой `not_evaluated`. Ожидания не выводятся из слов запроса.

Поля каждого ожидаемого артефакта:
- `path`: относительный путь внутри workspace;
- `minBytes`: целый минимум; даже при 0 пустой файл не проходит;
- `csvRows`: точные независимые строки и ячейки CSV, все значения — строки;
- `contains`: обязательные UTF-8 фрагменты;
- `zipMembers`: обязательные имена частей пакета;
- `xmlContains`: словарь имя XML-части → массив заказанных текстовых блоков;
- `slideCount`: точное число слайдов.

Заявленные размер и digest должны соответствовать bytes. DOCX/PPTX проверяются
на уровне package/XML, это не визуальный render и не гарантия открытия Office.
Хороший текст не заменяет файл. Числа задаются независимо в `csvRows`, не берутся
из producer. Механический `signal`: `pass`, `fail`, `not_evaluated`; при отсутствии
ожиданий — `not_evaluated`. Lifecycle/presence может пройти для обычного ответа,
но смысл всегда `not_evaluated`; единого балла качества нет.

Пример независимого ожидания:
```json
[{"id":"number-check","request":"Сохрани таблицу","model":{"seed":13},
  "mock":{"state":"succeeded","artifacts":[{"path":"result.csv","text":"item,value\nsynthetic,42\n"}]},
  "expected":{"state":"succeeded","artifacts":[{"path":"result.csv","csvRows":[["item","value"],["synthetic","42"]]}]}}]
```
Смена mock-числа 42 на 43 без изменения expected должна дать механический fail;
этот документ не утверждает, что пример был запущен.
