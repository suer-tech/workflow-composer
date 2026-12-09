---
title: Редактируемое предложение Auto
ticket: 5
status: built
risk: medium
route: full
baseline_revision: ec6a1b0f6bbb3c946664bebffd07c0176447152d
context: ["_bmad-output/initiative-workflow-composer/tickets/epic-presets/epic-presets.md", "docs/workflow-composer-source.md", "_bmad-output/initiative-workflow-composer/tickets/epic-phase-settings/epic-phase-settings.md", "_bmad-output/initiative-workflow-composer/tickets/epic-pipeline/epic-pipeline.md"]
---

## Намерение

1.5, E01-REQ-24 … E01-REQ-27, INV-1 и INV-2. Передать промпт и модули Router через реальный адаптер Codex. Проверить обоснование, имя заводского режима или полный пользовательский граф. Вернуть независимое предложение в редактор. При любой ошибке исходные настройки задачи сохраняются.

## План и проверка

1. Опубликовать форму JSON и сигнатуры в docs/integration-settings.md.
2. Реализовать SQLite-шаблоны и копии задач (1.4, 7.3) в wf_composer/settings.py. Транзакция сохраняет весь граф. После перезапуска проверить независимое редактирование двух задач и ошибку до записи.
3. Сохранять роль и фазу для каждой версии промпта (2.7). Проверить конкурирующие сохранения, неизменность снимка и восстановление версий.
4. Реализовать предложение в wf_composer/router.py. Проверить пустое обоснование, неоднозначный ответ, неизвестное имя, неправильный порядок и сбой адаптера. Проверить вызов установленного CLI через общий адаптер.
5. Проверить сопряжение с HTTP и движком по фактическим сигнатурам. Результаты компонентных и сквозных проверок фиксировать отдельно.

## Повторная проверка участка

`test_preset_uses_prompt_and_modules_in_read_only_turn` проверил передачу постановки, модулей и выбранной модели. `test_bad_output_never_changes_selection` проверил сохранность исходного выбора при неоднозначном JSON, неизвестном пресете и отказе адаптера. В Chromium `test_router_proposal_remains_editable_through_normal_launch` применил предложение управляемого Router и запустил изменённый граф.

## Свидетельства приёмки

- **E01-REQ-25.** Браузер показывает обоснование предложения до применения. Пока пользователь его читает, в хранилище ещё нет запуска. [test_router_proposal_remains_editable_through_normal_launch](../../../../../tests/test_config_launch.py#L14)
- **E01-REQ-26.** После редактирования предложения пользователь запускает задачу. Адаптер получает выбранные перед запуском движок планирования и модель исполнителя. [test_router_proposal_remains_editable_through_normal_launch](../../../../../tests/test_config_launch.py#L14)
