import { describe, expect, it, vi } from 'vitest';
import { addPdfFolder, deletePdfFolder, folderMatches, placePdf, pdfsInFolder } from './pdf-folders';
import type { ProjectGroupStore } from './project-groups';

vi.mock('../office-client/client', () => ({ office: { json: vi.fn() } }));

describe('project grouping uses the PDF folder operations', () => {
  it('supports nested groups and lifts projects without deleting them', () => {
    const store: ProjectGroupStore = { folders: [], placements: {}, collapsed: {} };
    const parent = addPdfFolder(store, null, '研究')!;
    const child = addPdfFolder(store, parent.id, '科技')!;
    const sub = addPdfFolder(store, child.id, '互联网')!;
    placePdf(store, 'tencent', child.id);
    placePdf(store, 'other', sub.id);
    expect(folderMatches(parent, '腾讯', id => id === 'tencent' ? '腾讯控股' : '', store)).toBe(true);
    deletePdfFolder(store, child.id);
    expect(store.placements.tencent).toBe(parent.id);
    expect(parent.children.map(group => group.id)).toEqual([sub.id]);
    deletePdfFolder(store, parent.id);
    expect(pdfsInFolder(store, null, ['tencent', 'other', 'unassigned'])).toEqual(['tencent', 'unassigned']);
    expect(store.placements.other).toBe(sub.id);
  });
});

it('isolates cached groups by user and does not accept failed saves into cache', async () => {
  vi.resetModules();
  const { office } = await import('../office-client/client');
  const json = vi.mocked(office.json);
  json.mockReset();
  const groups = await import('./project-groups');
  json.mockResolvedValueOnce({ folders: [], placements: {}, collapsed: {} });
  await groups.hydrateProjectGroups('alice');
  expect(groups.loadProjectGroups('bob')).toBeUndefined();
  json.mockRejectedValueOnce(new Error('offline'));
  await expect(groups.saveProjectGroups('alice', { folders: [{ id: 'g', name: '新组', children: [] }], placements: {}, collapsed: {} })).rejects.toThrow('offline');
  expect(groups.loadProjectGroups('alice')?.folders).toEqual([]);
  json.mockResolvedValueOnce({});
  await groups.saveProjectGroups('alice', { folders: [{ id: 'g', name: '新组', children: [] }], placements: {}, collapsed: {} });
  expect(groups.loadProjectGroups('alice')?.folders[0].name).toBe('新组');
  expect(groups.loadProjectGroups('bob')).toBeUndefined();
});
