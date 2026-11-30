import { afterEach, describe, expect, it, vi } from 'vitest';
import { openRailGroup, saveOpenRailGroup, rememberRailEntry, lastRailEntry } from './library-preference';

afterEach(() => vi.unstubAllGlobals());

describe('rail group preference', () => {
  it('restores the last page per group and user, rejecting obsolete entries', () => {
    const values = new Map<string, string>();
    vi.stubGlobal('localStorage', { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => values.set(key, value) });
    rememberRailEntry('navigation-alice', 'analysis', 'information');
    rememberRailEntry('navigation-alice', 'trade', 'paper');
    expect(lastRailEntry('navigation-alice', 'analysis', ['valuation', 'information'], 'valuation')).toBe('information');
    expect(lastRailEntry('navigation-alice', 'trade', ['portfolio', 'paper'], 'portfolio')).toBe('paper');
    expect(lastRailEntry('navigation-bob', 'trade', ['portfolio', 'paper'], 'portfolio')).toBe('portfolio');
    expect(lastRailEntry('navigation-alice', 'analysis', ['valuation'], 'valuation')).toBe('valuation');
  });
  it('keeps one open group and remembers when all are collapsed', () => {
    const values = new Map<string, string>();
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => values.set(key, value),
    });
    expect(openRailGroup('default')).toBe('library');
    expect(openRailGroup('default', 'trade')).toBe('trade');
    saveOpenRailGroup('default', 'analysis');
    expect(openRailGroup('default', 'trade')).toBe('analysis');
    expect(values.get('youjulab:rail-open-group:default')).toBe('analysis');
    saveOpenRailGroup('default', null);
    expect(openRailGroup('default')).toBeNull();
  });

  it('restores persisted preferences independently for each user', () => {
    vi.stubGlobal('localStorage', { getItem: (key: string) => key.endsWith(':alice') ? 'trade' : null });
    expect(openRailGroup('alice')).toBe('trade');
    expect(openRailGroup('bob')).toBe('library');
  });

  it('ignores an unknown saved value', () => {
    vi.stubGlobal('localStorage', { getItem: () => 'unknown' });
    expect(openRailGroup('carol', 'analysis')).toBe('analysis');
  });

  it('still toggles when browser storage is unavailable', () => {
    vi.stubGlobal('localStorage', {
      getItem: () => { throw new Error('blocked'); },
      setItem: () => { throw new Error('blocked'); },
    });
    expect(openRailGroup('restricted')).toBe('library');
    saveOpenRailGroup('restricted', 'trade');
    expect(openRailGroup('restricted')).toBe('trade');
    saveOpenRailGroup('restricted', null);
    expect(openRailGroup('restricted')).toBeNull();
  });
});
