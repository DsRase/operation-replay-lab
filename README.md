# Operation result and replay lab

Starter отделяет попытки инструмента от итогового результата и механическую
проверку от смысловой оценки. Не добавляйте текст ответа от имени модели.

`cases.json` содержит шесть обезличенных сценариев, `mock_api.py` воспроизводит
события и создаёт артефакты только во временном workspace, а `fixtures.py`
строит маленькие CSV/DOCX/PPTX без Office и сети. Это вход для обязательного
mock run, не готовый судья и не копия внутреннего API Плика.

Базовый `OperationResult` показывает причинные ID и разделение mechanical /
semantic, но не реализует полный merge переходов. Зелёный starter-тест означает
только, что набор распакован и исходная механика воспроизводится.

После baseline Мария создаёт `contract/`, Вадим - `replay/` и свои
`replay/fixtures/`. Корневые starter-файлы остаются общим входным контрактом.


## Запуск mock-сценариев

Из корня проекта на Python 3.12:

```bash
python3.12 run_replay.py
```

Программа запускает шесть сценариев через mock и сохраняет результаты и созданные файлы в новую папку внутри `evidence/runs/`. Исходные сведения об окружении и вывод тестов находятся в `evidence/baseline/`.

Демонстрация проверки правильного и намеренно испорченного CSV:

```bash
python3.12 demo_corruption.py
```

Результаты и оба файла сохраняются в новой папке внутри `evidence/corruption/`. Команды используют mock; настоящий Плик не подключён, а сценарий Stop возвращает заранее заданное состояние.

Тесты runner из корня проекта:

```bash
python3.12 -m unittest discover -s replay -v
```

В Windows PowerShell используйте те же команды, заменив `python3.12` на `python`:

```powershell
python run_replay.py
python demo_corruption.py
python -m unittest discover -s replay -v
```
