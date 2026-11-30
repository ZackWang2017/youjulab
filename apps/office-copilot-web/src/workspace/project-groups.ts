import { office } from '../office-client/client';
import type { PdfFolderStore } from './pdf-folders';

export type ProjectGroupStore = PdfFolderStore;
const cache = new Map<string, ProjectGroupStore>();
const pending = new Map<string, Promise<ProjectGroupStore>>();

export function loadProjectGroups(userId: string): ProjectGroupStore | undefined {
  return cache.get(userId);
}

export function hydrateProjectGroups(userId: string): Promise<ProjectGroupStore> {
  const cached = cache.get(userId);
  if (cached) return Promise.resolve(cached);
  const inFlight = pending.get(userId);
  if (inFlight) return inFlight;
  const task = office.json<ProjectGroupStore>('/project-groups').then(row => {
    const next = { folders: row.folders, placements: row.placements, collapsed: row.collapsed };
    cache.set(userId, next);
    return next;
  }).finally(() => pending.delete(userId));
  pending.set(userId, task);
  return task;
}

export async function saveProjectGroups(userId: string, store: ProjectGroupStore) {
  const next = JSON.parse(JSON.stringify(store)) as ProjectGroupStore;
  await office.json('/project-groups', { method: 'PUT', body: JSON.stringify(next) });
  cache.set(userId, next);
}
