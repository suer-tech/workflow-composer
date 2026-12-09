# JSON-контракт настроек v1

`wf_composer.config` предоставляет `PHASES` (tuple), `factory_presets()` (словарь fast, standard, deep), `factory_preset(name)`, `normalise_config(config)` и `effective_phases(config)` (список имён). Все операции возвращают независимые копии. Ключи `phases` передаются ровно в порядке таблицы. Сортировка ключей JSON при записи разрушает этот порядок. Канонические идентификаторы пресетов — fast, standard, deep. Конструктор и Auto создают редактируемые конфигурации.

Оболочка содержит `schema_version: 1`, `preset_name`, `phases` и `completion: {"auto_commit":false,"report":true}`. Отчёт обязателен. Запись каждой фазы имеет следующую форму.

```json
{"enabled":true,"model":null,"settings":{},"gate":{"mode":"off","model":null,"reviewers":["judge"],"reviewer_models":{},"human_condition":"always","max_retries":2}}
```

Модель задаётся строкой, null использует модель окружения. gate.reviewer_models содержит переопределения модели по имени ревьюера, например {"judge":"my-model"}. При отсутствии переопределения используется gate.model. Режимы gate — off, agent, human, hybrid. human_condition принимает always или on_findings. Параметры, модели и gate выключенной фазы остаются в снимке. Build выключает в эффективной последовательности verify, review и approve. Восемь флагов enabled обязательны, пропущенные необязательные поля берутся из нейтрального профиля fast. Неизвестные поля и значения отклоняются с ValueError.

| Фаза | Поля settings и значения |
| --- | --- |
| enrich | depth (short, medium, edge_cases), respondent (human, ai_panel), code_research, use_glossary, use_kb (bool), enrichment (auto, human_edit) |
| architect | mermaid, use_kb (bool). Обязательное согласование задают gate.mode=hybrid либо human, human_condition=always. |
| plan | engine (plan.md, bmad, openspec, speckit, superpowers), auto_slice (bool) |
| test_first | cfg (bool). Включение фазы задаёт TDD. |
| build | browser_tool (bool), max_corrections (целое ≥0) |
| verify | post_code (bool), language (непустая строка, auto для выбора языка проекта), checks (список назначений из test, lint, mutation, sast, dast, complexity, coverage) |
| review | trigger (immediate, pre_commit, manual), roles (подмножество security, correctness, test_completeness, architecture_compliance), adversarial (bool), clean_runs_required (целое ≥1), threshold_verdict (pass, reject), thresholds (cyclomatic, cognitive, duplication, crap; каждый порог null либо число ≥0, дубликаты в процентах) |
| approve | condition (always, any_trigger), triggers (подмножество ddd_core, security, contract). Пауза при исчерпании попыток регулируется build.max_corrections. |

Deep использует отдельное обязательное согласование Architect и условный общий Approve с triggers=["ddd_core"]. При любом пресете измеренное покрытие попадает в отчёт, у покрытия нет порога приёмки. В режиме TDD создание тестов в Verify применяется только при выключенном Test-First.
