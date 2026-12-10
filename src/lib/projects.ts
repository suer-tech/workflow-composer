import { initialStories, type Story } from './workflow';
export const stages = ['BACKLOG', 'TEST-FIRST', 'BUILD', 'VERIFY', 'REVIEW', 'MERGED'] as const;
export type Stage = typeof stages[number];
export type Epic = { description?: string; id: string; title: string };
export type ProjectTask = { id: string; title: string; description: string; epics: Epic[]; stories: Story[] };
export type ComposerProject = { id: string; name: string; path: string; tasks: ProjectTask[] };
export function storyStage(story: Story): Stage {
  if (story.status === 'MERGED' || story.status === 'DONE') return 'MERGED';
  return stages.find(s => s === story.phase) ?? 'BACKLOG';
}
export function storyProgress(story: Story): number { return stages.indexOf(storyStage(story)) * 20; }
export function epicProgress(stories: Story[]): number {
  return stories.length ? Math.round(stories.reduce((sum, s) => sum + storyProgress(s), 0) / stories.length) : 0;
}
export function epicStage(stories: Story[]): Stage {
  const progress = epicProgress(stories);
  return stages[Math.min(5, Math.floor(progress / 20))] ?? 'BACKLOG';
}
export function moveStory(story: Story, stage: Stage): Story {
  return { ...story, phase: stage, status: stage === 'MERGED' ? 'MERGED' : stage === 'BACKLOG' ? 'PENDING' : 'RUNNING', tone: stage === 'MERGED' ? 'success' : stage === 'BACKLOG' ? 'dim' : 'info' };
}
export function makeProjects(): ComposerProject[] {
  return [
    { id: 'atlas', name: 'Atlas Platform', path: '~/projects/atlas', tasks: [
      { id: 'TSK-024', title: 'Добавить авторизацию и управление пользователями', description: 'JWT-авторизация, роли пользователей и защищённые маршруты для Atlas Platform.', epics: [{ id: 'EPIC-01', title: 'Авторизация и пользователи' }, { id: 'EPIC-02', title: 'Профиль и управление доступом' }], stories: [...initialStories.map(s => ({ ...s, epicId: 'EPIC-01' })), { id: 'STR-05', epicId: 'EPIC-02', title: 'Редактирование профиля', branch: 'feat/str-05', added: 0, removed: 0, phase: 'BACKLOG', status: 'PENDING', tone: 'dim' }, { id: 'STR-06', epicId: 'EPIC-02', title: 'Настройки прав доступа', branch: 'feat/str-06', added: 0, removed: 0, phase: 'TEST-FIRST', status: 'RUNNING', tone: 'info' }] },
      { id: 'TSK-023', title: 'Базовая структура проекта', description: 'Каркас приложения, окружение и первые проверки.', epics: [{ id: 'EPIC-01', title: 'Основа приложения' }], stories: [{ ...initialStories[0]!, id: 'STR-01', epicId: 'EPIC-01', title: 'Настройка окружения', phase: 'MERGED', status: 'MERGED', tone: 'success' }] },
      { id: 'TSK-025', title: 'Центр уведомлений', description: 'События, настройки и история уведомлений.', epics: [{ id: 'EPIC-01', title: 'События и доставка' }], stories: [{ ...initialStories[0]!, id: 'STR-01', epicId: 'EPIC-01', title: 'Схема событий', phase: 'BACKLOG', status: 'PENDING', added: 0, removed: 0, tone: 'dim' }] },
    ] },
    { id: 'orbit', name: 'Orbit Console', path: '~/projects/orbit', tasks: [{ id: 'TSK-001', title: 'Мониторинг сервисов', description: 'Состояние сервисов и журнал событий.', epics: [{ id: 'EPIC-01', title: 'Телеметрия' }], stories: [{ ...initialStories[2]!, id: 'STR-01', epicId: 'EPIC-01', title: 'Панель состояния сервисов' }] }] },
  ];
}
