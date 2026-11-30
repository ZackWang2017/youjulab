import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';

vi.mock('../office-client/client', () => ({ office: { json: vi.fn() }, clearPdfFileCache: vi.fn() }));
vi.mock('../remote/client', () => ({ remoteToken: vi.fn() }));

beforeEach(() => {
  vi.resetModules();
  vi.stubGlobal('window', { dispatchEvent: vi.fn() });
  vi.stubGlobal('CustomEvent', class { constructor(public type: string, public init: unknown) {} });
});
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); });

it('updates recent titles in place after either rename form succeeds', () => {
  const main = readFileSync(new URL('../main.ts', import.meta.url), 'utf8');
  const edit = main.slice(main.indexOf('async function editAsset('), main.indexOf('async function editProject('));
  expect(edit).toContain('workspace.recentAssets = workspace.recentAssets.map(item => item.id === id ? { ...item, name: updated.name } : item)');
  expect(edit).not.toContain('loadRecentAssets');
});

it.each(['pdf', 'document', 'sheet', 'mindmap', 'diagram', 'research', 'project_plan'] as const)(
  'keeps the renamed %s title when reopening from cache without replacing its body', async kind => {
    const { session, json, old } = await fixture();
    const asset = { ...old, kind };
    session.cacheAsset(asset);
    json.mockResolvedValueOnce({ ...asset, name: '新名称', revision: 1, content: undefined });
    await session.renameAsset(asset.id, '新名称');
    const reopened = await session.getAsset(asset.id);
    expect(reopened.name).toBe('新名称');
    expect(reopened.content).toEqual(asset.content);
    expect(reopened.revision).toBe(1);
    expect(json).toHaveBeenCalledTimes(1);
  },
);

async function fixture(kind: 'mindmap' | 'document' = 'mindmap') {
  const session = await import('./session');
  const { office } = await import('../office-client/client');
  const json = vi.mocked(office.json);
  const old = {
    id: 'map', project_id: 'p', name: '大纲', kind,
    revision: 0, updated_at: '', content: kind === 'document'
      ? { type: 'doc', content: [{ type: 'paragraph' }] }
      : { nodeData: { id: 'root', topic: '大纲', children: [] } },
  };
  const latest = { ...old, revision: 1, content: { nodeData: {
    id: 'root', topic: '大纲', children: [{ id: 'book', topic: '行业研究' }],
  } } };
  session.cacheAsset(old);
  json.mockImplementation(async path => path === '/assets/map' ? latest : path === '/assets/map?meta=1' ? { revision: 1 } : {});
  return { session, json, old, latest };
}

it('opens cached mind maps immediately and only inspects metadata until reload is confirmed', async () => {
  const { session, json, old, latest } = await fixture();
  expect((await session.openAsset('map', false)).asset).toEqual(old);
  expect(json).not.toHaveBeenCalledWith('/assets/map', expect.anything());
  expect(json).toHaveBeenCalledWith('/assets/map/select?track_recent=false', { method: 'POST' });
  expect(await session.newerAssetRevision('map')).toBe(1);
  expect(json).toHaveBeenCalledWith('/assets/map?meta=1', { cache: 'no-store' });
  expect(await session.getAsset('map')).toEqual(old);
  expect(session.knownRevision('map')).toBe(0);
  expect(await session.getAsset('map', { force: true })).toEqual(latest);
});

it('opens document bodies from cache and reloads only after an explicit force request', async () => {
  const { session, json, old } = await fixture('document');
  const fresh = { ...old, revision: 2, content: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: '外部更新' }] }] } };
  json.mockImplementation(async path => path === '/assets/map' ? fresh : path === '/assets/map?meta=1' ? { revision: 2 } : {});
  expect((await session.openAsset('map', false)).asset).toEqual(old);
  expect(json.mock.calls.map(call => call[0])).toEqual(['/assets/map/select?track_recent=false']);
  expect(await session.newerAssetRevision('map')).toBe(2);
  expect(await session.getAsset('map')).toEqual(old);
  expect(session.knownRevision('map')).toBe(0);
  expect(await session.getAsset('map', { force: true })).toEqual(fresh);
});

