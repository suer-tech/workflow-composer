export type Gate = 'OFF' | 'AGENT' | 'HUMAN' | 'HYBRID';
export type Phase = { id: number; name: string; model: string; enabled: boolean; gate: Gate; steps: { label: string; enabled: boolean }[] };
export const gates: Gate[] = ['OFF', 'AGENT', 'HUMAN', 'HYBRID'];
export function nextGate(gate: Gate): Gate { return gates[(gates.indexOf(gate) + 1) % gates.length] ?? 'OFF'; }
export function isBlocked(phases: Phase[], id: number): boolean { return id >= 6 && !(phases.find(p => p.id === 5)?.enabled ?? true); }
export function makePhases(): Phase[] {
  return [
    ['ENRICH', 'o3', 'HUMAN', ['Анализ контекста', 'Уточнение требований', 'Спецификация']],
    ['ARCHITECT', 'o3', 'HYBRID', ['Исследование проекта', 'Архитектурные решения', 'Оценка рисков']],
    ['PLAN', 'o3', 'HUMAN', ['Декомпозиция задачи', 'Зависимости Story', 'План реализации']],
    ['TEST-FIRST', 'codex', 'AGENT', ['Тестовые сценарии', 'Написание тестов', 'Red phase']],
    ['BUILD', 'codex', 'OFF', ['Реализация', 'Рефакторинг', 'Коммит изменений']],
    ['VERIFY', 'codex', 'AGENT', ['Тесты и типизация', 'Проверка браузера', 'Проверка критериев']],
    ['REVIEW', 'o3', 'HYBRID', ['Ревью изменений', 'Безопасность', 'Проверка качества']],
    ['APPROVE', 'human', 'HUMAN', ['Сводный diff', 'Приёмка результата', 'Завершение задачи']],
  ].map((row, i) => ({ id: i + 1, name: row[0] as string, model: row[1] as string, gate: row[2] as Gate, enabled: true, steps: (row[3] as string[]).map(label => ({ label, enabled: true })) }));
}
export type Story = { description?: string; epicId?: string; id: string; title: string; branch: string; added: number; removed: number; phase: string; status: string; tone: string };
export const initialStories: Story[] = [
  { id: 'STR-01', title: 'Модель данных и миграции', branch: 'feat/str-01', added: 186, removed: 24, phase: 'REVIEW', status: 'READY TO MERGE', tone: 'success' },
  { id: 'STR-02', title: 'API авторизации и сессии', branch: 'feat/str-02', added: 142, removed: 18, phase: 'VERIFY', status: 'WAITING FOR HUMAN', tone: 'primary' },
  { id: 'STR-03', title: 'Интерфейс входа и регистрации', branch: 'feat/str-03', added: 238, removed: 42, phase: 'BUILD', status: 'RUNNING', tone: 'info' },
  { id: 'STR-04', title: 'Интеграционные тесты', branch: 'feat/str-04', added: 94, removed: 6, phase: 'TEST-FIRST', status: 'RUNNING', tone: 'info' },
];
