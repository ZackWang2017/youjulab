import { createIcons, icons } from 'lucide';
import { operationApi, type DisplayMode, type Operation, type OperationSummary } from './api';
import { createOperation, deviationDialog, forecastDialog, predictionDetails } from './dialogs';
import { esc, financialTable } from './table';
import { reportItemsDialog } from './report-items';
import './style.css';

export function mountOperation(host: HTMLElement, reportError: (error: unknown) => void) {
  let items: OperationSummary[] = [], detail: Operation | null = null;
  let category = '利润表', forecastId = 0, seq = 0, destroyed = false, busy = false;
  let status = '', error = '';
  let displayMode: DisplayMode = 'amount';
  async function task(action: () => Promise<void>, message = '') {
    if (busy || destroyed) return;
    busy = true; status = message; error = ''; render();
    try { await action(); } catch (e) { error = e instanceof Error ? e.message : String(e); if (!destroyed) reportError(e); }
    finally { if (!destroyed) { busy = false; status = ''; render(); } }
  }
  function render() {
    if (destroyed) return;
    const selectedForecast = detail?.forecasts.find(f => f.id === forecastId);
    host.innerHTML = `<div class="op-shell"><header class="op-toolbar">
      <div class="op-record"><select data-record aria-label="经营预测记录"><option value="">经营预测</option>${items.map(i => `<option value="${i.id}" ${detail?.id === i.id ? 'selected' : ''}>${esc(i.name)}</option>`).join('')}</select></div>
      <div class="op-actions"><button data-new><i data-lucide="plus"></i>新建预测</button>${detail ? `<button data-report-items><i data-lucide="rows-3"></i>报表项目</button><button data-refresh><i data-lucide="refresh-cw"></i>数据补全</button><button data-forecast><i data-lucide="chart-no-axes-combined"></i>数据预测</button><button data-deviation ${selectedForecast ? '' : 'disabled'}><i data-lucide="scan-search"></i>偏差分析</button><button data-favorite><i data-lucide="${detail.favorited ? 'bookmark-check' : 'bookmark'}"></i>${detail.favorited ? '已收藏' : '收藏'}</button><button data-delete title="删除预测" aria-label="删除预测"><i data-lucide="trash-2"></i></button>` : ''}</div>
      </header>${status ? `<div class="op-status" role="status"><progress></progress>${esc(status)}</div>` : ''}${error ? `<p class="op-error" role="alert">${esc(error)}</p>` : ''}
      ${detail ? `<section class="op-summary"><div><h1>${esc(detail.name)}</h1><p>${esc(detail.security_name)} · ${esc(detail.ticker_code)} · ${esc(detail.snapshot.currency || '币种待确认')} · 金额单位：亿元</p></div><label>预测版本<select data-version><option value="0">仅实际数据</option>${detail.forecasts.map(f => `<option value="${f.id}" ${f.id === forecastId ? 'selected' : ''}>#${f.id} ${esc(f.snapshot.period)} · ${esc(f.snapshot.scenario)} · ${esc(f.created_at.slice(0, 10))}</option>`).join('')}</select></label></section>
        <div class="op-sheet-tabs" role="tablist">${['利润表', '资产负债表', '现金流量表'].map(name => `<button data-category="${name}" role="tab" aria-selected="${name === category}">${name}</button>`).join('')}<span class="op-legend"><i class="op-future"></i>未披露／未来 <i class="op-upcoming"></i>当前季度 <i class="op-annual"></i>年度</span></div>
        ${(detail.snapshot.notes || []).length ? `<div class="op-notes" role="status"><div>${detail.snapshot.notes!.map(esc).join('<br>')}</div><button type="button" data-dismiss-notes title="关闭提示" aria-label="关闭提示"><i data-lucide="x"></i></button></div>` : ''}
        ${detail.snapshot.periods?.length ? financialTable(detail, selectedForecast, category, displayMode) : '<div class="op-empty">尚未加载财报</div>'}<div class="op-table-footer"><p class="op-footnote">${esc(detail.snapshot.basis || '')}</p><div class="op-display-modes" role="group" aria-label="财报数据展示方式">${([['amount', '金额'], ['yoy', '同比'], ['qoq', '环比']] as const).map(([mode, name]) => `<button type="button" data-display-mode="${mode}" aria-pressed="${displayMode === mode}">${name}</button>`).join('')}</div></div>` : `<div class="op-empty"><h2>经营预测</h2>${items.length ? `<div class="op-records">${items.map(item => `<button data-open="${item.id}"><i data-lucide="building-2"></i><span>${esc(item.name)}<small>${esc(item.ticker_code)}</small></span><i data-lucide="chevron-right"></i></button>`).join('')}</div>` : ''}</div>`}</div>`;
    createIcons({ icons });
    host.querySelector<HTMLButtonElement>('[data-dismiss-notes]')?.addEventListener('click', () => void task(async () => {
      detail = await operationApi.dismissNotes(detail!.id, detail!.snapshot.notes || []);
    }));
    host.querySelectorAll<HTMLButtonElement>('[data-display-mode]').forEach(button => button.onclick = () => {
      const scroll = host.querySelector('.op-table-scroll');
      const position = scroll ? { left: scroll.scrollLeft, top: scroll.scrollTop } : null;
      displayMode = button.dataset.displayMode as DisplayMode;
      render();
      const next = host.querySelector('.op-table-scroll');
      if (next && position) { next.scrollLeft = position.left; next.scrollTop = position.top; }
    });
    if (busy) host.querySelectorAll<HTMLButtonElement | HTMLSelectElement>('button,select').forEach(el => el.disabled = true);
    host.querySelector<HTMLSelectElement>('[data-record]')!.onchange = e => {
      const id = Number((e.target as HTMLSelectElement).value);
      if (id) void open(id); else { detail = null; render(); }
    };
    host.querySelectorAll<HTMLButtonElement>('[data-open]').forEach(button => button.onclick = () => void open(Number(button.dataset.open)));
    host.querySelector<HTMLButtonElement>('[data-new]')!.onclick = () => void task(async () => { const created = await createOperation(); if (created && !destroyed) { detail = created; forecastId = 0; await list(); } });
    host.querySelector<HTMLButtonElement>('[data-refresh]')?.addEventListener('click', () => void task(async () => { detail = await operationApi.refresh(detail!.id); }, '正在查询最新财报、补全缺失数据并保存…'));
    host.querySelector<HTMLButtonElement>('[data-report-items]')?.addEventListener('click', () => void task(async () => {
      const saved = await reportItemsDialog(detail!, category);
      if (saved) detail = saved;
    }));
    host.querySelector<HTMLButtonElement>('[data-forecast]')?.addEventListener('click', () => void task(async () => { const saved = await forecastDialog(detail!); if (saved) { detail = saved; forecastId = saved.forecasts[0]?.id || 0; } }));
    host.querySelector<HTMLButtonElement>('[data-favorite]')?.addEventListener('click', () => void task(async () => { detail = await operationApi.favorite(detail!.id, !detail!.favorited); await list(); }));
    host.querySelector<HTMLButtonElement>('[data-delete]')?.addEventListener('click', () => { if (detail && window.confirm(`删除“${detail.name}”及其全部预测版本？`)) void task(async () => { await operationApi.remove(detail!.id); detail = null; await list(); }); });
    host.querySelector<HTMLSelectElement>('[data-version]')?.addEventListener('change', e => { forecastId = Number((e.target as HTMLSelectElement).value); render(); });
    host.querySelectorAll<HTMLButtonElement>('[data-category]').forEach(button => button.onclick = () => { category = button.dataset.category!; render(); });
    host.querySelectorAll<HTMLButtonElement>('[data-point]').forEach(button => button.onclick = () => { if (selectedForecast) predictionDetails(selectedForecast, button.dataset.point!, button.dataset.period!); });
    host.querySelector<HTMLButtonElement>('[data-deviation]')?.addEventListener('click', () => { if (detail && selectedForecast) deviationDialog(detail, selectedForecast); });
    const scroll = host.querySelector('.op-table-scroll');
    if (scroll) scroll.scrollLeft = scroll.scrollWidth;
  }
  async function list() { items = (await operationApi.list()).analyses; }
  async function open(id: number) {
    const token = ++seq;
    await task(async () => { const next = await operationApi.get(id); if (token !== seq || destroyed) return; detail = next; forecastId = next.forecasts[0]?.id || 0; }, '正在加载经营预测…');
  }
  return {
    async show(id?: number) { await task(async () => { await list(); const selected = id || detail?.id; if (selected) { detail = await operationApi.get(selected); forecastId = detail.forecasts[0]?.id || 0; } }, '正在加载…'); },
    destroy() { destroyed = true; seq++; host.replaceChildren(); },
  };
}
