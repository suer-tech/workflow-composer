import { describe, expect, it } from 'vitest';
import { makePhases, isBlocked, nextGate } from '../lib/workflow';
describe('Workflow rules', () => {
  it('blocks Verify, Review and Approve when Build is disabled', () => {
    const phases = makePhases().map(p => p.id === 5 ? { ...p, enabled: false } : p);
    for (const id of [6, 7, 8]) expect(isBlocked(phases, id)).toBe(true);
    expect(isBlocked(phases, 4)).toBe(false);
  });
  it('unblocks dependent phases when Build is enabled', () => {
    for (const id of [6, 7, 8]) expect(isBlocked(makePhases(), id)).toBe(false);
  });
  it('cycles gates in the specified order', () => {
    expect(nextGate('OFF')).toBe('AGENT'); expect(nextGate('AGENT')).toBe('HUMAN');
    expect(nextGate('HUMAN')).toBe('HYBRID'); expect(nextGate('HYBRID')).toBe('OFF');
  });
});
