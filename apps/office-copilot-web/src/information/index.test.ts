import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mountInformation } from './index';
import { informationApi } from './api';

vi.mock('lucide', () => ({ createIcons: vi.fn(), icons: {} }));
vi.mock('../ui/thinking-status', () => ({ mountThinkingStatus: vi.fn() }));
vi.mock('./dialogs', () => ({}));
vi.mock('./api', () => ({ informationApi: { items: vi.fn(), summary: vi.fn(), reviews: vi.fn() }, informationSkills: {} }));

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(done => { resolve = done; });
  return { promise, resolve };
}

function mounted() {
  const shell = { innerHTML: '', querySelector: () => null, querySelectorAll: () => [] };
  const section = { innerHTML: '', querySelector: () => shell, replaceChildren: vi.fn() };
  const onError = vi.fn();
  const controller = mountInformation(section as unknown as HTMLElement, onError);
  return { shell, section, onError, controller };
}

describe('information lifecycle', () => {
  beforeEach(() => vi.clearAllMocks());

  it('discards an older group response after selection changes', async () => {
    const old = deferred<any>();
    vi.mocked(informationApi.items).mockReturnValueOnce(old.promise).mockResolvedValueOnce({
      group: { id: 2, name: 'Current', kind: 'finance_api' } as any, items: [],
    });
    const { controller, shell } = mounted();
    const pending = controller.show(1, 'today');
    await controller.show(2, 'today');
    old.resolve({ group: { id: 1, name: 'Previous' }, items: [] });
    await pending;
    expect(shell.innerHTML).toContain('Current');
    expect(shell.innerHTML).not.toContain('Previous');
    expect(shell.innerHTML).not.toContain('data-info-view');
  });

  it('accepts top-navigation mode changes without duplicate toolbar tabs', async () => {
    vi.mocked(informationApi.items).mockResolvedValue({ group: { id: 1, name: '资讯收藏栏', kind: 'favorites' } as any, items: [] });
    vi.mocked(informationApi.summary).mockResolvedValue({ date: '2026-11-21' } as any);
    vi.mocked(informationApi.reviews).mockResolvedValue([]);
    const { controller, shell } = mounted();
    await controller.show(1, 'review');
    expect(shell.innerHTML).toContain('深入点评');
    expect(shell.innerHTML).toContain('data-review');
    expect(shell.innerHTML).not.toContain('data-info-view');
  });

  it('invalidates pending work when destroyed for an account switch', async () => {
    const old = deferred<any>();
    vi.mocked(informationApi.items).mockReturnValueOnce(old.promise);
    const { controller, shell, section, onError } = mounted();
    const pending = controller.show(1, 'today');
    controller.destroy();
    const html = shell.innerHTML;
    old.resolve({ group: { id: 1, name: 'Previous account' }, items: [] });
    await pending;
    await controller.refresh();
    expect(section.replaceChildren).toHaveBeenCalledOnce();
    expect(shell.innerHTML).toBe(html);
    expect(informationApi.items).toHaveBeenCalledOnce();
    expect(onError).not.toHaveBeenCalled();
  });
});
