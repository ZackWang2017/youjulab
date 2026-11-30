import { createIcons, icons } from 'lucide';
import { portfolioApi, type SecurityHit } from '../../portfolio/api';
import { mountThinkingStatus } from '../../ui/thinking-status';
import { operationApi, type Forecast, type Operation, type Point, type Preview, type Request } from './api';
import { esc, amount } from './table';

function dialog(title: string, content: string, wide = false) {
  const overlay = document.createElement('div');
  overlay.className = 'dialog-overlay';
  overlay.dataset.valuationDialog = '';
  overlay.innerHTML = `<section class="name-dialog op-dialog${wide ? ' op-dialog-wide' : ''}" role="dialog" aria-modal="true" aria-label="${esc(title)}"><header><h2>${esc(title)}</h2><button data-cancel type="button" title="关闭" aria-label="关闭"><i data-lucide="x"></i></button></header>${content}<p data-error class="val-dialog-error" role="alert" hidden></p></section>`;
  document.body.append(overlay);
  createIcons({ icons });
  const error = (e: unknown) => { const host = overlay.querySelector<HTMLElement>('[data-error]')!; host.hidden = false; host.textContent = e instanceof Error ? e.message : String(e); };
  return { overlay, error };
}

export function createOperation(): Promise<Operation | null> {
  const { overlay, error } = dialog('新建经营预测', `<form class="op-form">
    <label><span>名称</span><input name="name" maxlength="120" placeholder="默认使用股票名称"></label>
    <label><span>股票</span><div class="portfolio-combobox"><input name="stock" autocomplete="off" placeholder="搜索股票代码或名称"><div class="portfolio-suggest" data-hits hidden></div></div></label>
    <label><span>历史年度</span><select name="years"><option value="5">近5年</option><option value="10">近10年</option></select></label>
    <label><span>历史季报</span><span class="op-check"><input name="quarters" type="checkbox">加载往年每个季度</span></label>
    <p class="op-muted">今年始终显示 Q1—Q4，金额统一为元入库。</p>
    <p data-progress role="status" hidden></p><footer><button class="primary" type="submit"><i data-lucide="download"></i>加载财报</button></footer></form>`);
  return new Promise(resolve => {
    let selected: SecurityHit | null = null, created: Operation | null = null, busy = false, seq = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const form = overlay.querySelector<HTMLFormElement>('form')!;
    const input = form.elements.namedItem('stock') as HTMLInputElement;
    const hits = overlay.querySelector<HTMLElement>('[data-hits]')!;
    overlay.querySelector<HTMLButtonElement>('[data-cancel]')!.onclick = () => { if (!busy) { seq++; clearTimeout(timer); overlay.remove(); resolve(created); } };
    input.oninput = () => {
      selected = null; clearTimeout(timer); const token = ++seq;
      if (!input.value.trim()) { hits.hidden = true; return; }
      timer = setTimeout(async () => {
        try {
          const rows = await portfolioApi.searchSecurities(input.value.trim());
          if (token !== seq || !overlay.isConnected) return;
          hits.innerHTML = rows.filter(r => /\.(SH|SZ|BJ|HK)$/.test(r.ticker_code) && r.security_type !== '基金').map((r, index) => `<button type="button" data-hit="${index}">${esc(r.name)} <small>${esc(r.ticker_code)}</small></button>`).join('') || '<p>未找到支持的股票</p>';
          const supported = rows.filter(r => /\.(SH|SZ|BJ|HK)$/.test(r.ticker_code) && r.security_type !== '基金');
          hits.hidden = false;
          hits.querySelectorAll<HTMLButtonElement>('[data-hit]').forEach(button => { button.onclick = () => { selected = supported[Number(button.dataset.hit)]; input.value = `${selected.name} (${selected.ticker_code})`; hits.hidden = true; }; });
        } catch (e) { if (token === seq) error(e); }
      }, 220);
    };
    form.onsubmit = async event => {
      event.preventDefault(); if (busy) return;
      if (!selected) { error('请从搜索结果选择股票。'); return; }
      busy = true;
      const buttons = overlay.querySelectorAll<HTMLButtonElement>('button'); buttons.forEach(b => b.disabled = true);
      const progress = overlay.querySelector<HTMLElement>('[data-progress]')!; progress.hidden = false;
      try {
        progress.textContent = '正在创建预测…';
        created ||= await operationApi.create({ name: (form.elements.namedItem('name') as HTMLInputElement).value.trim() || `${selected.name} 经营预测`, ticker_code: selected.ticker_code, security_name: selected.name, years: Number((form.elements.namedItem('years') as HTMLSelectElement).value), quarters: (form.elements.namedItem('quarters') as HTMLInputElement).checked });
        progress.textContent = '正在补全财报数据并保存，首次加载可能需要较长时间…';
        created = await operationApi.refresh(created.id);
        seq++; clearTimeout(timer); overlay.remove(); resolve(created);
      } catch (e) { error(e); progress.hidden = true; busy = false; buttons.forEach(b => b.disabled = false); }
    };
    input.focus();
  });
}

