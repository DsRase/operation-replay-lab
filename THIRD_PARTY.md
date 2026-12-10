# Происхождение компонентов

- Starter `operation-replay-lab.zip`: Python-модули fixtures/mock/result,
  исходные cases, тест и result v1 schema. Ожидаемый SHA-256 pack:
  `d807859398e687da2c39b9c9dfa3e3d0bca89dead2acbfff6e2d388dc690edf3`.
- `contract/**` и `contracts/operation-event-v2-proposal.schema.json`:
  импорт из работы Марии (`@mnones`), ветка
  `origin/mnones/feature-operation-result`, commit
  `0370d0730715d4787ebfd5793adeff07ae6c0923`. Builder сверяет bytes с Git.
- Runtime: стандартная библиотека Python 3.10–3.12. Внешние pip-пакеты,
  Office renderer и веса моделей не поставляются.

Этот перечень фиксирует происхождение, не назначает компонентам новую лицензию.
Лицензия Плика и установщик не входят в handoff. Права на дальнейшее
распространение выданного pack и импорта требуют согласования с их владельцами.
