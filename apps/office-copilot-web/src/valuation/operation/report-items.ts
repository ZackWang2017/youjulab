import { createIcons, icons } from 'lucide';
import { operationApi, type Operation } from './api';
import { esc } from './table';

const CATEGORIES = ['利润表', '资产负债表', '现金流量表'];
interface EditableItem { id: string; name: string; category: string; hidden: boolean; original_name: string; source_type: string; added?: boolean }

export function reportItemsDialog(item: Operation, initialCategory: string): Promise<Operation | null> {
  const overlay = document.createElement('div');
  overlay.className = 'dialog-overlay';
  overlay.dataset.valuationDialog = '';
  overlay.innerHTML = `<section class="name-dialog op-dialog op-dialog-wide op-items-dialog" role="dialog" aria-modal="true" aria-label="公司报表项目">
    <header><div><h2>公司报表项目</h2><p class="op-muted">${esc(item.security_name)} · ${esc(item.ticker_code)}</p></div><button type="button" data-cancel title="关闭" aria-label="关闭"><i data-lucide="x"></i></button></header>
    <div class="op-items-filters"><select data-category aria-label="所属报表">${CATEGORIES.map(category => `<option ${category === initialCategory ? 'selected' : ''}>${category}</option>`).join('')}</select><input data-search type="search" placeholder="搜索名称或编号" aria-label="搜索项目"><label><input data-deleted type="checkbox">已删除</label></div>
    <div class="op-items-table-scroll"><table class="op-items-table"><thead><tr><th>编号</th><th>显示名称</th><th>类型</th><th>操作</th></tr></thead><tbody data-items></tbody></table></div>
    <form class="op-items-add"><input data-name maxlength="128" placeholder="新增公司报表项目名称" aria-label="新增项目名称" required><button type="submit"><i data-lucide="plus"></i>新增项目</button></form>
    <p class="op-muted">标准模板不变。删除后保留编号、数据和已有计算引用；公司项目仅当前用户可用。</p>
    <p data-error class="val-dialog-error" role="alert" hidden></p><footer><button type="button" class="primary" data-save><i data-lucide="check"></i>保存修改</button></footer>
  </section>`;
  document.body.append(overlay);
  const category = overlay.querySelector<HTMLSelectElement>('[data-category]')!;
  const search = overlay.querySelector<HTMLInputElement>('[data-search]')!;
  const deleted = overlay.querySelector<HTMLInputElement>('[data-deleted]')!;
  const error = overlay.querySelector<HTMLElement>('[data-error]')!;
  let rows: EditableItem[] = (item.snapshot.rows || []).map(row => ({ id: row.id, name: row.name, category: row.category, hidden: !!row.hidden, original_name: row.original_name || row.name, source_type: row.source_type || 'standard' }));
  const originals = new Map(rows.map(row => [row.id, { ...row }]));
  let nextId = 0, busy = false;
  function render() {
    const query = search.value.trim().toLowerCase();
    const filtered = rows.filter(row => row.category === category.value && (deleted.checked || !row.hidden) && `${row.name} ${row.id} ${row.original_name}`.toLowerCase().includes(query));
    overlay.querySelector('tbody')!.innerHTML = filtered.map(row => `<tr class="${row.hidden ? 'is-removed' : ''}"><td><code title="${esc(row.id)}">${row.added ? '保存后分配' : esc(row.id)}</code></td><td><input data-edit="${esc(row.id)}" value="${esc(row.name)}" maxlength="128" aria-label="项目显示名称"><small title="${esc(row.original_name)}">原名：${esc(row.original_name)}</small></td><td><span class="op-item-kind">${row.source_type === 'company' ? '公司项目' : row.source_type === 'model' ? '模型项目' : '标准项目'}</span></td><td><button type="button" data-toggle="${esc(row.id)}" title="${row.hidden ? '恢复' : '删除'}项目" aria-label="${row.hidden ? '恢复' : '删除'} ${esc(row.name)}"><i data-lucide="${row.hidden ? 'rotate-ccw' : 'trash-2'}"></i></button></td></tr>`).join('') || '<tr><td colspan="4" class="op-muted">没有匹配项目</td></tr>';
    overlay.querySelectorAll<HTMLInputElement>('[data-edit]').forEach(input => input.oninput = () => { rows.find(row => row.id === input.dataset.edit)!.name = input.value; });
    overlay.querySelectorAll<HTMLButtonElement>('[data-toggle]').forEach(button => button.onclick = () => {
      const row = rows.find(row => row.id === button.dataset.toggle)!;
      if (row.added) rows = rows.filter(item => item.id !== row.id); else row.hidden = !row.hidden;
      render();
    });
    createIcons({ icons });
  }
  search.oninput = render;
  category.onchange = render;
  deleted.onchange = render;
  overlay.querySelector<HTMLFormElement>('form')!.onsubmit = event => {
    event.preventDefault();
    if (busy) return;
    const input = overlay.querySelector<HTMLInputElement>('[data-name]')!;
    const name = input.value.trim();
    if (!name) { input.focus(); return; }
    rows.push({ id: `new-${++nextId}`, name, original_name: name, category: category.value, source_type: 'company', hidden: false, added: true });
    input.value = ''; search.value = ''; render();
    const scroll = overlay.querySelector('.op-items-table-scroll')!; scroll.scrollTop = scroll.scrollHeight;
  };
  render();
  return new Promise(resolve => {
    overlay.querySelector<HTMLButtonElement>('[data-cancel]')!.onclick = () => { if (!busy) { overlay.remove(); resolve(null); } };
    overlay.querySelector<HTMLButtonElement>('[data-save]')!.onclick = async () => {
      if (busy) return;
      const changed = rows.filter(row => !row.added && (row.name.trim() !== originals.get(row.id)!.name || row.hidden !== originals.get(row.id)!.hidden));
      const additions = rows.filter(row => row.added);
      if (rows.some(row => !row.name.trim())) { error.hidden = false; error.textContent = '项目名称不能为空。'; return; }
      if (!changed.length && !additions.length) { overlay.remove(); resolve(null); return; }
      const removed = changed.filter(row => row.hidden && !originals.get(row.id)!.hidden).length;
      if (removed && !window.confirm(`将从你的公司报表移除 ${removed} 个项目。编号、历史数据及已有计算引用仍保留，是否保存？`)) return;
      busy = true; error.hidden = true;
      overlay.querySelectorAll<HTMLButtonElement | HTMLInputElement | HTMLSelectElement>('button,input,select').forEach(element => element.disabled = true);
      try {
        const saved = await operationApi.reportItems(item.id, {
          revision: item.revision, report_revision: item.report_revision || 0,
          updates: changed.map(row => ({ id: row.id, name: row.name.trim(), hidden: row.hidden })),
          additions: additions.map(row => ({ name: row.name.trim(), category: row.category })),
        });
        overlay.remove(); resolve(saved);
      } catch (e) {
        error.hidden = false; error.textContent = e instanceof Error ? e.message : String(e);
        busy = false;
        overlay.querySelectorAll<HTMLButtonElement | HTMLInputElement | HTMLSelectElement>('button,input,select').forEach(element => element.disabled = false);
      }
    };
  });
}
