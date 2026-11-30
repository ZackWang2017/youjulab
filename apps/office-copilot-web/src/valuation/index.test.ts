import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mountValuation } from './index';
import { valuationApi } from './api';

vi.mock('lucide', () => ({ createIcons: vi.fn(), icons: {} }));
vi.mock('./dialogs', () => ({}));
vi.mock('./style.css', () => ({}));
vi.mock('./api', () => ({ valuationApi: { list: vi.fn(), get: vi.fn() }, valuationSkills: {} }));
vi.mock('./operation/api', () => ({ operationApi: { list: vi.fn(async () => ({ analyses: [] })) } }));

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(done => { resolve = done; });
  return { promise, resolve };
}

function mounted() {
  const shell = { innerHTML: '', querySelector: () => null, querySelectorAll: () => [] };
  const section = { innerHTML: '', querySelector: () => shell, replaceChildren: vi.fn() };
  const onError = vi.fn();
  const controller = mountValuation(section as unknown as HTMLElement, onError);
  return { shell, section, onError, controller };
}

const analysis = (name: string, extra: Record<string, unknown> = {}) => ({
  id: 1, name, ticker_code: '600519.SH', security_name: '贵州茅台', market_code: 'SH', market_class: 'A', currency: 'CNY',
  status: 'preliminary', favorite_group_id: null, favorited: false, in_pool: false, analyzed_at: '', created_at: '', updated_at: '',
  summary: { period: '2025年报', highlights: [{ id: 'roe', name: 'ROE', unit: '%', value: 36.02 }] },
  ...extra,
});

describe('valuation list', () => {
  beforeEach(() => vi.clearAllMocks());

  it('renders the stock, latest period and headline indicators', async () => {
    vi.mocked(valuationApi.list).mockResolvedValue({ analyses: [analysis('茅台 <初筛>')] as any, groups: [] });
    const { controller, shell } = mounted();
    await controller.show('analyses');
    expect(valuationApi.list).toHaveBeenCalledWith(false);
    expect(shell.innerHTML).toContain('茅台 &lt;初筛&gt;');
    expect(shell.innerHTML).toContain('【贵州茅台 600519.SH】');
    expect(shell.innerHTML).toContain('最新一期 2025年报');
    expect(shell.innerHTML).toContain('36.02%');
    expect(shell.innerHTML).toContain('data-fav="1"');
    expect(shell.innerHTML).toContain('data-pool="1"');
    expect(shell.innerHTML).toContain('data-delete="1"');
  });

  it('asks only for favorites in the favorites view', async () => {
    vi.mocked(valuationApi.list).mockResolvedValue({ analyses: [], groups: [] });
    const { controller, shell } = mounted();
    await controller.show('favorites');
    expect(valuationApi.list).toHaveBeenCalledWith(true);
    expect(shell.innerHTML).toContain('收藏夹里还没有分析');
  });

  it('discards an older response after the view changes', async () => {
    const old = deferred<any>();
    vi.mocked(valuationApi.list).mockReturnValueOnce(old.promise)
      .mockResolvedValueOnce({ analyses: [analysis('Current')] as any, groups: [] });
    const { controller, shell } = mounted();
    const pending = controller.show('analyses');
    await controller.show('favorites');
    old.resolve({ analyses: [analysis('Previous')], groups: [] });
    await pending;
    expect(shell.innerHTML).toContain('Current');
    expect(shell.innerHTML).not.toContain('Previous');
  });

  it('reports a load failure and stops after destroy', async () => {
    vi.mocked(valuationApi.list).mockRejectedValue(new Error('服务器不可用。'));
    const { controller, onError, section } = mounted();
    await controller.show('analyses');
    expect(onError).toHaveBeenCalledTimes(1);
    controller.destroy();
    await controller.show('analyses');
    expect(valuationApi.list).toHaveBeenCalledTimes(1);
    expect(section.replaceChildren).toHaveBeenCalled();
  });
});
