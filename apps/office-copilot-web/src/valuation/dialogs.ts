import { createIcons, icons } from 'lucide';
import { portfolioApi, type SecurityHit } from '../portfolio/api';
import { mountThinkingStatus } from '../ui/thinking-status';
import { valuationApi, valuationSkills, type AiResult, type Analysis, type Indicator } from './api';
import { formatTime } from './format';

const esc = (value: string) => value.replace(/[&<>'"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]!));
const message = (error: unknown) => error instanceof Error ? error.message : String(error);

function overlay(html: string) {
  const el = document.createElement('div');
  el.className = 'dialog-overlay';
  el.dataset.valuationDialog = '';
  el.innerHTML = html;
  document.body.append(el);
  createIcons({ icons });
  return el;
}

export function closeValuationDialogs() {
  document.querySelectorAll<HTMLElement>('[data-valuation-dialog]').forEach(el => {
    el.querySelector<HTMLElement>('[data-cancel]')?.click();
    el.remove();
  });
}

export function confirmDelete(name: string) {
  return new Promise<boolean>(resolve => {
    const el = overlay(`<form class="name-dialog"><h2>删除指标分析</h2><p>删除「${esc(name)}」？初步分析结果和 AI 解析会一并删除。</p><div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary" type="submit">删除</button></div></form>`);
    const finish = (ok: boolean) => { el.remove(); resolve(ok); };
    el.querySelector('[data-cancel]')!.addEventListener('click', () => finish(false));
    el.addEventListener('click', event => { if (event.target === el) finish(false); });
    el.querySelector('form')!.addEventListener('submit', event => { event.preventDefault(); finish(true); });
  });
}

/** 只有 A 股、港股、美股有标准报表项目，其它市场和基金不能做价投分析。 */
const SUPPORTED_SUFFIX = /\.(SH|SZ|BJ|HK|US)$/;

/**
 * 「个股分析」窗口：填名称、选股票，点「初步分析」执行第一步。
 * 初步分析成功后返回新建的分析；关闭窗口或分析失败时返回 null，不留空记录。
 */
export function openCreateDialog(): Promise<Analysis | null> {
  const el = overlay(`<form class="name-dialog val-dialog" role="dialog" aria-label="指标分析">
    <h2>指标分析</h2>
    <label><span>名称</span><input data-name maxlength="60" placeholder="不填则用「股票名 指标分析」"></label>
    <label><span>股票</span>
      <div class="portfolio-combobox">
        <input data-search autocomplete="off" placeholder="输入代码或名称查找，如 600519、腾讯、AAPL">
        <div class="portfolio-suggest" data-suggest hidden></div>
      </div>
    </label>
    <ol class="val-steps">
      <li>
        <div><strong>第一步　初步分析</strong><p>按股票所在市场取财报，计算 ROE、有息负债率、毛利率等 12 项指标。</p></div>
        <button type="submit" class="primary" data-run><i data-lucide="play"></i><span>初步分析</span></button>
      </li>
      <li class="is-pending">
        <div><strong>第二步　深度分析</strong><p>需要结合行业，暂未开放。</p></div>
        <button type="button" disabled>深度分析</button>
      </li>
      <li class="is-pending">
        <div><strong>第三步　估值</strong><p>待实现。</p></div>
        <button type="button" disabled>估值</button>
      </li>
    </ol>
    <p class="val-dialog-note" data-progress hidden></p>
    <p class="val-dialog-error" data-error role="alert" hidden></p>
    <div class="dialog-actions"><button type="button" data-cancel>关闭</button></div>
  </form>`);
  const form = el.querySelector('form')!;
  const name = el.querySelector<HTMLInputElement>('[data-name]')!;
  const search = el.querySelector<HTMLInputElement>('[data-search]')!;
  const suggest = el.querySelector<HTMLElement>('[data-suggest]')!;
  const run = el.querySelector<HTMLButtonElement>('[data-run]')!;
  const progress = el.querySelector<HTMLElement>('[data-progress]')!;
  const error = el.querySelector<HTMLElement>('[data-error]')!;
  let selected: SecurityHit | null = null;
  let created: Analysis | null = null;
  let busy = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let seq = 0;

  const showError = (text: string) => { error.hidden = !text; error.textContent = text; };

  const pick = (item: SecurityHit) => {
    seq++;
    clearTimeout(timer);
    selected = item;
    search.value = `${item.name}（${item.ticker_code}）`;
    suggest.hidden = true;
    showError('');
  };

  const renderSuggest = (items: SecurityHit[], note = '') => {
    suggest.replaceChildren();
    if (note) {
      const tip = document.createElement('div');
      tip.className = 'portfolio-suggest-note';
      tip.textContent = note;
      suggest.append(tip);
    }
    items.forEach(item => {
      const button = document.createElement('button');
      button.type = 'button';
      button.innerHTML = `<span>${esc(item.name)}</span><small>${esc(item.ticker_code)}</small>`;
      button.addEventListener('click', () => pick(item));
      suggest.append(button);
    });
    suggest.hidden = suggest.childElementCount === 0;
  };

  search.addEventListener('input', () => {
    selected = null;
    clearTimeout(timer);
    const text = search.value.trim();
    const current = ++seq;
    if (!text) { renderSuggest([]); return; }
    timer = setTimeout(async () => {
      try {
        const hits = (await portfolioApi.searchSecurities(text))
          .filter(item => SUPPORTED_SUFFIX.test(item.ticker_code) && item.security_type !== '基金');
        if (current !== seq) return;
        renderSuggest(hits, hits.length ? '' : '没有找到 A 股、港股或美股的匹配证券');
      } catch (e) {
        if (current === seq) renderSuggest([], message(e));
      }
    }, 220);
  });

  return new Promise(resolve => {
    const finish = () => { clearTimeout(timer); el.remove(); resolve(created); };
    el.querySelector('[data-cancel]')!.addEventListener('click', () => { if (!busy) finish(); });
    el.addEventListener('click', event => {
      if (!(event.target as Element).closest('.portfolio-combobox')) suggest.hidden = true;
    });
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (busy) return;
      if (!selected) { showError('请先从搜索结果中选择一只股票。'); search.focus(); return; }
      busy = true;
      showError('');
      run.disabled = true;
      run.querySelector('span')!.textContent = '分析中…';
      progress.hidden = false;
      progress.textContent = '正在取财报并计算指标。库里没有这只股票的财报时需要先下载，可能要几十秒。';
      try {
        if (!created) {
          created = await valuationApi.create({
            name: name.value.trim(),
            ticker_code: selected.ticker_code,
            security_name: selected.name,
          });
        }
        created = await valuationApi.preliminary(created.id);
        busy = false;
        finish();
      } catch (e) {
        // 第一步没做成就不留空记录，改完再点会重新创建。
        if (created) {
          await valuationApi.remove(created.id).catch(() => {});
          created = null;
        }
        busy = false;
        run.disabled = false;
        run.querySelector('span')!.textContent = '初步分析';
        progress.hidden = true;
        showError(message(e));
      }
    });
    search.focus();
  });
}

