import { beforeEach, describe, expect, it, vi } from 'vitest';
import { office } from '../office-client/client';
import { bootstrap, selectProject } from './session';
vi.mock('../office-client/client', () => ({ office: { json: vi.fn(), clearPdfFileCache: vi.fn() } }));
vi.mock('../remote/client', () => ({ remoteToken: vi.fn() }));
describe('Office workspace remains independent of remote information', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(office.json).mockImplementation(async (path: string) => {
      if (path === '/auth/me' || /\/projects\/.*\/select/.test(path)) return { id: 'user', last_project_id: 'alpha', last_assets: {} };
      if (path === '/projects') return { projects: [{ id: 'alpha' }, { id: 'beta' }] };
      if (path.startsWith('/assets/recent') || path.includes('/assets?kind=')) return { assets: [] };
      throw new Error('Unexpected request: ' + path);
    });
  });
  it('does not fetch information groups or assets during startup and project switches', async () => {
    const alpha = await bootstrap();
    const beta = await selectProject('beta');
    expect(alpha.assets).not.toHaveProperty('information');
    expect(beta.assets).not.toHaveProperty('information');
    expect(vi.mocked(office.json).mock.calls.every(([path]) => !path.includes('information'))).toBe(true);
  });
});