export function forecastDialog(item: Operation): Promise<Operation | null> {
  const periods = (item.snapshot.periods || []).filter(p => p.year === item.snapshot.year && !p.reported);
  const { overlay, error } = dialog('数据预测', `<div class="op-predict-controls">
    <label>方式<select data-mode><option value="model" ${item.models.length ? '' : 'disabled'}>模型预测</option><option value="manual">手工预测</option><option value="institution">机构预测</option></select></label>
    <label>报告期<select data-period>${periods.map(p => `<option value="${p.id}">${esc(p.label)}</option>`).join('')}</select></label>
    <label>情景<select data-scenario><option>基准</option><option>悲观</option><option>乐观</option></select></label></div>
    <div class="op-predict-grid"><section class="op-inputs"><div data-fields></div><label class="op-block">依据与假设<textarea data-assumptions rows="4" placeholder="说明预测依据、关键假设及不确定性"></textarea></label><div data-thinking></div></section><section class="op-preview"><h3>预测预览 <small>金额：亿元</small></h3><div data-preview>-</div></section></div>
    <footer><button data-ai type="button"><i data-lucide="sparkles"></i>AI 建议</button><button data-preview-run type="button"><i data-lucide="calculator"></i>生成预览</button><button data-commit class="primary" type="button" disabled><i data-lucide="check"></i>填入预测数据</button></footer>`, true);
  const $ = <T extends HTMLElement>(selector: string) => overlay.querySelector<T>(selector)!;
  const mode = $<HTMLSelectElement>('[data-mode]');
  if (!item.models.length) mode.value = 'manual';
  const thinking = mountThinkingStatus($('[data-thinking]'));
  const model = item.models[0];
  let body: Request | null = null, preview: Preview | null = null, busy = false, closed = false;
  const rows = item.snapshot.rows || [];
  const keyRows = rows.filter(row => !row.hidden && (Object.values(item.snapshot.targets || {}).includes(row.id) || row.source_type === 'company'));
  const commit = $<HTMLButtonElement>('[data-commit]');
  const invalidate = () => { body = null; preview = null; commit.disabled = true; $('[data-preview]').textContent = '-'; };
  function fields() {
    invalidate();
    $('[data-fields]').innerHTML = mode.value === 'model' ? `<label class="op-block">预测模型<select data-model>${item.models.map(m => `<option value="${m.id}">${esc(m.name)} v${esc(m.version)}</option>`).join('')}</select></label><p class="op-muted">${esc(model?.note)}</p><div class="op-parameters">${(model?.parameters || []).map(p => `<label><span>${esc(p.label)} <small>${esc(p.unit)}</small></span><input type="number" step="any" data-parameter="${p.id}" ${p.min === undefined ? '' : `min="${p.min}"`} ${p.max === undefined ? '' : `max="${p.max}"`}></label>`).join('')}</div>` : `${mode.value === 'institution' ? `<label class="op-block">机构名称<input data-institution placeholder="具体机构，或标明一致预期"></label><label class="op-block">来源链接<input data-url type="url" placeholder="https://"></label><label class="op-block">发布日期<input data-published type="date"></label><label class="op-block">来源类型<select data-kind><option value="institution">单家机构</option><option value="consensus">一致预期</option></select></label><label class="op-block">预测原文<textarea data-text rows="3" placeholder="可粘贴公开研报中的预测段落"></textarea></label>` : ''}<div class="op-parameters">${keyRows.map(row => `<label><span>${esc(row.name)} <small>元</small></span><input type="number" step="any" data-manual="${row.id}"></label>`).join('')}</div>`;
    $<HTMLButtonElement>('[data-ai]').hidden = mode.value === 'manual';
    $<HTMLButtonElement>('[data-ai]').innerHTML = `<i data-lucide="sparkles"></i>${mode.value === 'institution' ? '提取机构预测' : 'AI 建议假设'}`;
    createIcons({ icons });
  }
  function request(): Request {
    const result: Request = { revision: item.revision, mode: mode.value, period: $<HTMLSelectElement>('[data-period]').value, scenario: $<HTMLSelectElement>('[data-scenario]').value, assumptions: $<HTMLTextAreaElement>('[data-assumptions]').value.trim() };
    if (!result.period) throw new Error('今年没有可预测的期间。');
    if (mode.value === 'model') {
      result.model_id = $<HTMLSelectElement>('[data-model]').value;
      result.parameters = {};
      overlay.querySelectorAll<HTMLInputElement>('[data-parameter]').forEach(input => { if (!input.value.trim()) throw new Error('请补齐模型参数，未知值不能默认填零。'); result.parameters![input.dataset.parameter!] = Number(input.value); });
    } else {
      result.points = [];
      overlay.querySelectorAll<HTMLInputElement>('[data-manual]').forEach(input => { if (input.value.trim()) result.points!.push({ row_id: input.dataset.manual!, value: Number(input.value) }); });
      if (mode.value === 'institution') result.source = { institution: $<HTMLInputElement>('[data-institution]').value.trim(), url: $<HTMLInputElement>('[data-url]').value.trim(), published_at: $<HTMLInputElement>('[data-published]').value, kind: $<HTMLSelectElement>('[data-kind]').value };
    }
    return result;
  }
  function showPreview() {
    $('[data-preview]').innerHTML = `<table class="op-preview-table"><thead><tr><th>项目</th><th>${esc(body?.period)}</th></tr></thead><tbody>${(preview?.points || []).map((p, index) => `<tr><th>${esc(p.name)}</th><td>${mode.value === 'manual' ? `<input data-preview-value="${index}" type="number" step="any" value="${p.value / 1e8}">` : amount(p.value)}</td></tr>`).join('')}</tbody></table>`;
    overlay.querySelectorAll<HTMLInputElement>('[data-preview-value]').forEach(input => input.oninput = () => {
      const index = Number(input.dataset.previewValue);
      if (![...overlay.querySelectorAll<HTMLInputElement>('[data-preview-value]')].every(field => field.value.trim() && Number.isFinite(Number(field.value)))) { commit.disabled = true; return; }
      const point = preview!.points[index]; point.value = Number(input.value) * 1e8;
      body!.points!.find(p => p.row_id === point.row_id)!.value = point.value;
      commit.disabled = false;
    });
    commit.disabled = !preview?.points.length;
  }
  const setBusy = (enabled: boolean) => {
    busy = enabled;
    overlay.querySelectorAll<HTMLButtonElement | HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>('button,input,select,textarea').forEach(el => { el.disabled = enabled; });
    commit.disabled = enabled || !body || !preview?.points.length;
  };
  fields();
  mode.onchange = fields;
  overlay.addEventListener('input', event => { if (!(event.target as HTMLElement).matches('[data-preview-value]')) invalidate(); });
  overlay.addEventListener('change', event => { if (!(event.target as HTMLElement).matches('[data-preview-value]')) invalidate(); });
  return new Promise(resolve => {
    $('[data-cancel]').onclick = () => { if (!busy) { closed = true; overlay.remove(); resolve(null); } };
    $('[data-preview-run]').onclick = async () => {
      if (busy) return;
      try { const next = request(); setBusy(true); preview = await operationApi.preview(item.id, next); body = next; showPreview(); } catch (e) { error(e); } finally { setBusy(false); }
    };
    commit.onclick = async () => {
      if (busy || !body) return;
      if (!window.confirm('将此预览保存为新的预测版本？已有实际财报及历史预测不会覆盖。')) return;
      setBusy(true);
      try { const saved = await operationApi.commit(item.id, body); closed = true; overlay.remove(); resolve(saved); } catch (e) { error(e); setBusy(false); }
    };
    $('[data-ai]').onclick = async () => {
      if (busy) return;
      setBusy(true); thinking.clear(); thinking.begin();
      try {
        await operationApi.skill({ analysis_id: item.id, action: mode.value === 'institution' ? 'institution' : 'assumptions', model_id: model?.id, period: $<HTMLSelectElement>('[data-period]').value, url: overlay.querySelector<HTMLInputElement>('[data-url]')?.value || '', text: overlay.querySelector<HTMLTextAreaElement>('[data-text]')?.value || $<HTMLTextAreaElement>('[data-assumptions]').value }, event => {
          if (closed) return;
          if (event.type === 'thinking') thinking.append(String(event.text || ''));
          if (event.type === 'progress') thinking.note(String(event.text || ''));
          if (event.type === 'done') {
            const data = event.result;
            invalidate();
            $<HTMLTextAreaElement>('[data-assumptions]').value = String(data.assumptions || '') + (data.missing?.length ? '\n待补充：' + data.missing.join('、') : '');
            overlay.querySelectorAll<HTMLInputElement>('[data-parameter]').forEach(input => { const n = data.parameters?.[input.dataset.parameter!]; if (typeof n === 'number' && Number.isFinite(n)) input.value = String(n); });
            for (const point of (data.points || []) as Point[]) { const input = [...overlay.querySelectorAll<HTMLInputElement>('[data-manual]')].find(input => input.dataset.manual === point.row_id); if (input) input.value = String(point.value); }
            for (const [selector, key] of [['[data-institution]', 'institution'], ['[data-published]', 'published_at'], ['[data-kind]', 'kind']]) { const input = overlay.querySelector<HTMLInputElement>(selector); if (input && data.source?.[key]) input.value = data.source[key]; }
          }
        });
      } catch (e) { error(e); } finally { thinking.finish(); setBusy(false); }
    };
  });
}

