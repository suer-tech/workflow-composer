import { describe, expect, it } from 'vitest';
import { epicProgress, epicStage, makeProjects, moveStory, storyProgress } from '../lib/projects';
import { initialStories } from '../lib/workflow';
describe('Project progress rules', () => {
  it('uses story stages to compute the average epic progress', () => {
    const first = moveStory(initialStories[0]!, 'BUILD');
    const second = moveStory(initialStories[1]!, 'REVIEW');
    expect(storyProgress(first)).toBe(40);
    expect(storyProgress(second)).toBe(80);
    expect(epicProgress([first, second])).toBe(60);
    expect(epicStage([first, second])).toBe('VERIFY');
  });
  it('completes an epic only when all its stories are completed', () => {
    const merged = moveStory(initialStories[0]!, 'MERGED');
    const review = moveStory(initialStories[1]!, 'REVIEW');
    expect(epicProgress([merged, review])).toBe(90);
    expect(epicStage([merged, review])).not.toBe('MERGED');
    expect(epicProgress([merged, moveStory(review, 'MERGED')])).toBe(100);
    expect(epicStage([merged, moveStory(review, 'MERGED')])).toBe('MERGED');
  });
  it('keeps an empty epic at zero', () => { expect(epicProgress([])).toBe(0); expect(epicStage([])).toBe('BACKLOG'); });
  it('moving a story back reduces progress and clears completion', () => {
    const story = moveStory(moveStory(initialStories[0]!, 'MERGED'), 'BUILD');
    expect(story.status).toBe('RUNNING'); expect(storyProgress(story)).toBe(40);
  });
  it('keeps project and task stories isolated', () => {
    const projects = makeProjects();
    const atlas = projects[0]!; const orbit = projects[1]!;
    const updated = { ...atlas, tasks: atlas.tasks.map(t => t.id === 'TSK-024' ? { ...t, stories: t.stories.map(s => moveStory(s, 'MERGED')) } : t) };
    expect(updated.tasks[0]!.stories.every(s => s.status === 'MERGED')).toBe(true);
    expect(orbit.tasks[0]!.stories[0]!.phase).toBe('BUILD');
    expect(updated.tasks[2]!.stories[0]!.phase).toBe('BACKLOG');
  });
});
