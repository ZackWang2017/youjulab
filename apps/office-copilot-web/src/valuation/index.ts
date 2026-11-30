import { createIcons, icons } from 'lucide';
import {
  valuationApi,
  type Analysis, type AnalysisSummary, type Indicator, type IndicatorSourceItem, type Preliminary, type ValuationView,
} from './api';
import { confirmDelete, openAiDialog, openCreateDialog } from './dialogs';
import { formatCell, formatTime, formatValue } from './format';
import './style.css';
import { mountOperation } from './operation';
import { operationApi, type OperationSummary } from './operation/api';

const esc = (value: string) => value.replace(/[&<>'"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]!));

export interface ValuationController {
  /** 切到列表页：全部个股分析，或只看收藏夹。 */
  show(view: ValuationView): Promise<void>;
  refresh(): Promise<void>;
  destroy(): void;
}

const VIEW_TITLE: Record<ValuationView, string> = { analyses: '指标分析', operations: '经营预测', favorites: '分析收藏夹' };

export function mountValuation(
  section: HTMLElement,
  reportError: (error: unknown) => void,
): ValuationController {
  section.innerHTML = '<div class="val-shell" data-shell></div>';
  const shell = section.querySelector<HTMLElement>('[data-shell]')!;
  let view: ValuationView = 'analyses';
  let analyses: AnalysisSummary[] = [];
  let operationFavorites: OperationSummary[] = [];
  let operationController: ReturnType<typeof mountOperation> | null = null;
  let detail: Analysis | null = null;
  let expanded = new Set<string>();
  let loading = false;
  let running = false;
  let seq = 0;
  let destroyed = false;
  /** 已关掉的数据提示，按「分析 id + 提示原文」记。重新分析后提示变了会再出现。 */
  const dismissedNotes = new Set<string>();
  const onError = (error: unknown) => { if (!destroyed) reportError(error); };

  async function loadList() {
    if (destroyed) return;
    const current = ++seq;
    loading = true;
    render();
    try {
      const listed = await valuationApi.list(view === 'favorites');
      if (current !== seq) return;
      analyses = listed.analyses;
      if (view === 'favorites') {
        operationFavorites = (await operationApi.list()).analyses.filter(item => item.favorited);
        if (current !== seq) return;
      }
    } catch (error) {
      if (current === seq) onError(error);
    } finally {
      if (current === seq) { loading = false; render(); }
    }
  }

  async function openDetail(id: number) {
    const current = ++seq;
    loading = true;
    render();
    try {
      const loaded = await valuationApi.get(id);
      if (current !== seq) return;
      detail = loaded;
      expanded = new Set();
    } catch (error) {
      if (current === seq) onError(error);
    } finally {
      if (current === seq) { loading = false; render(); }
    }
  }

  function render() {
    if (destroyed || operationController) return;
    shell.innerHTML = detail ? detailHtml(detail) : listHtml();
    createIcons({ icons });
    bind();
  }

  // ------------------------------------------------------------------ 列表

  function listHtml() {
    const head = `<header class="val-head">
      <div><h1>${VIEW_TITLE[view]}</h1><p>公司 · 财务指标与经营研究</p></div>
      <div class="val-head-actions" role="toolbar" aria-label="公司分析工具栏">
        <button type="button" class="primary" data-create><i data-lucide="plus"></i>指标分析</button>
      </div>
    </header>`;
    if (loading && !analyses.length) return `${head}<div class="val-state"><p>正在加载…</p></div>`;
    if (!analyses.length && !(view === 'favorites' && operationFavorites.length)) {
      return `${head}<div class="val-state"><p>${view === 'favorites'
        ? '收藏夹里还没有分析。'
        : '暂无指标分析。'}</p></div>`;
    }
    return `${head}<div class="val-body"><div class="val-feed">${view === 'favorites' ? operationFavorites.map(item => `<article class="val-card"><div><h2 class="val-card-title"><button data-open-operation="${item.id}">${esc(item.name)}</button></h2><p class="val-card-meta">经营预测 · ${esc(item.security_name)} · ${esc(item.ticker_code)}</p></div></article>`).join('') : ''}${analyses.map(card).join('')}</div></div>`;
  }

  function card(item: AnalysisSummary) {
    const highlights = item.summary?.highlights || [];
    const chips = highlights.length
      ? `<div class="val-chips">${highlights.map(row => `<span><em>${esc(row.name)}</em>${esc(formatValue(row.value, row.unit))}</span>`).join('')}</div>`
      : '<p class="val-card-note">尚未完成初步分析</p>';
    const meta = [
      item.market_class ? marketLabel(item.market_class) : '',
      item.currency ? `金额币种 ${item.currency}` : '',
      item.summary?.period ? `最新一期 ${item.summary.period}` : '',
      item.analyzed_at ? `分析于 ${formatTime(item.analyzed_at)}` : '',
    ].filter(Boolean);
    return `<article class="val-card">
      <div>
        <h2 class="val-card-title"><button type="button" data-open="${item.id}">${esc(item.name)}</button></h2>
        <div class="val-card-meta">
          <span class="val-source"><i data-lucide="building-2"></i>【${esc(item.security_name || item.ticker_code)} ${esc(item.ticker_code)}】</span>
          ${meta.map(text => `<span>${esc(text)}</span>`).join('')}
        </div>
        ${chips}
      </div>
      <div class="val-card-actions">${actionButtons(item)}<button type="button" data-delete="${item.id}"><i data-lucide="trash-2"></i>删除</button></div>
    </article>`;
  }

  function actionButtons(item: AnalysisSummary) {
    return `<button type="button" data-fav="${item.id}" class="${item.favorited ? 'val-on' : ''}"><i data-lucide="${item.favorited ? 'bookmark-check' : 'bookmark'}"></i>${item.favorited ? '已收藏' : '收藏'}</button>
      <button type="button" data-pool="${item.id}" class="${item.in_pool ? 'val-on' : ''}"><i data-lucide="${item.in_pool ? 'list-check' : 'list-plus'}"></i>${item.in_pool ? '已入池' : '入池'}</button>`;
  }

  // ------------------------------------------------------------------ 详情

  function detailHtml(item: Analysis) {
    const preliminary = item.preliminary as Partial<Preliminary>;
    const indicators = preliminary.indicators || [];
    const periods = preliminary.periods || [];
    const ready = indicators.length > 0 && periods.length > 0;
    const sub = [
      `${item.security_name || ''}（${item.ticker_code}）`,
      preliminary.market_label || marketLabel(item.market_class),
      item.currency ? `金额币种 ${item.currency}` : '',
      item.analyzed_at ? `分析于 ${formatTime(item.analyzed_at)}` : '',
    ].filter(Boolean);
    const head = `<header class="val-head">
      <div class="val-head-main">
        <button type="button" class="val-back" data-back title="返回列表" aria-label="返回列表"><i data-lucide="arrow-left"></i></button>
        <div><h1>${esc(item.name)}</h1><p>${sub.map(esc).join(' · ')}</p></div>
      </div>
      <div class="val-head-actions" role="toolbar" aria-label="分析工具栏">
        ${actionButtons(item)}
        <button type="button" data-rerun ${running ? 'disabled' : ''}><i data-lucide="refresh-cw" class="${running ? 'is-spinning' : ''}"></i>${ready ? '重新分析' : '初步分析'}</button>
        ${ready ? `<button type="button" class="primary" data-ai="overall"><i data-lucide="sparkles"></i>AI 整体解析</button>` : ''}
      </div>
    </header>`;
    const steps = `<ol class="val-progress" aria-label="分析步骤">
      <li class="${ready ? 'is-done' : 'is-current'}"><span>1</span>初步分析</li>
      <li class="is-pending" title="需要结合行业，暂未开放"><span>2</span>深度分析<small>暂未开放</small></li>
      <li class="is-pending" title="待实现"><span>3</span>估值<small>待实现</small></li>
    </ol>`;
    if (!ready) {
      return `${head}<div class="val-body">${steps}<div class="val-state"><p>${running
        ? '正在取财报并计算指标，库里没有财报时需要先下载，可能要几十秒…'
        : '还没有初步分析结果。点击右上角「初步分析」。'}</p></div></div>`;
    }
    const overall = item.ai?.overall;
    const overallCard = overall
      ? `<button type="button" class="val-overall" data-ai="overall">
          <span class="val-rating" data-rating="${esc(overall.rating)}">${esc(overall.rating)}</span>
          <span class="val-overall-text"><strong>AI 整体解析</strong>${esc(overall.summary)}</span>
          <i data-lucide="chevron-right"></i>
        </button>`
      : '';
    const noteText = preliminary.data_note || '';
    const note = noteText && !dismissedNotes.has(`${item.id}:${noteText}`)
      ? `<p class="val-data-note" role="status"><span>${esc(noteText)}</span><button type="button" data-dismiss-note aria-label="关闭提示">×</button></p>`
      : '';
    const columns = periods.map(period => `<th scope="col">${esc(period.label)}</th>`).join('');
    const rows = indicators.map(indicator => indicatorRows(item, indicator, periods.length)).join('');
    return `${head}<div class="val-body">${steps}${overallCard}${note}
      <div class="val-table-wrap"><table class="val-table">
        <thead><tr><th scope="col">指标</th>${columns}<th scope="col" class="val-col-ai">AI 解析</th></tr></thead>
        <tbody>${rows}</tbody>
      </table></div>
      <p class="val-foot-note">点击指标名称查看计算用到的报表项目。季报、中报的利润和现金流为年初至报告期末累计数，未年化。</p>
    </div>`;
  }

  function indicatorRows(item: Analysis, indicator: Indicator, periodCount: number) {
    const open = expanded.has(indicator.id);
    const result = item.ai?.items?.[indicator.id];
    const cells = Array.from({ length: periodCount }, (_, index) => {
      const cell = formatCell(indicator.values[index], indicator.unit);
      return `<td class="${cell.missing ? 'is-missing' : ''}"${cell.title ? ` title="${esc(cell.title)}"` : ''}>${esc(cell.text)}</td>`;
    }).join('');
    const main = `<tr class="val-row${open ? ' is-open' : ''}">
      <th scope="row"><button type="button" class="val-indicator" data-toggle="${esc(indicator.id)}" aria-expanded="${open}">
        <i data-lucide="chevron-right"></i><span>${esc(indicator.name)}</span><small>${esc(indicator.formula)}</small>
      </button></th>
      ${cells}
      <td class="val-col-ai"><button type="button" data-ai="${esc(indicator.id)}" title="${result ? esc(result.summary) : `AI 解析${esc(indicator.name)}`}">
        <i data-lucide="sparkles"></i>${result ? `<span class="val-rating" data-rating="${esc(result.rating)}">${esc(result.rating)}</span>` : 'AI 解析'}
      </button></td>
    </tr>`;
    return open ? `${main}${inputRows(indicator, periodCount)}` : main;
  }

  /** 展开后列出每个输入各期的取值，以及它由哪些标准报表项目相加得到。 */
  function inputRows(indicator: Indicator, periodCount: number) {
    const keys = indicator.values[0]?.inputs.map(input => input.key) || [];
    const amount = (value: number | null | undefined) => esc(formatValue(value ?? null, '元'));
    const rows = keys.map(key => {
      const perPeriod = Array.from({ length: periodCount }, (_, index) => indicator.values[index]?.inputs.find(input => input.key === key));
      const label = perPeriod.find(Boolean)?.label || key;
      // 各期用到的项目可能不同（公司换了列报口径），按编号合并成行。
      const items = new Map<string, IndicatorSourceItem>();
      perPeriod.forEach(input => input?.items.forEach(source => { if (!items.has(source.code)) items.set(source.code, source); }));
      const total = `<tr class="val-input"><th scope="row">${esc(label)}</th>${perPeriod.map(input => `<td>${amount(input?.value)}</td>`).join('')}<td></td></tr>`;
      const parts = [...items.values()].map(source => `<tr class="val-input-item"><th scope="row"><code>${esc(source.code)}</code>${esc(source.name)}</th>${perPeriod.map(input => {
        const found = input?.items.find(row => row.code === source.code);
        return `<td>${found ? amount(found.value) : '-'}</td>`;
      }).join('')}<td></td></tr>`).join('');
      return total + parts;
    }).join('');
    const note = indicator.note ? `<tr class="val-input-note"><td colspan="${periodCount + 2}">${esc(indicator.note)}</td></tr>` : '';
    return rows + note;
  }

  // ------------------------------------------------------------------ 事件

  function patch(updated: AnalysisSummary) {
    analyses = analyses.map(item => item.id === updated.id ? { ...item, ...summaryOf(updated) } : item);
    if (view === 'favorites') analyses = analyses.filter(item => item.favorited);
    if (detail?.id === updated.id) detail = { ...detail, ...summaryOf(updated) };
  }

  async function act(task: () => Promise<void>) {
    try { await task(); } catch (error) { onError(error); }
    render();
  }

  function bind() {
    shell.querySelectorAll<HTMLButtonElement>('[data-open-operation]').forEach(button => {
      button.onclick = () => {
        operationController = mountOperation(shell, onError);
        void operationController.show(Number(button.dataset.openOperation)).catch(onError);
      };
    });
    shell.querySelector<HTMLButtonElement>('[data-create]')?.addEventListener('click', () => void act(async () => {
      const created = await openCreateDialog();
      if (!created || destroyed) return;
      detail = created;
      expanded = new Set();
      await silentReload();
    }));
    shell.querySelectorAll<HTMLButtonElement>('[data-open]').forEach(button => {
      button.addEventListener('click', () => void openDetail(Number(button.dataset.open)));
    });
    shell.querySelector<HTMLButtonElement>('[data-back]')?.addEventListener('click', () => { detail = null; void loadList(); });
    shell.querySelectorAll<HTMLButtonElement>('[data-fav]').forEach(button => {
      button.addEventListener('click', () => void act(async () => {
        const id = Number(button.dataset.fav);
        const current = detail?.id === id ? detail : analyses.find(item => item.id === id);
        if (current) patch(await valuationApi.favorite(id, !current.favorited));
      }));
    });
    shell.querySelectorAll<HTMLButtonElement>('[data-pool]').forEach(button => {
      button.addEventListener('click', () => void act(async () => {
        const id = Number(button.dataset.pool);
        const current = detail?.id === id ? detail : analyses.find(item => item.id === id);
        if (current) patch(await valuationApi.pool(id, !current.in_pool));
      }));
    });
    shell.querySelectorAll<HTMLButtonElement>('[data-delete]').forEach(button => {
      button.addEventListener('click', () => void act(async () => {
        const id = Number(button.dataset.delete);
        const current = analyses.find(item => item.id === id);
        if (!current || !await confirmDelete(current.name)) return;
        await valuationApi.remove(id);
        analyses = analyses.filter(item => item.id !== id);
      }));
    });
    shell.querySelector<HTMLButtonElement>('[data-rerun]')?.addEventListener('click', () => {
      if (!detail || running) return;
      const id = detail.id;
      running = true;
      render();
      void act(async () => {
        try {
          const updated = await valuationApi.preliminary(id);
          if (detail?.id === id) detail = updated;
        } finally {
          running = false;
        }
      });
    });
    shell.querySelector<HTMLButtonElement>('[data-dismiss-note]')?.addEventListener('click', () => void act(async () => {
      const noteText = detail?.preliminary?.data_note;
      if (!detail || !noteText) return;
      const id = detail.id;
      dismissedNotes.add(`${id}:${noteText}`);
      try {
        const updated = await valuationApi.dismissNote(id, noteText);
        if (detail?.id === id) detail = updated;
      } catch (error) {
        dismissedNotes.delete(`${id}:${noteText}`);
        throw error;
      }
    }));
    shell.querySelectorAll<HTMLButtonElement>('[data-toggle]').forEach(button => {
      button.addEventListener('click', () => {
        const id = button.dataset.toggle!;
        if (expanded.has(id)) expanded.delete(id); else expanded.add(id);
        render();
      });
    });
    shell.querySelectorAll<HTMLButtonElement>('[data-ai]').forEach(button => {
      button.addEventListener('click', () => void act(async () => {
        if (!detail) return;
        const id = button.dataset.ai!;
        const indicator = id === 'overall' ? null : (detail.preliminary.indicators || []).find(row => row.id === id) || null;
        if (id !== 'overall' && !indicator) return;
        const opened = detail.id;
        const updated = await openAiDialog(detail, indicator);
        if (detail?.id === opened) detail = updated;
      }));
    });
  }

  /** 不打断当前页面（详情页）地刷新列表数据。 */
  async function silentReload() {
    try {
      analyses = (await valuationApi.list(view === 'favorites')).analyses;
    } catch (error) {
      onError(error);
    }
  }

  return {
    async show(next) {
      if (destroyed) return;
      // Returning from another top-level section must not reset the current detail.
      if (next === view && (operationController || shell.childElementCount > 0)) return;
      seq++;
      operationController?.destroy();
      operationController = null;
      view = next;
      detail = null;
      if (next === 'operations') {
        operationController = mountOperation(shell, onError);
        await operationController.show();
        return;
      }
      await loadList();
    },
    async refresh() {
      if (operationController) { await operationController.show(); return; }
      if (detail) await openDetail(detail.id); else await loadList();
    },
    destroy() {
      destroyed = true;
      operationController?.destroy();
      seq++;
      section.replaceChildren();
    },
  };
}

function marketLabel(marketClass: string) {
  return ({ A: 'A股', H: '港股', US: '美股' } as Record<string, string>)[marketClass] || '';
}

function summaryOf(item: AnalysisSummary): AnalysisSummary {
  const { id, name, ticker_code, security_name, market_code, market_class, currency, status, summary,
    favorite_group_id, favorited, in_pool, analyzed_at, created_at, updated_at } = item;
  return { id, name, ticker_code, security_name, market_code, market_class, currency, status, summary,
    favorite_group_id, favorited, in_pool, analyzed_at, created_at, updated_at };
}
