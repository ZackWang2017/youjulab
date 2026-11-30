import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { portfolioApi } from './api';

describe('portfolio kind API', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => ({ 'youju-remote-token': 'token', 'youju-remote-base': 'http://remote.test:8000' }[key] || null),
      removeItem: vi.fn(),
      setItem: vi.fn(),
    });
    vi.stubGlobal('window', { youju: { officeApiBase: 'http://127.0.0.1:8001' } });
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); });

  it('asks the server for paper portfolios and keeps them separate from holdings', async () => {
    fetchMock.mockImplementation(async (url: string) => new Response(JSON.stringify(
      String(url).includes('kind=paper')
        ? { kind: 'paper', portfolios: [{ id: 2, name: '试验' }] }
        : { kind: 'holding', portfolios: [{ id: 1, name: '真实' }] },
    )));

    await expect(portfolioApi.list()).resolves.toEqual([{ id: 1, name: '真实' }]);
    await expect(portfolioApi.list('paper')).resolves.toEqual([{ id: 2, name: '试验' }]);
    await portfolioApi.create('试验', 'paper');

    expect(fetchMock.mock.calls.map(([url, init]) => [url, init?.method || 'GET', init?.body])).toEqual([
      ['http://remote.test:8000/api/portfolio/portfolios?kind=holding', 'GET', undefined],
      ['http://remote.test:8000/api/portfolio/portfolios?kind=paper', 'GET', undefined],
      ['http://remote.test:8000/api/portfolio/portfolios', 'POST', JSON.stringify({ name: '试验', kind: 'paper' })],
    ]);
  });

  it('refuses to treat an old server response as paper portfolios', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ portfolios: [{ id: 1, name: '真实' }] })));
    await expect(portfolioApi.list('paper')).rejects.toThrow('重启 mcp-server');
  });
});