export function predictionDetails(forecast: Forecast, row: string, period: string) {
  const point = forecast.snapshot.points.find(p => p.row_id === row && p.period === period);
  const origin = point?.origin || forecast.snapshot;
  const { overlay } = dialog('预测详情', `<dl class="op-details"><dt>项目</dt><dd>${esc(point?.name)}</dd><dt>数值（亿元）</dt><dd>${amount(point?.value)}</dd><dt>版本</dt><dd>#${forecast.id} · ${esc(forecast.created_at)}</dd><dt>方式／情景</dt><dd>${esc(forecast.snapshot.mode)} · ${esc(forecast.snapshot.scenario)}</dd><dt>计算关系</dt><dd>${esc(point?.formula)}</dd><dt>依据与假设</dt><dd>${esc(forecast.snapshot.assumptions)}</dd><dt>模型及来源</dt><dd><pre>${esc(JSON.stringify({ model: forecast.snapshot.model_id, version: forecast.snapshot.model_version, parameters: forecast.snapshot.parameters, source: forecast.snapshot.source, basis: forecast.snapshot.basis }, null, 2))}</pre></dd></dl>`);
  const details = overlay.querySelector<HTMLElement>('.op-details')!;
  const values = details.querySelectorAll('dd');
  values[3].textContent = `${origin.mode || forecast.snapshot.mode} · ${origin.scenario || forecast.snapshot.scenario}`;
  values[5].textContent = String(origin.assumptions || forecast.snapshot.assumptions);
  const provenance = document.createElement('pre');
  provenance.textContent = JSON.stringify({ origin, inputs: point?.inputs }, null, 2);
  details.lastElementChild!.replaceChildren(provenance);
  overlay.querySelector<HTMLElement>('[data-cancel]')!.onclick = () => overlay.remove();
}

export function deviationDialog(item: Operation, forecast: Forecast) {
  const { overlay, error } = dialog('偏差分析', '<div data-thinking></div><div class="op-deviation" data-result></div>');
  const thinking = mountThinkingStatus(overlay.querySelector<HTMLElement>('[data-thinking]')!);
  let closed = false;
  overlay.querySelector<HTMLElement>('[data-cancel]')!.onclick = () => { closed = true; overlay.remove(); };
  thinking.begin();
  void operationApi.skill({ analysis_id: item.id, action: 'deviation', forecast_id: forecast.id }, event => {
    if (closed) return;
    if (event.type === 'thinking') thinking.append(String(event.text || ''));
    if (event.type === 'done') { thinking.finish(); overlay.querySelector<HTMLElement>('[data-result]')!.textContent = String(event.result.analysis || '') + '\n' + (event.result.risks || []).join('\n'); }
  }).catch(e => { if (!closed) error(e); }).finally(() => thinking.finish());
}
