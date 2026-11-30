/** 左侧栏的一级菜单：资料库、分析库、交易。同一时间只展开一个，记住展开的是哪个。 */
export type RailGroup = 'library' | 'analysis' | 'trade';

const GROUPS: readonly string[] = ['library', 'analysis', 'trade'];
const NONE = 'none';
const sessionPreferences = new Map<string, string>();
const preferenceKey = (userId: string) => `youjulab:rail-open-group:${userId}`;

/** 返回展开的一级菜单，null 表示全部折叠。没有保存过时用 fallback（通常是当前页面所在的菜单）。 */
export function openRailGroup(userId: string, fallback: RailGroup = 'library'): RailGroup | null {
  const key = preferenceKey(userId);
  let saved: string | null | undefined;
  try { saved = localStorage.getItem(key); }
  catch { /* Storage can be unavailable in private/restricted environments. */ }
  if (saved !== NONE && !GROUPS.includes(saved ?? '')) saved = sessionPreferences.get(key);
  if (saved === NONE) return null;
  return GROUPS.includes(saved ?? '') ? saved as RailGroup : fallback;
}

export function saveOpenRailGroup(userId: string, group: RailGroup | null) {
  const key = preferenceKey(userId);
  const value = group ?? NONE;
  sessionPreferences.set(key, value);
  try { localStorage.setItem(key, value); }
  catch { /* Keep this session usable even if the preference cannot be persisted. */ }
}

export function rememberRailEntry(userId: string, group: RailGroup, entry: string) {
  const key = `youjulab:rail-last-entry:${userId}:${group}`;
  sessionPreferences.set(key, entry);
  try { localStorage.setItem(key, entry); } catch { /* Session fallback. */ }
}

export function lastRailEntry<T extends string>(userId: string, group: RailGroup, allowed: readonly T[], fallback: T): T {
  const key = `youjulab:rail-last-entry:${userId}:${group}`;
  let value = sessionPreferences.get(key);
  try { value = localStorage.getItem(key) ?? value; } catch { /* Session fallback. */ }
  return allowed.includes(value as T) ? value as T : fallback;
}
