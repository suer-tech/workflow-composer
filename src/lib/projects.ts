import projectSeed from '../../wf_composer/static/demo-projects.json';
import type { Story } from './workflow';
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
  return structuredClone(projectSeed);
}
