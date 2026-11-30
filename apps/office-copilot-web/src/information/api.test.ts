import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { informationApi, informationSkills } from './api';


describe('remote information API', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => ({ 'office-token': 'local-user-token', 'youju-remote-token': 'remote-user-token', 'youju-remote-base': 'http://remote.test:8000' }[key] || null),
      removeItem: vi.fn(),
    });
    vi.stubGlobal('window', { youju: { officeApiBase: 'http://127.0.0.1:8001' } });
    vi.stubGlobal('fetch', fetchMock);
    fetchMock.mockImplementation(async () => new Response(JSON.stringify({ groups: [], holdings: [], adapters: [], reviews: [] })));
  });

  afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); });

  it('routes data operations to MCP without project or local asset identity', async () => {
    await informationApi.list();
    await informationApi.create({ name: 'News', kind: 'finance_api' });
    await informationApi.update(1, { name: 'Updated' });
    await informationApi.remove(1);
    await informationApi.items(1, false, { review: true });
    await informationApi.fetchToday(1);
    await informationApi.summary(1);
    await informationApi.reviews(1);
    await informationApi.review(2);
    await informationApi.clear();
    await informationApi.favorite(3, false);
    await informationApi.hide(3);
    await informationApi.adapters('finance rss');
    await informationApi.holdings();
    await informationApi.wereadStatus();
    await informationApi.wereadLogin();
    await informationApi.wereadLoginStatus('session/id');

    expect(fetchMock.mock.calls.map(([url, init]) => [url, init.method || 'GET'])).toEqual([
      ['/groups', 'GET'], ['/groups', 'POST'], ['/groups/1', 'PUT'], ['/groups/1', 'DELETE'],
      ['/groups/1/items?today=0&review=1', 'GET'], ['/groups/1/fetch', 'POST'],
      ['/groups/1/summary', 'GET'], ['/groups/1/reviews', 'GET'], ['/reviews/2', 'GET'],
      ['/clear', 'POST'], ['/items/3/favorite', 'POST'], ['/items/3', 'DELETE'],
      ['/adapters?kind=finance%20rss', 'GET'], ['/holdings', 'GET'],
      ['/weread/status', 'GET'], ['/weread/login', 'POST'], ['/weread/login/session%2Fid', 'GET'],
    ].map(([path, method]) => [`http://remote.test:8000/api/information${path}`, method]));
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).not.toHaveProperty('project_id');
    for (const [, init] of fetchMock.mock.calls) {
      expect(init.headers.get('Authorization')).toBe('Bearer remote-user-token');
      expect(init.headers.has('X-Remote-Token')).toBe(false);
      if (init.body) expect(init.headers.get('Content-Type')).toBe('application/json');
    }
  });

  it('keeps assistant streams on Office', async () => {
    fetchMock.mockResolvedValue(new Response('data: {"type":"done"}\n\n'));
    const onEvent = vi.fn();
    await informationSkills.review({ group_id: 1 }, onEvent);
    expect(fetchMock.mock.calls[0][0]).toBe('http://127.0.0.1:8001/assistant/information/review');
    expect(onEvent).toHaveBeenCalledWith({ type: 'done' });
  });

  it('displays legacy favorites names as 资讯收藏栏', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ groups: [{ id: 1, kind: 'favorites', name: '收藏夹' }] })));
    expect(await informationApi.list()).toMatchObject([{ name: '资讯收藏栏' }]);
  });
});
