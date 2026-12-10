# Проблема и baseline

Задача — воспроизводить пользовательские операции и проверять механические
требования, не подменяя смысловую оценку наличием файла или ключевых слов.
Ожидания задаются независимо от mock producer. Пустой файл и неверное число
должны давать FAIL; текст без заказанного файла не закрывает запрос.

Выданный pack: `operation-replay-lab.zip`, ожидаемый SHA-256:
`d807859398e687da2c39b9c9dfa3e3d0bca89dead2acbfff6e2d388dc690edf3`.
Исходная команда: `python3 -m unittest discover -v`.

Сохранённые данные: `evidence/baseline/unittest.log`, `unittest-exit.txt`,
`environment.txt`. Пользовательский baseline закреплён в `efe22e0`;
ранний снимок — `32a4244`, старт исходников — `6242626`.
Builder сравнивает bytes с Git и отдельно извлекает ранний baseline:
`evidence/original-baseline/<commit>/`, происхождение —
`evidence/baseline-provenance.json` в поставке. Поздний GPU-блок пользовательского
environment не считается частью раннего прогона. Логи вручную не исправляются.

Фактические результаты последующей проверки описаны в `05_RESULTS_RU.md`.
Наличие baseline не доказывает проверенность текущего working tree.