it('uses the same conflict resolution for an externally changed document draft', async () => {
  const { session, json, old } = await fixture('document');
  const fresh = { ...old, revision: 2, content: { type: 'doc', content: [] } };
  json.mockImplementation(async path => path === '/assets/map' ? fresh : { revision: 2 });
  session.queueSave('map', { type: 'doc', content: [{ type: 'paragraph' }] });
  expect(await session.newerAssetRevision('map')).toBe(2);
  expect(session.pauseForExternalChange('map')).toBe(true);
  await session.flushSave();
  expect(json.mock.calls.some(call => call[1]?.method === 'PUT')).toBe(false);
  await session.resolveSaveConflict('map', 'discard');
  expect(await session.getAsset('map')).toEqual(fresh);
  expect(session.hasUnsavedWork()).toBe(false);
});

it('keeps existing spreadsheet fast-open caching unchanged', async () => {
  const { session, json, old } = await fixture();
  const sheet = { ...old, kind: 'sheet' as const, content: { sheets: { a: {} } } };
  session.cacheAsset(sheet);
  expect((await session.openAsset('map')).asset).toEqual(sheet);
  expect(json).toHaveBeenCalledTimes(1);
  expect(json.mock.calls[0][0]).toBe('/assets/map/select');
});

it('does not disturb the cached asset when metadata checks fail', async () => {
  const { session, json, old } = await fixture();
  json.mockImplementation(async path => {
    if (path === '/assets/map?meta=1') throw new Error('offline');
    return {};
  });
  await expect(session.newerAssetRevision('map')).rejects.toThrow('offline');
  expect((await session.openAsset('map')).asset).toEqual(old);
});

it('skips reload when the server revision has not changed', async () => {
  const { session, json } = await fixture();
  json.mockResolvedValue({ revision: 0 });
  expect(await session.newerAssetRevision('map')).toBeNull();
  expect(json).toHaveBeenCalledTimes(1);
});

it('pauses a dirty draft using the existing conflict flow without rebasing its version', async () => {
  const { session, json } = await fixture();
  session.queueSave('map', { nodeData: { id: 'root', topic: '本地草稿' } });
  expect(await session.newerAssetRevision('map')).toBe(1);
  expect(session.knownRevision('map')).toBe(0);
  expect(session.pauseForExternalChange('map')).toBe(true);
  session.pauseForExternalChange('map');
  expect(window.dispatchEvent).toHaveBeenCalledTimes(1);
  await session.flushSave();
  expect(json).toHaveBeenCalledTimes(1);
  expect(session.hasUnsavedWork()).toBe(true);
  await session.resolveSaveConflict('map', 'discard');
  expect(session.hasUnsavedWork()).toBe(false);
  expect(session.knownRevision('map')).toBe(1);
});

it('does not reload over a draft when saving reports a revision conflict', async () => {
  const { session, json } = await fixture();
  json.mockRejectedValueOnce(Object.assign(new Error('conflict'), { status: 409 }));
  session.queueSave('map', { nodeData: { id: 'root', topic: '本地草稿' } });
  await expect(session.openAsset('map')).rejects.toThrow('尚未保存');
  expect(session.hasUnsavedWork()).toBe(true);
  expect(json).toHaveBeenCalledTimes(1);
  expect(json.mock.calls[0][1]?.method).toBe('PUT');
  session.discardSave();
});

it('saves a local draft before navigating without downloading the whole mind map again', async () => {
  const { session, json, old } = await fixture();
  const content = { nodeData: { id: 'root', topic: '本地修改' } };
  const saved = { ...old, revision: 1, content };
  json.mockImplementation(async (path, options) => {
    if (path === '/assets/map' && options?.method === 'PUT') return saved;
    if (path === '/assets/map') return saved;
    return {};
  });
  session.queueSave('map', content);
  expect((await session.openAsset('map')).asset.content).toEqual(content);
  expect(json.mock.calls[0][1]?.method).toBe('PUT');
  expect(json.mock.calls[1]).toEqual(['/assets/map/select', { method: 'POST' }]);
  expect(session.hasUnsavedWork()).toBe(false);
});

it('does not show a second conflict dialog when an in-flight save also returns 409', async () => {
  const { session, json } = await fixture();
  let rejectSave!: (error: unknown) => void;
  json.mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectSave = reject; }));
  session.queueSave('map', { nodeData: { id: 'root', topic: 'first' } });
  const saving = session.flushSave();
  await Promise.resolve();
  session.queueSave('map', { nodeData: { id: 'root', topic: 'newer' } });
  session.pauseForExternalChange('map');
  rejectSave(Object.assign(new Error('changed'), { status: 409 }));
  await saving;
  expect(window.dispatchEvent).toHaveBeenCalledTimes(1);
  expect(session.hasUnsavedWork()).toBe(true);
  session.discardSave();
});
