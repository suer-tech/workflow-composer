---
type: epic
title: "Эпик 4. Браузер"
parent: initiative-workflow-composer
covers: [CAP-4]
invariants: []
refined: true
sources: ["_bmad-output/initiative-workflow-composer/initiative-workflow-composer.md", "docs/workflow-composer-source.md", "_bmad-output/notes/workflow-composer-source.md"]
---

# Эпик 4. Браузер

## Outcome

Пользователь видит действия и скриншоты браузерного агента при работе с документацией и проверке интерфейса.

## Boundaries

Исходные стори этого эпика:

- **3.2** — Встроенный браузерный агент

Входом проверки служат ID запуска и стори и сценарий браузера. Подключение инструмента к Build и состояния общего графа принадлежат эпику 7.

## Requirements

- **E04-REQ-01** — The browser agent shall use Playwright to navigate public documentation.
- **E04-REQ-02** — The browser agent shall execute interface verification steps through Playwright.
- **E04-REQ-03** — Composer shall stream browser actions for the selected run and story in execution order.
- **E04-REQ-04** — Composer shall display each browser action’s outcome alongside its corresponding screenshot when available.
- **E04-REQ-05** — IF an action screenshot is missing, THEN Composer shall mark the missing frame on the action with its recorded outcome.
- **E04-REQ-06** — WHEN the client reconnects, Composer shall restore the selected run’s story action history.
- **E04-REQ-07** — Composer shall restore browser history without re-executing recorded actions.

## Story coverage matrix

| Исходный ID из ТЗ | Адрес BMAD | Карточка | Проверяемые требования |
| --- | --- | --- | --- |
| **3.2** | 4.1 | [Встроенный браузерный агент](tickets/story-встроенный-браузерный-агент.md) | E04-REQ-01 … E04-REQ-07 |

## Done when

Запустить E2E-сценарий на локальном интерфейсе и увидеть в клиенте действия Playwright и соответствующие скриншоты.

При чтении публичной документации увидеть переход и кадр открытого раздела. В тестовом интерфейсе с кнопкой-счётчиком проверить кадры до и после клика, пропуск промежуточного кадра и двукратное переподключение. История содержит один клик, значение счётчика равно одному.

## Notes

- Decision: 2026-12-09. Независимый агент-представитель владельца согласовал требования эпика и карточку 3.2 «Встроенный браузерный агент» с указанными зависимостями и сценариями приёмки.

- Decision: 2026-12-09. Как связаны записи в клиенте? Представитель владельца согласовал привязку к запуску, стори и кадру действия. При отсутствии кадра остаются исход действия и явная отметка. Основание — трансляция действий и скриншотов в исходной 3.2.
- Decision: 2026-12-09. Что происходит при переподключении? Представитель владельца выбрал восстановление ленты без повторного исполнения кликов. Проверки охватывают публичную документацию и обычные E2E собственного интерфейса.
- Decision: 2026-12-09. Для независимой приёмки браузеру передают идентификаторы запуска и стори через тестовый сценарий. Живой вызов из Build проверяется при интеграции с исполнителем. Исходный ID 3.2 сохранён в карточке и матрице.

## References

[Карта инициативы](../../initiative-workflow-composer.md) · [ТЗ](../../../../docs/workflow-composer-source.md) · [Уточнения](../../../notes/workflow-composer-source.md)