function resultHtml(result: AiResult) {
  const list = (title: string, rows: string[]) => rows.length
    ? `<section><h3>${title}</h3><ul>${rows.map(row => `<li>${esc(row)}</li>`).join('')}</ul></section>`
    : '';
  const meta = [result.model_name, formatTime(result.updated_at || '')].filter(Boolean).join(' · ');
  return `<section class="val-ai-summary">
      <span class="val-rating" data-rating="${esc(result.rating)}">${esc(result.rating || '无法判断')}</span>
      <p>${esc(result.summary || '—')}</p>
    </section>
    ${result.analysis ? `<section><h3>解析</h3><p>${esc(result.analysis)}</p></section>` : ''}
    ${list('亮点', result.highlights || [])}
    ${list('风险', result.risks || [])}
    ${list('待核实', result.follow_up || [])}
    ${meta ? `<p class="val-ai-meta">${esc(meta)}</p>` : ''}`;
}

/**
 * AI 解析窗口。indicator 为空是整体解析，否则解析单项指标。
 * 已有解析结果时先展示，可点「重新解析」；没有则直接开始。返回最新的分析记录。
 */
export function openAiDialog(analysis: Analysis, indicator: Indicator | null): Promise<Analysis> {
  const title = indicator ? `AI 解析 · ${indicator.name}` : 'AI 整体解析';
  const el = overlay(`<div class="name-dialog val-dialog val-ai-dialog" role="dialog" aria-label="${esc(title)}">
    <h2>${esc(title)}<small>${esc(analysis.security_name || analysis.ticker_code)}</small></h2>
    <div data-thinking></div>
    <div class="val-ai-body" data-body></div>
    <p class="val-dialog-error" data-error role="alert" hidden></p>
    <div class="dialog-actions">
      <button type="button" data-rerun hidden><i data-lucide="refresh-cw"></i>重新解析</button>
      <button type="button" data-cancel>关闭</button>
    </div>
  </div>`);
  const thinking = mountThinkingStatus(el.querySelector<HTMLElement>('[data-thinking]')!);
  const body = el.querySelector<HTMLElement>('[data-body]')!;
  const error = el.querySelector<HTMLElement>('[data-error]')!;
  const rerun = el.querySelector<HTMLButtonElement>('[data-rerun]')!;
  const existing = (source: Analysis) => indicator ? source.ai?.items?.[indicator.id] : source.ai?.overall;

  return new Promise(resolve => {
    let latest = analysis;
    let closed = false;
    const finish = () => { closed = true; el.remove(); resolve(latest); };
    el.querySelector('[data-cancel]')!.addEventListener('click', finish);
    el.addEventListener('click', event => { if (event.target === el) finish(); });

    const start = () => {
      rerun.hidden = true;
      error.hidden = true;
      body.innerHTML = '<p class="val-ai-wait">正在解析，请稍候…</p>';
      thinking.clear();
      thinking.begin();
      valuationSkills.analyze({ analysis_id: analysis.id, indicator_id: indicator?.id }, event => {
        if (closed) return;
        if (event.type === 'thinking' && event.text) thinking.append(String(event.text));
        if (event.type === 'done') {
          thinking.finish();
          if (event.analysis) latest = event.analysis as Analysis;
          const result = (event.result as AiResult | undefined) || existing(latest);
          if (result) body.innerHTML = resultHtml(result);
          rerun.hidden = false;
        }
      }).catch(err => {
        if (closed) return;
        thinking.finish();
        body.replaceChildren();
        error.hidden = false;
        error.textContent = message(err);
        rerun.hidden = false;
      });
    };
    rerun.addEventListener('click', start);

    const saved = existing(analysis);
    if (saved) {
      body.innerHTML = resultHtml(saved);
      rerun.hidden = false;
    } else {
      start();
    }
  });
}
