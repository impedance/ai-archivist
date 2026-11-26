# Spec migration plan — от legacy-тестов к исполняемым Gherkin-спецификациям

Статус на ветке Issue #3 (первый checkpoint): миграция API-уровня завершена,
остатки явно учтены ниже. Политика: `docs/focused-specs.md` (PR #10) —
постоянные продуктовые тесты только в Gherkin; статика/safety/bench — отдельный инструментарий.

## Аудит существовавших проверок (master @ bd3fbcc)

| Проверка | Требование | Чёрный ящик? | Переживёт замену реализации? | Дубликат? | Решение |
|---|---|---|---|---|---|
| test_api AC06 (индекс/идемпотентность) | RFC AC06 | да (HTTP) | да | нет | → `archive_lifecycle.feature` |
| test_api AC05 (папка/4 артефакта) | RFC AC05 | да | да | нет | → `archive_lifecycle.feature` (2 сценария) |
| test_api AC08 (битый/запрещённый) | RFC AC08 | да | да | нет | → `robustness.feature` |
| test_api AC10 (дубликат/traversal/категория) | RFC AC10 | да | да | нет | → `robustness.feature` |
| test_agent_read AC09 | RFC AC09 | да | да | нет | → `agent_read.feature` |
| test_llm_adapter AC04 mocked | RFC AC04 | да (fake HTTP на границе провайдера) | да | нет | → `llm_classification.feature` |
| test_llm_adapter AC08 ×2 (429/garbage) | RFC AC08 | да | да | нет (параметризация) | → `llm_classification.feature` (Outline) |
| test_static (node --check инлайн-JS) | нет (инструмент) | н/д | н/д | н/д | остаётся tooling, гоняется в `make check` |
| test_smoke_safety ×2 | нет (защита контура) | н/д | н/д | н/д | остаётся tooling, гоняется в `make check` |
| test_e2e (Playwright, isolated stack) | RFC AC02-chain | да (браузер) | да | нет | **legacy**: план ниже |

Лишних (без требования / на внутренности / ради количества): не выявлено —
все продуктовые проверки имели привязку к AC. Найдено одно реальное
расхождение формы API (см. «Находки»).

## Что осталось в legacy и почему

1. `tests/test_e2e.py` — сквозная цепочка upload → review → approve → archive →
   download через браузер против изолированного стека. Не мигрирован: требует
   Docker + Playwright-браузеры (в `make verify`, не в быстром контуре), а его
   проза уже Given–When–Then-читаема. Кандидат на обёртку в Gherkin-сценарий с
   тегом `@e2e` следующим checkpoint'ом — без изменения смысла.
2. `tests/test_review_preview.py` — вне моего scope: принадлежит PR #4
   (codex/issue-3-review-ui), не трогаю и не дублирую.
3. `test_static.py`, `test_smoke_safety.py` — не продуктовые тесты по политике
   PR #10; выполняются в `make check` как tooling. Перенос в `scripts/` —
   опционально, ценности не добавляет.

## Находки миграции (исправлены в этой ветке)

- `created_at` отдавался float (unix timestamp из `dbmod.now()`), контракт
  зафиксировал `float` вместо молчаливого `str`.
- `suggestion: {}` при отказе LLM расширялся типизированной границей в
  объект defaults (`category_id="other"` — UI preselect'ил бы «Прочее»).
  `public_doc` нормализует пустое предложение в `null`; фронт уже защищён
  (`|| {}`), тесты `assert not suggestion` проходят для обоих.
- Negative controls: ручная правка `api-types.d.ts` → `--check` exit 1;
  смена типа `approved_category` → 8/9 сценариев красные. Откачено.
