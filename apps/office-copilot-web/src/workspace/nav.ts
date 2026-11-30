import { createIcons, icons } from 'lucide';
import './nav.css';
import {
  addPdfFolder, deletePdfFolder, folderMatches, folderPaths, hydratePdfFolders, loadPdfFolders, pdfsInFolder,
  placePdf, renamePdfFolder, savePdfFolders, type PdfFolder,
} from './pdf-folders';
import {
  addDocumentFolder, deleteDocumentFolder, documentFolderMatches, documentFolderPaths, documentsInFolder,
  hydrateDocumentFolders, loadDocumentFolders, placeDocument, renameDocumentFolder, saveDocumentFolders,
  type DocumentFolder,
} from './document-folders';
import { office } from '../office-client/client';
import {
  changeRemotePassword, DEFAULT_REMOTE_BASE, remoteBase, remoteJson, remoteLogin, remoteToken, setRemoteBase,
  type BackupProgress, type BackupRecord, type QuickShortcuts, type QuickShortcutState,
} from '../remote/client';
import type { Asset, Kind, Workspace } from './session';
import { syncLocalPassword, flushSave, hasUnsavedWork } from './session';
import { acceleratorFromEvent, formatAccelerator } from './shortcut-keys';
import { openCalcWindow } from './calc-window';
import { bindScreenLockSettings, screenLockSettingsMarkup } from './screen-lock';
import { openRailGroup, saveOpenRailGroup, rememberRailEntry, lastRailEntry, type RailGroup } from './library-preference';
import type { InformationGroup } from '../information/api';
import { hydrateProjectGroups, loadProjectGroups, saveProjectGroups, type ProjectGroupStore } from './project-groups';

const LABELS: Record<Kind, string> = { sheet: '表格', document: '文档', pdf: 'PDF', strategy: '策略', mindmap: '导图', research: '研究图', diagram: '绘图', project_plan: '项目计划', calendar: '计划' };
const NEW_LABELS: Record<Kind, string> = { sheet: '新建表格', document: '新建文档', pdf: '新建 PDF', strategy: '新建策略', mindmap: '新建导图', research: '新建研究图', diagram: '新建绘图', project_plan: '新建项目计划', calendar: '新建计划' };
const LIBRARY_KINDS: Kind[] = ['pdf', 'sheet', 'mindmap', 'document', 'project_plan', 'research', 'diagram'];
let libraryOpenKind: Kind | null = null;

function appendEncryptedLock(parent: HTMLElement, encrypted?: boolean) {
  if (!encrypted) return;
  const lock = document.createElement('i');
  lock.dataset.lucide = 'lock';
  lock.className = 'asset-lock';
  lock.title = '已加密';
  lock.setAttribute('aria-hidden', 'true');
  parent.append(lock);
}

function kindIcon(kind: Kind) {
  if (kind === 'sheet') return 'table-2';
  if (kind === 'document') return 'file-text';
  if (kind === 'pdf') return 'book-open';
  if (kind === 'strategy') return 'flask-conical';
  if (kind === 'calendar') return 'calendar-days';
  if (kind === 'diagram') return 'workflow';
  if (kind === 'research') return 'chart-no-axes-combined';
  if (kind === 'project_plan') return 'list-tree';
  return 'git-fork';
}

export function renderAuth(root: HTMLElement) {
  root.innerHTML = `<div class="auth-page" id="auth-page">
    <form id="auth" class="auth-card">
      <button type="button" class="auth-close" id="auth-close" title="关闭" aria-label="关闭" hidden><i data-lucide="x"></i></button>
      <h1>有据youjulab - AI 价值投资实验室</h1>
      <label class="auth-field" for="auth-email"><span>邮箱</span><input id="auth-email" name="email" type="email" autocomplete="username"></label>
      <label class="auth-field" for="auth-password"><span>密码</span><input id="auth-password" name="password" type="password" autocomplete="current-password" minlength="6"></label>
      <label class="auth-auto-login" for="auth-auto-login"><input id="auth-auto-login" type="checkbox"><span>自动登录</span><small data-auto-login-status hidden></small></label>
      <div id="auth-error" class="auth-error" role="alert" hidden></div>
      <div class="auth-actions">
        <button class="primary" id="auth-login" type="submit">登录</button>
        <button id="auth-register" type="button">注册</button>
      </div>
    </form>
    <button type="button" id="auth-local-settings" class="auth-settings-link">设置</button>
  </div>`;
}

export type AppShell = 'desktop' | 'analysis';

export function renderChrome(root: HTMLElement, shell: AppShell = 'desktop') {
  if (shell === 'analysis') {
    root.classList.add('analysis-shell');
    root.innerHTML = `
  <header>
    <nav class="workspace-nav" aria-label="分析与交易"></nav>
    <nav class="account-nav" aria-label="账户"></nav>
  </header>
  <main><div class="workspace">
    <section id="portfolio" class="surface portfolio-surface" aria-label="持仓管理" hidden></section>
    <section id="paper" class="surface portfolio-surface" aria-label="模拟仓" hidden></section>
    <section id="information" class="surface" aria-label="资讯" hidden></section>
    <section id="valuation" class="surface" aria-label="公司分析" hidden></section>
    <section id="placeholder" class="surface" aria-label="尚未开放的功能" hidden></section>
  </div></main><footer><span class="footer-left"><span id="footer-surface">分析库</span></span><span class="footer-right"><span id="footer-user"></span></span></footer>`;
    return;
  }
  root.innerHTML = `
  <header>
    <nav class="workspace-nav" aria-label="工作区"></nav>
    <nav class="account-nav" aria-label="项目与账户"></nav>
  </header>
  <main><div class="workspace">
    <section id="sheet" class="surface" aria-label="表格编辑器"></section>
    <section id="document" class="surface" aria-label="文档编辑器" hidden><div class="format-bar"><button data-format="bold" title="加粗" aria-label="加粗"><i data-lucide="bold"></i></button><button data-format="italic" title="斜体" aria-label="斜体"><i data-lucide="italic"></i></button><button data-format="strike" title="删除线" aria-label="删除线"><i data-lucide="strikethrough"></i></button><button data-format="highlight" title="高亮" aria-label="高亮"><i data-lucide="highlighter"></i></button><button data-format="code" title="行内代码" aria-label="行内代码"><i data-lucide="code"></i></button><button data-format="h1" title="一级标题" aria-label="一级标题"><i data-lucide="heading-1"></i></button><button data-format="heading" title="二级标题" aria-label="二级标题"><i data-lucide="heading-2"></i></button><button data-format="h3" title="三级标题" aria-label="三级标题"><i data-lucide="heading-3"></i></button><button data-format="paragraph" title="正文" aria-label="正文"><i data-lucide="pilcrow"></i></button><button data-format="list" title="无序列表" aria-label="无序列表"><i data-lucide="list"></i></button><button data-format="ordered" title="有序列表" aria-label="有序列表"><i data-lucide="list-ordered"></i></button><button data-format="quote" title="引用" aria-label="引用"><i data-lucide="quote"></i></button><button data-format="codeblock" title="代码块" aria-label="代码块"><i data-lucide="square-code"></i></button><button data-format="rule" title="分隔线" aria-label="分隔线"><i data-lucide="minus"></i></button></div><div id="rich-editor"></div></section>
    <section id="pdf" class="surface" aria-label="PDF 阅读器" hidden><div class="pdf-toolbar"><input type="file" accept="application/pdf,.pdf" hidden><div class="pdf-annotate" role="toolbar" aria-label="PDF 批注"><button type="button" data-annotate="highlight" title="先划选文字，再点击高亮" aria-label="高亮" disabled><i data-lucide="highlighter"></i><span>高亮</span></button><button type="button" data-annotate="text" title="先划选文字，再添加批注" aria-label="文字批注" disabled><i data-lucide="message-square-plus"></i><span>批注</span></button><button type="button" data-pdf-terms title="维护本项目的财报译法" aria-label="术语">术语</button><button type="button" data-pdf-shot title="在页面上拖拽截取区域" aria-label="截图" aria-pressed="false" disabled>截图</button></div><div class="pdf-shots" data-pdf-shots hidden></div><span data-page hidden>未打开文件</span><button type="button" class="pdf-notebook-toggle" data-pdf-notebook title="打开 PDF 笔记本" aria-label="打开 PDF 笔记本" aria-pressed="false" disabled><i data-lucide="notebook-pen"></i><span>笔记</span></button><button type="button" class="pdf-ask-ai" data-ask-ai title="先划选文字，再向 AI 提问" aria-label="问 AI" disabled><i data-lucide="sparkles"></i><span>问AI</span></button><span class="pdf-toolbar-spacer" aria-hidden="true"></span><div class="pdf-nav"><button data-prev title="上一页" aria-label="上一页"><i data-lucide="chevron-left"></i></button><input data-page-input type="number" min="1" step="1" value="1" aria-label="跳转到页码" title="输入页码后回车跳转"><span data-page-total>/ 0</span><button data-next title="下一页" aria-label="下一页"><i data-lucide="chevron-right"></i></button></div><div class="pdf-zoom"><button data-zoom-out title="缩小" aria-label="缩小" disabled><i data-lucide="zoom-out"></i></button><span data-zoom>100%</span><button data-zoom-in title="放大" aria-label="放大" disabled><i data-lucide="zoom-in"></i></button><button data-fit-width title="适应宽度" aria-label="适应宽度" disabled><i data-lucide="unfold-horizontal"></i></button></div><button type="button" data-split-view aria-pressed="false" title="左右对照同一份 PDF" disabled>复制浏览</button></div><div class="pdf-stage"><aside class="pdf-notebook-panel" data-pdf-notebook-panel hidden><div class="notebook-toolbar" role="toolbar" aria-label="PDF 笔记格式"><button type="button" data-pdf-note-command="bold" title="加粗" aria-label="加粗"><i data-lucide="bold"></i></button><button type="button" data-pdf-note-command="italic" title="斜体" aria-label="斜体"><i data-lucide="italic"></i></button><button type="button" data-pdf-note-command="heading" title="标题 H2" aria-label="标题 H2"><i data-lucide="heading-2"></i></button><button type="button" data-pdf-note-command="heading3" title="标题 H3" aria-label="标题 H3"><i data-lucide="heading-3"></i></button><button type="button" data-pdf-note-command="heading4" title="标题 H4" aria-label="标题 H4"><i data-lucide="heading-4"></i></button><button type="button" data-pdf-note-command="heading5" title="标题 H5" aria-label="标题 H5"><i data-lucide="heading-5"></i></button><button type="button" data-pdf-note-command="paragraph" title="正文" aria-label="正文"><i data-lucide="pilcrow"></i></button><button type="button" data-pdf-note-command="bullet" title="无序列表" aria-label="无序列表"><i data-lucide="list"></i></button><button type="button" data-pdf-note-command="ordered" title="有序列表" aria-label="有序列表"><i data-lucide="list-ordered"></i></button><button type="button" data-pdf-note-command="quote" title="引用" aria-label="引用"><i data-lucide="quote"></i></button><span aria-hidden="true"></span><button type="button" data-pdf-note-page-link title="为选中文字添加 PDF 页码链接" aria-label="添加 PDF 页码链接"><i data-lucide="link-2"></i></button><button type="button" class="pdf-outline-toggle" data-pdf-outline title="生成文档大纲" aria-label="生成文档大纲" disabled><i data-lucide="list-tree"></i></button><button type="button" data-pdf-template title="大纲模板" aria-label="大纲模板"><i data-lucide="bookmark-plus"></i></button></div><div class="notebook-editor" data-pdf-notebook-editor></div></aside><div class="pdf-pane" data-pane="copy" hidden><div class="pdf-scroll" tabindex="0" data-scroll="copy"></div></div><div class="pdf-split" role="separator" aria-orientation="vertical" aria-label="调整对照窗格宽度" tabindex="0" hidden></div><div class="pdf-pane is-active" data-pane="main"><div class="pdf-scroll" tabindex="0" data-scroll="main"><div class="pdf-page"><div class="empty"><i data-lucide="file-search"></i><p>未打开 PDF</p></div></div></div></div></div></section>
    <section id="mindmap" class="surface" aria-label="思维导图" hidden></section>
    <section id="research" class="surface" aria-label="研究图" hidden></section>
    <section id="strategy" class="surface" aria-label="量化策略研究" hidden></section>
    <section id="diagram" class="surface" aria-label="绘图" hidden></section>
    <section id="project-plan" class="surface" aria-label="项目计划" hidden></section>
    <section id="calendar" class="surface" aria-label="工作计划" hidden></section>
  </div><div id="workspace-split" class="workspace-split" role="separator" aria-orientation="vertical" aria-expanded="true" aria-label="隐藏或调整协作助手" tabindex="0"></div><aside><div class="panel-title"><div class="panel-heading"><i data-lucide="sparkles"></i><h1>协作助手</h1></div><span id="model-name" class="model-name">模型：未配置</span></div>
    <div id="assistant-sessions-bar" class="assistant-sessions-bar" hidden>
      <label class="assistant-session-label"><select id="assistant-session-select"></select></label>
      <div class="assistant-session-actions">
        <button type="button" id="rename-assistant-session" title="修改会话名"><i data-lucide="pencil"></i></button>
        <button type="button" id="refresh-sheet-context" title="刷新当前工作区上下文"><i data-lucide="refresh-cw"></i></button>
        <button type="button" id="delete-assistant-session" title="删除当前会话"><i data-lucide="trash-2"></i></button>
      </div>
    </div>
    <div class="assistant-scroll">
      <div id="result" aria-live="polite"><div class="result-meta" id="result-meta"></div><div id="answer" class="assistant-thread"></div><div id="patch-preview"></div><div id="patch-actions" hidden><button class="primary" id="apply"><i data-lucide="check"></i>接受修改</button><button id="discard">放弃</button></div></div>
    </div>
    <form id="ask" class="assistant-composer"><div id="error" role="alert" hidden></div><div class="task-modes" role="radiogroup" aria-label="任务类型"><label class="task-mode"><input type="radio" name="task-mode" id="task-explain" value="explain" checked>选区解释</label><label class="task-mode"><input type="radio" name="task-mode" id="task-generate" value="generate">生成内容</label></div><div class="assistant-composer-row"><div id="intent" class="assistant-intent-editor is-empty" data-placeholder="请输入您的任务描述" role="textbox" aria-multiline="true" aria-label="任务描述"></div><div class="assistant-composer-actions"><button class="primary" id="run" type="submit" title="运行（Ctrl/⌘+Enter）"><i data-lucide="play"></i><span>运行</span></button><button type="button" id="new-assistant-thread" title="新对话"><i data-lucide="message-square-plus"></i><span>新对话</span></button></div></div></form>
  </aside></main><footer><span class="footer-left"><span id="footer-surface">工作区</span><span id="save-status" hidden></span></span><span class="footer-right"><span id="footer-user">本地工作区</span><button type="button" id="screen-lock-button" class="footer-lock-button" title="屏保" aria-label="开启屏保"><i data-lucide="lock-keyhole"></i></button></span></footer>`;
}

export function askConfirm(title: string, confirmLabel = '删除') {
  return new Promise<boolean>(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'dialog-overlay';
    overlay.innerHTML = `<form class="name-dialog"><h2></h2><div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary" data-ok></button></div></form>`;
    overlay.querySelector('h2')!.textContent = title;
    overlay.querySelector<HTMLButtonElement>('[data-ok]')!.textContent = confirmLabel;
    const finish = (value: boolean) => { overlay.remove(); resolve(value); };
    overlay.querySelector('[data-cancel]')!.addEventListener('click', () => finish(false));
    overlay.addEventListener('click', e => { if (e.target === overlay) finish(false); });
    overlay.querySelector('form')!.addEventListener('submit', e => { e.preventDefault(); finish(true); });
    document.body.append(overlay);
    overlay.querySelector<HTMLButtonElement>('[data-cancel]')!.focus();
  });
}

export function askText(title: string, placeholder: string, initial = '', maxLength = 80, multiline = false) {
  return new Promise<string | null>(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'dialog-overlay';
    overlay.innerHTML = multiline
      ? `<form class="name-dialog name-dialog-note"><h2></h2><textarea required rows="6"></textarea><div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary">确定</button></div></form>`
      : `<form class="name-dialog"><h2></h2><input required><div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary">确定</button></div></form>`;
    overlay.querySelector('h2')!.textContent = title;
    const input = overlay.querySelector<HTMLInputElement | HTMLTextAreaElement>(multiline ? 'textarea' : 'input')!;
    input.placeholder = placeholder;
    input.value = initial;
    input.maxLength = maxLength;
    const finish = (value: string | null) => { overlay.remove(); resolve(value); };
    overlay.querySelector('[data-cancel]')!.addEventListener('click', () => finish(null));
    overlay.addEventListener('click', e => { if (e.target === overlay) finish(null); });
    overlay.querySelector('form')!.addEventListener('submit', e => {
    e.preventDefault();
      const name = input.value.trim();
      if (name) finish(name);
    });
    if (multiline) {
      input.addEventListener('keydown', e => {
        const key = e as KeyboardEvent;
        if ((key.metaKey || key.ctrlKey) && key.key === 'Enter') {
          e.preventDefault();
          overlay.querySelector('form')!.requestSubmit();
        }
      });
    }
    document.body.append(overlay);
    input.focus();
    if (initial && !multiline) (input as HTMLInputElement).select();
    else if (initial && multiline) input.setSelectionRange(0, input.value.length);
  });
}

export type AssetVisibility = 'project' | 'user';
type ScopedAssetInput = { name: string; visibility: AssetVisibility; sourceUrl?: string };

function askScopedAssetDialog(opts: {
  title: string;
  nameLabel: string;
  submitLabel: string;
  name?: string;
  visibility?: AssetVisibility;
  fromInternet?: boolean;
  submit?: (value: ScopedAssetInput) => Promise<Asset>;
}) {
  return new Promise<(ScopedAssetInput & { asset?: Asset }) | null>(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'dialog-overlay';
    const projectChecked = opts.visibility !== 'user' ? 'checked' : '';
    const userChecked = opts.visibility === 'user' ? 'checked' : '';
    overlay.innerHTML = `<form class="name-dialog document-create-dialog">
      <h2>${opts.title}</h2>
      <label class="field-label" for="scoped-asset-name">${opts.nameLabel}</label>
      <input id="scoped-asset-name" required maxlength="80" placeholder="${opts.nameLabel}">
      ${opts.fromInternet ? `<label class="web-import-toggle"><input type="checkbox" data-from-internet><span>来自互联网</span></label>
      <div class="web-import-fields" hidden><label class="field-label" for="scoped-source-url">网页链接</label><input id="scoped-source-url" type="url" maxlength="4096" placeholder="https://mp.weixin.qq.com/s/…"><p class="web-import-hint">提取公开网页正文，保留标题、段落、列表和表格；图片保留原图链接。不调用大模型。</p></div>` : ''}
      <fieldset><legend>可见范围</legend>
        <label><input type="radio" name="visibility" value="project" ${projectChecked}><span>项目可见</span></label>
        <label><input type="radio" name="visibility" value="user" ${userChecked}><span>我可见</span></label>
      </fieldset>
      <p class="web-import-status" role="status" aria-live="polite" hidden></p>
      <div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary" type="submit">${opts.submitLabel}</button></div>
    </form>`;
    const input = overlay.querySelector<HTMLInputElement>('#scoped-asset-name')!;
    if (opts.name) input.value = opts.name;
    let busy = false;
    const finish = (value: (ScopedAssetInput & { asset?: Asset }) | null) => { overlay.remove(); resolve(value); };
    overlay.querySelector('[data-cancel]')!.addEventListener('click', () => { if (!busy) finish(null); });
    overlay.addEventListener('click', event => { if (event.target === overlay && !busy) finish(null); });
    const internet = overlay.querySelector<HTMLInputElement>('[data-from-internet]');
    const urlInput = overlay.querySelector<HTMLInputElement>('#scoped-source-url');
    internet?.addEventListener('change', () => {
      overlay.querySelector<HTMLElement>('.web-import-fields')!.hidden = !internet.checked;
      urlInput!.required = internet.checked;
      urlInput!.disabled = !internet.checked;
      if (internet.checked) urlInput!.focus();
    });
    if (urlInput) urlInput.disabled = true;
    overlay.querySelector('form')!.addEventListener('submit', async event => {
      event.preventDefault();
      if (busy) return;
      const name = input.value.trim();
      const visibility = overlay.querySelector<HTMLInputElement>('input[name="visibility"]:checked')!.value as AssetVisibility;
      if (!name) { input.focus(); return; }
      const sourceUrl = internet?.checked ? urlInput!.value.trim() : undefined;
      if (sourceUrl) {
        try { if (!['http:', 'https:'].includes(new URL(sourceUrl).protocol)) throw new Error(); }
        catch { urlInput!.setCustomValidity('请输入 HTTP 或 HTTPS 网页链接。'); urlInput!.reportValidity(); return; }
      }
      const value = { name, visibility, ...(sourceUrl ? { sourceUrl } : {}) };
      if (!opts.submit) { finish(value); return; }
      busy = true;
      const controls = overlay.querySelectorAll<HTMLInputElement | HTMLButtonElement>('input, button');
      const status = overlay.querySelector<HTMLElement>('.web-import-status')!;
      const submitButton = overlay.querySelector<HTMLButtonElement>('button[type="submit"]')!;
      controls.forEach(control => { control.disabled = true; });
      submitButton.textContent = sourceUrl ? '正在抓取…' : '正在创建…';
      status.hidden = false;
      status.classList.remove('is-error');
      status.textContent = sourceUrl ? '正在抓取并整理正文，请稍候…' : '正在创建文档…';
      try { finish({ ...value, asset: await opts.submit(value) }); }
      catch (error) {
        busy = false;
        controls.forEach(control => { control.disabled = false; });
        if (urlInput) urlInput.disabled = !internet?.checked;
        submitButton.textContent = opts.submitLabel;
        status.classList.add('is-error');
        status.textContent = error instanceof Error ? error.message : '创建失败，请稍后重试。';
      }
    });
    urlInput?.addEventListener('input', () => urlInput.setCustomValidity(''));
    document.body.append(overlay);
    input.focus();
    if (opts.name) input.select();
  });
}

export function askDocumentCreate(submit?: (value: ScopedAssetInput) => Promise<Asset>) {
  return askScopedAssetDialog({
    title: '新建文档',
    nameLabel: '文档名称',
    submitLabel: '创建',
    visibility: 'project',
    fromInternet: true,
    submit,
  });
}

export function askStrategyCreate() {
  return askScopedAssetDialog({ title: '新建策略', nameLabel: '策略名称', submitLabel: '创建', visibility: 'project' });
}

export function askProjectPlanCreate() {
  return askScopedAssetDialog({
    title: '新建项目计划',
    nameLabel: '项目计划名称',
    submitLabel: '创建',
    visibility: 'project',
  });
}

export function askDiagramCreate() {
  return askScopedAssetDialog({
    title: '新建绘图',
    nameLabel: '绘图名称',
    submitLabel: '创建',
    visibility: 'project',
  });
}

export function askSheetCreate() {
  return askScopedAssetDialog({
    title: '新建表格',
    nameLabel: '表格名称',
    submitLabel: '创建',
    visibility: 'project',
  });
}

export function askScopedAssetEdit(opts: {
  title: string;
  nameLabel: string;
  name: string;
  visibility: AssetVisibility;
}) {
  return askScopedAssetDialog({
    title: opts.title,
    nameLabel: opts.nameLabel,
    submitLabel: '保存',
    name: opts.name,
    visibility: opts.visibility,
  });
}

/** 保存失败弹窗：阻断式提示，可选重试。 */
export function askSaveConflict() {
  return new Promise<'overwrite' | 'discard' | 'copy'>(resolve => {
    const overlay = document.createElement('div');
    overlay.className = 'dialog-overlay';
    overlay.innerHTML = `<form class="name-dialog save-conflict-dialog" role="dialog" aria-modal="true" aria-labelledby="save-conflict-title">
      <h2 id="save-conflict-title">文件已在其他会话修改</h2>
      <fieldset class="save-conflict-options">
        <legend class="field-label">请选择处理方式</legend>
        <label><input type="radio" name="resolution" value="overwrite" required><span>保存覆盖其他会话内容</span></label>
        <label><input type="radio" name="resolution" value="discard" required><span>放弃本次修改加载其他会话内容</span></label>
      </fieldset>
      <div class="dialog-actions"><button type="button" data-copy>本会话修改另存副本</button><button type="submit" class="primary">确认</button></div>
    </form>`;
    const finish = (action: 'overwrite' | 'discard' | 'copy') => { overlay.remove(); resolve(action); };
    overlay.querySelector('[data-copy]')!.addEventListener('click', () => finish('copy'));
    overlay.querySelector('form')!.addEventListener('submit', async event => {
      event.preventDefault();
      const action = overlay.querySelector<HTMLInputElement>('input[name="resolution"]:checked')!.value as 'overwrite' | 'discard';
      const confirmed = await askConfirm(action === 'overwrite'
        ? '将覆盖其他会话内容，是否确认保存本会话修改？'
        : '将放弃本次修改，并加载其他会话内容。是否继续？', action === 'overwrite' ? '确认覆盖' : '确认放弃');
      if (confirmed) finish(action);
    });
    document.body.append(overlay);
    overlay.querySelector<HTMLInputElement>('input')!.focus();
  });
}

export function alertSaveError(message: string) {
  return new Promise<'retry' | 'dismiss'>(resolve => {
    if (document.querySelector('.save-error-overlay')) {
      resolve('dismiss');
      return;
    }
    const overlay = document.createElement('div');
    overlay.className = 'dialog-overlay save-error-overlay';
    overlay.innerHTML = `<div class="name-dialog save-error-dialog" role="alertdialog" aria-labelledby="save-error-title" aria-describedby="save-error-body">
      <h2 id="save-error-title">保存失败</h2>
      <p id="save-error-body" class="save-error-body"></p>
      <p class="save-error-hint">内容仍保留在当前编辑器中。请确认 office-backend / 数据库已启动后重试，勿直接关闭页面以免丢失未同步内容。</p>
      <div class="dialog-actions">
        <button type="button" data-dismiss>知道了</button>
        <button type="button" class="primary" data-retry>重试保存</button>
      </div>
    </div>`;
    overlay.querySelector('#save-error-body')!.textContent = message || '无法写入工作区服务。';
    const finish = (action: 'retry' | 'dismiss') => {
      overlay.remove();
      resolve(action);
    };
    overlay.querySelector('[data-dismiss]')!.addEventListener('click', () => finish('dismiss'));
    overlay.querySelector('[data-retry]')!.addEventListener('click', () => finish('retry'));
    overlay.addEventListener('click', e => { if (e.target === overlay) finish('dismiss'); });
    document.body.append(overlay);
    (overlay.querySelector('[data-retry]') as HTMLButtonElement).focus();
  });
}

function formatBackupTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '未知时间' : date.toLocaleString('zh-CN', { hour12: false });
}

async function restoreBackupRecord(record: BackupRecord, email: string) {
  const overlay = document.createElement('div');
  overlay.className = 'dialog-overlay';
  overlay.innerHTML = `<form class="name-dialog backup-restore-dialog"><h2>恢复数据备份</h2><p data-description></p><label class="field-label">当前账号<input name="email" type="email" required readonly></label><label class="field-label">当前密码<input name="password" type="password" autocomplete="current-password" minlength="6" required></label><div class="backup-operation" data-restore-progress hidden aria-live="polite"><div class="backup-operation-heading"><span data-step></span><strong data-percent></strong></div><div class="backup-operation-track" role="progressbar" aria-label="恢复进度" aria-valuemin="0" aria-valuemax="100"><i data-bar></i></div></div><p class="backup-restore-error" hidden role="alert"></p><div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary" type="submit">确认恢复</button></div></form>`;
  const form = overlay.querySelector<HTMLFormElement>('form')!;
  form.querySelector('[data-description]')!.textContent = (record.id === 'latest'
    ? '将先核对服务器与本地记录，恢复最新可用备份。'
    : '将恢复 ' + formatBackupTime(record.createdAt) + ' 的所选备份。')
    + '优先使用完整本地文件，必要时下载；恢复前会先保存当前数据，其他账号和远端持仓不受影响。';
  const account = form.elements.namedItem('email') as HTMLInputElement;
  const password = form.elements.namedItem('password') as HTMLInputElement;
  const error = form.querySelector<HTMLElement>('.backup-restore-error')!;
  const submit = form.querySelector<HTMLButtonElement>('[type="submit"]')!;
  const cancel = form.querySelector<HTMLButtonElement>('[data-cancel]')!;
  let restoring = false;
  let unsubscribe: (() => void) | undefined;
  account.value = email;
  const close = () => { if (!restoring) { unsubscribe?.(); overlay.remove(); } };
  const progress = (value: BackupProgress) => {
    const percent = Math.max(0, Math.min(100, Math.round(value.percent)));
    form.querySelector<HTMLElement>('[data-restore-progress]')!.hidden = false;
    form.querySelector('[data-step]')!.textContent = value.message;
    form.querySelector('[data-percent]')!.textContent = percent + '%';
    form.querySelector<HTMLElement>('[data-bar]')!.style.width = percent + '%';
    form.querySelector('[role="progressbar"]')!.setAttribute('aria-valuenow', String(percent));
  };
  cancel.addEventListener('click', close);
  overlay.addEventListener('click', event => { if (event.target === overlay) close(); });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    error.hidden = true;
    restoring = true;
    submit.disabled = true; cancel.disabled = true;
    try {
      unsubscribe = window.youju?.onBackupProgress?.(progress);
      progress({phase:'authenticating',percent:0,message:'正在验证账号，请稍候…'});
      const session = await remoteLogin({ email, password: password.value });
      password.value = '';
      await window.youju?.restoreBackup?.({ id: record.id, token: session.token });
      progress({phase:'done',percent:100,message:'恢复完成，应用正在重新启动…'});
      await window.youju?.quitAfterRestore?.();
    } catch (cause) {
      error.hidden = false;
      error.textContent = cause instanceof Error ? cause.message : String(cause);
    } finally {
      unsubscribe?.(); restoring = false; submit.disabled = false; cancel.disabled = false;
    }
  });
  document.body.append(overlay);
  password.focus();
}

async function renderBackupRecords(host: HTMLElement, email: string, onChanged?: (lastBackupAt: string) => void) {
  if (!window.youju?.backupStatus) { host.textContent = '数据备份仅在桌面应用中可用。'; return; }
  host.replaceChildren(document.createTextNode('正在读取本地记录并核对服务器…'));
  try {
    const status = await window.youju.backupStatus(email);
    onChanged?.(status.lastBackupAt);
    host.replaceChildren();
    if (status.warning) {
      const warning = document.createElement('p');
      warning.className = 'settings-note';
      warning.textContent = status.warning;
      host.append(warning);
    }
    if (!status.records.length) {
      host.append(document.createTextNode('还没有当前账号、当前设备可恢复的备份。'));
      return;
    }
    const latest = document.createElement('button');
    latest.type = 'button'; latest.textContent = '恢复最新备份';
    latest.addEventListener('click', () => { void restoreBackupRecord({id:'latest',name:'最新备份',createdAt:'',kind:'manual'},email); });
    host.append(latest);
    for (const record of status.records) {
      const row = document.createElement('div'); row.className = 'backup-record';
      const info = document.createElement('div');
      const title = document.createElement('strong');
      title.textContent = (record.kind === 'pre-restore' ? '恢复前备份' : '数据备份') + (record.version ? ' · #' + record.version : '');
      const detail = document.createElement('small');
      const source = record.state === 'synced' ? '本地与服务器已同步' : record.state === 'remote'
        ? '服务器副本 · 恢复时下载' : record.state === 'upload_failed' ? '本地已保存 · 待上传' : '仅本地';
      detail.textContent = formatBackupTime(record.createdAt) + ' · ' + source;
      info.append(title,detail); row.append(info);
      const actions = document.createElement('div'); actions.className = 'backup-record-actions';
      if (!record.legacy && record.localAvailable && record.state !== 'synced' && window.youju.retryBackupUpload) {
        const retry = document.createElement('button'); retry.type = 'button'; retry.textContent = '重试上传';
        retry.addEventListener('click', async () => {
          retry.disabled = true; retry.textContent = '正在上传…';
          try { await window.youju!.retryBackupUpload!(record.id); await renderBackupRecords(host,email,onChanged); }
          catch (cause) { detail.textContent = '本地文件仍保留。' + (cause instanceof Error ? cause.message : String(cause)); retry.disabled = false; retry.textContent = '重试上传'; }
        });
        actions.append(retry);
      }
      const action = document.createElement('button');
      action.type = 'button'; action.textContent = '恢复此份';
      action.addEventListener('click', () => { void restoreBackupRecord(record,email); });
      actions.append(action); row.append(actions); host.append(row);
    }
  } catch (cause) { host.textContent = cause instanceof Error ? cause.message : String(cause); }
}

export async function openBackupRecordsDialog(email: string) {
  const overlay = document.createElement('div');
  overlay.className = 'dialog-overlay';
  overlay.innerHTML = `<div class="name-dialog backup-records-dialog" role="dialog"><header><h2>数据备份记录</h2><button type="button" data-close title="关闭" aria-label="关闭"><i data-lucide="x"></i></button></header><div data-records></div></div>`;
  const close = () => overlay.remove();
  overlay.querySelector('[data-close]')!.addEventListener('click', close);
  overlay.addEventListener('click', event => { if (event.target === overlay) close(); });
  document.body.append(overlay);
  createIcons({ icons });
  await renderBackupRecords(overlay.querySelector<HTMLElement>('[data-records]')!, email);
}

/** 桌面端「快速记录快捷键」：录入组合键、保存到主进程并重新注册，被占用时就地提示。 */
function bindShortcutSettings(overlay: HTMLElement) {
  const section = overlay.querySelector<HTMLElement>('[data-shortcut-section]');
  const api = window.youju;
  if (!section || !api?.getShortcuts || !api.setShortcuts) return;
  section.hidden = false;
  const mac = api.platform === 'darwin';
  const note = section.querySelector<HTMLElement>('[data-shortcut-note]')!;
  const inputs = Array.from(section.querySelectorAll<HTMLInputElement>('[data-shortcut]'));
  const labels: Record<keyof QuickShortcuts, string> = { notebook: '记笔记', todos: '待办事项' };
  let defaults: QuickShortcuts = { notebook: '', todos: '' };
  const values: QuickShortcuts = { notebook: '', todos: '' };
  const setValue = (mode: keyof QuickShortcuts, accelerator: string) => {
    values[mode] = accelerator;
    const field = inputs.find(item => item.dataset.shortcut === mode);
    if (field) field.value = formatAccelerator(accelerator, mac);
  };
  const showState = (state: QuickShortcutState, saved: boolean) => {
    (Object.keys(labels) as Array<keyof QuickShortcuts>).forEach(mode => setValue(mode, state.shortcuts[mode] || ''));
    defaults = state.defaults;
    note.classList.toggle('is-error', state.failed.length > 0);
    note.textContent = state.failed.length
      ? `${state.failed.map(mode => labels[mode]).join('、')}的快捷键已被其它程序占用，请换一个组合。`
      : (saved ? '快捷键已保存并生效。' : '');
  };
  inputs.forEach(field => {
    const mode = field.dataset.shortcut as keyof QuickShortcuts;
    field.addEventListener('keydown', event => {
      if (event.key === 'Tab') return;
      event.preventDefault();
      event.stopPropagation();
      if (event.key === 'Escape') { field.blur(); return; }
      if ((event.key === 'Backspace' || event.key === 'Delete') && !event.ctrlKey && !event.altKey && !event.metaKey) {
        setValue(mode, '');
        return;
      }
      const accelerator = acceleratorFromEvent(event, mac);
      if (accelerator) setValue(mode, accelerator);
    });
  });
  section.querySelectorAll<HTMLButtonElement>('[data-clear-shortcut]').forEach(button => {
    button.onclick = () => setValue(button.dataset.clearShortcut as keyof QuickShortcuts, '');
  });
  const save = async (next: QuickShortcuts) => {
    try {
      showState(await api.setShortcuts!(next), true);
    } catch (error) {
      note.classList.add('is-error');
      // Electron 会给 IPC 抛出的错误加前缀，只保留业务提示
      note.textContent = String(error instanceof Error ? error.message : error).replace(/^Error invoking remote method '[^']+': (Error: )?/, '');
    }
  };
  section.querySelector<HTMLButtonElement>('[data-save-shortcuts]')!.onclick = () => { void save({ ...values }); };
  section.querySelector<HTMLButtonElement>('[data-reset-shortcuts]')!.onclick = () => { void save({ ...defaults }); };
  void api.getShortcuts().then(state => showState(state, false)).catch(() => { section.hidden = true; });
}

export async function openSettingsDialog(email: string, onLogout: () => void, onLogin: () => void, scope: AppShell | 'web' = 'desktop') {
  const overlay = document.createElement('div');
  overlay.className = 'dialog-overlay settings-overlay';
  overlay.innerHTML = `<div class="settings-dialog" role="dialog" aria-modal="true" aria-labelledby="settings-title">
    <header class="settings-dialog-header">
      <div><h2 id="settings-title">设置</h2></div>
      <button type="button" class="settings-close" data-close title="关闭" aria-label="关闭"><i data-lucide="x"></i></button>
    </header>
    <div class="settings-dialog-body">
    <nav class="settings-categories" aria-label="设置分类" role="tablist">
      <button type="button" class="is-active" data-settings-category="local" role="tab" aria-selected="true"><i data-lucide="monitor"></i><span>本机</span></button>
      <button type="button" data-settings-category="account" role="tab" aria-selected="false"><i data-lucide="user-round"></i><span>用户账号</span></button>
      <button type="button" data-settings-category="agent" role="tab" aria-selected="false"><i data-lucide="bot"></i><span>外部 Agent</span></button>
      <button type="button" data-settings-category="model" role="tab" aria-selected="false"><i data-lucide="brain-circuit"></i><span>大模型配置</span></button>
      <button type="button" data-settings-category="translation" role="tab" aria-selected="false"><i data-lucide="languages"></i><span>翻译设置</span></button>
      <button type="button" data-settings-category="data" role="tab" aria-selected="false"><i data-lucide="database-backup"></i><span>数据管理</span></button>
      <button type="button" data-settings-category="screen-lock" role="tab" aria-selected="false"><i data-lucide="lock-keyhole"></i><span>屏保</span></button>
      <button type="button" class="settings-nav-account" data-account-action><i data-lucide="log-out"></i><span>退出登录</span></button>
    </nav>
    <div class="settings-content">
    ${screenLockSettingsMarkup()}
    <section class="settings-section" data-settings-panel="local" role="tabpanel" aria-labelledby="settings-local-title">
      <div class="settings-section-title"><i data-lucide="monitor"></i><div><h3 id="settings-local-title">本机</h3><p>不修改则使用默认值。调试默认远程地址是 http://127.0.0.1:8000，部署到服务器后改成服务器地址。embedding 固定走该地址下的 /api/embeddings。</p></div></div>
      <div class="settings-version-row"><span>当前版本</span><strong data-app-version></strong><button type="button" data-check-version><i data-lucide="refresh-cw"></i><span>检查更新</span></button><button type="button" data-restart-update hidden>重启以更新</button></div>
      <p class="settings-note settings-version-status" data-version-status role="status" aria-live="polite"></p>
      <label class="settings-field"><span>远程服务地址</span><input data-remote-base spellcheck="false" placeholder="http://127.0.0.1:8000"></label>
      <label class="settings-field"><span>本地 PDF 目录</span><input data-pdf-dir spellcheck="false" placeholder="留空使用默认目录"></label>
      <div class="settings-inline-actions"><button type="button" data-save-local>保存</button><button type="button" data-reset-local>恢复默认</button></div>
      <div class="settings-subsection settings-shortcuts" data-shortcut-section hidden>
        <h4>快速记录快捷键</h4>
        <p class="settings-note">在任意程序里按下即可弹出小窗，再按一次收起。点击输入框后直接按组合键，需包含 ⌃ / ⌥ / ⌘ 之一；按 Delete 清空表示不使用快捷键。</p>
        <label class="settings-field"><span>记笔记</span><div class="settings-shortcut-row"><input data-shortcut="notebook" readonly placeholder="未设置"><button type="button" data-clear-shortcut="notebook" title="清空" aria-label="清空记笔记快捷键"><i data-lucide="x"></i></button></div></label>
        <label class="settings-field"><span>待办事项</span><div class="settings-shortcut-row"><input data-shortcut="todos" readonly placeholder="未设置"><button type="button" data-clear-shortcut="todos" title="清空" aria-label="清空待办事项快捷键"><i data-lucide="x"></i></button></div></label>
        <div class="settings-inline-actions"><button type="button" data-save-shortcuts>保存快捷键</button><button type="button" data-reset-shortcuts>恢复默认</button><p data-shortcut-note></p></div>
      </div>
    </section>
    <section class="settings-section" data-settings-panel="account" role="tabpanel" aria-labelledby="settings-account-title" hidden>
      <div class="settings-section-title"><i data-lucide="user-round"></i><div><h3 id="settings-account-title">用户账号</h3><p>登录身份由邮箱唯一确定，用户名不可修改。</p></div></div>
      <div class="settings-email"><span>登录邮箱</span><strong></strong></div>
      <form class="password-form" data-password-form>
        <label><span>当前密码</span><input type="password" name="current_password" autocomplete="current-password" minlength="6" required></label>
        <label><span>新密码</span><input type="password" name="new_password" autocomplete="new-password" minlength="6" required></label>
        <label><span>确认新密码</span><input type="password" name="confirm_password" autocomplete="new-password" minlength="6" required></label>
        <div class="settings-inline-actions"><button type="submit">修改密码</button></div>
      </form>
    </section>
    <section class="settings-section" data-settings-panel="agent" role="tabpanel" aria-labelledby="settings-agent-title" hidden>
      <div class="settings-section-title"><i data-lucide="bot"></i><div><h3 id="settings-agent-title">外部 Agent 访问</h3><p>访问令牌用于外部 Agent 调用你的项目资产与 Skill。</p></div></div>
      <label class="settings-field"><span>当前令牌</span><div class="settings-token-row"><input data-access-token readonly spellcheck="false"><button type="button" data-copy title="复制完整令牌"><i data-lucide="copy"></i><span>复制</span></button><button type="button" data-rotate title="重新生成令牌"><i data-lucide="refresh-cw"></i><span>重新生成</span></button></div></label>
      <div class="settings-skill-row"><span>Agent Skill</span><div class="skill-downloads"></div></div>
      <p class="settings-note" data-settings-note hidden></p>
    </section>
    <section class="settings-section" data-settings-panel="model" role="tabpanel" aria-labelledby="settings-model-title" hidden>
      <div class="settings-section-title"><i data-lucide="brain-circuit"></i><div><h3 id="settings-model-title">大模型配置</h3><p>按当前登录账号保存在远程服务。桌面和网页使用同一份，账号之间互不可见。</p></div></div>
      <div class="model-source-options" role="radiogroup" aria-label="模型来源">
        <label class="model-source is-disabled" data-platform-source><input type="radio" name="model-source" disabled><span><strong>平台模型</strong><small>由服务端环境变量管理</small></span></label>
        <label class="model-source is-selected" data-user-source><input type="radio" name="model-source" checked><span><strong>自有模型</strong><small>使用自己的 DeepSeek 凭据</small></span></label>
      </div>
      <div class="model-fields">
        <label><span>供应商</span><select disabled data-model-provider><option value="deepseek">DeepSeek</option></select></label>
        <label><span>模型名称</span><input value="deepseek-flash" data-model-name spellcheck="false"></label>
        <label><span>API 地址</span><input value="https://api.deepseek.com" data-model-base-url spellcheck="false"></label>
        <label><span>API Key</span><input type="password" data-model-api-key placeholder="sk-..." autocomplete="off" spellcheck="false"></label>
      </div>
      <div class="settings-inline-actions"><button type="button" data-save-model>保存配置</button><button type="button" class="settings-danger" data-delete-model hidden>移除配置</button><p data-model-note>API Key 仅在服务端加密保存，页面不会回显完整密钥。</p></div>
    </section>
    <section class="settings-section" data-settings-panel="translation" role="tabpanel" aria-labelledby="settings-translation-title" hidden>
      <div class="settings-section-title"><i data-lucide="languages"></i><div><h3 id="settings-translation-title">翻译设置</h3><p>可组合专业场景、披露语境与译法取向；模型只读取当前页及相邻页的少量文本判断术语和指代。</p></div></div>
      <div class="translation-settings-grid">
        <fieldset class="translation-profiles"><legend>专业场景（最多 4 项）</legend><div data-translation-domains>
          <label><input type="checkbox" value="investment_research">证券投研</label><label><input type="checkbox" value="financial_report">财报与公告</label><label><input type="checkbox" value="accounting">会计与审计</label><label><input type="checkbox" value="ipo_regulation">IPO 与监管</label><label><input type="checkbox" value="macro_policy">宏观与政策</label><label><input type="checkbox" value="technology">科技、软件与 AI</label><label><input type="checkbox" value="semiconductor">半导体与硬件</label><label><input type="checkbox" value="healthcare">医疗健康</label><label><input type="checkbox" value="consumer_internet">消费与互联网</label><label><input type="checkbox" value="legal">合同与法律</label><label><input type="checkbox" value="general">通用商业</label>
        </div></fieldset>
        <div class="translation-context-fields">
          <label><span>披露市场/会计语境</span><select data-translation-market><option value="global">按原文口径</option><option value="china">中国内地</option><option value="hong_kong">港股 / 香港</option><option value="us">美股 / SEC</option><option value="europe">欧洲 / IFRS</option><option value="mixed">跨市场材料</option></select></label>
          <label><span>译法取向</span><select data-translation-mode><option value="research">投研阅读</option><option value="faithful">忠实对照</option><option value="terminology">术语优先</option></select></label>
          <label><span>补充背景与固定译法</span><textarea data-translation-context rows="5" maxlength="2000" placeholder="例如：港股年报；金额以人民币百万元列示；Tencent Music 固定译为腾讯音乐。"></textarea></label>
        </div>
      </div>
      <div class="translation-save-row"><p data-translation-note>翻译会严格保留数字、单位、期间、产品名、表格结构和原文层级。</p><button type="button" class="primary" data-save-translation>保存翻译设置</button></div>
    </section>
    <section class="settings-section" data-settings-panel="data" role="tabpanel" aria-labelledby="settings-data-title" hidden>
      <div class="settings-section-title"><i data-lucide="database-backup"></i><div><h3 id="settings-data-title">数据管理</h3><p>每日 12:00 和 18:00 先保存当前账号的本地备份，再上传服务器。恢复时核对版本并优先使用完整本地文件，其他账号和远端持仓不受影响。</p></div></div>
      <div class="settings-subsection">
        <h4>备份配置</h4>
        <label class="settings-auto-backup"><input type="checkbox" data-backup-schedule checked><span><strong>自动备份</strong><small>每天 12:00 和 18:00 执行。暂停后仍可手动备份。</small></span></label>
        <label class="settings-field settings-backup-directory"><span>数据备份目录</span><input data-backup-directory spellcheck="false" placeholder="/Users/you/Documents/youjulab-backups"></label>
        <div class="settings-inline-actions"><button type="button" data-save-backup-directory>保存目录</button><button type="button" data-create-backup>立即备份</button></div>
        <div class="backup-operation" data-backup-operation hidden aria-live="polite">
          <div class="backup-operation-heading"><span data-backup-operation-text>正在准备备份…</span><strong data-backup-operation-percent>0%</strong></div>
          <div class="backup-operation-track" role="progressbar" aria-label="备份进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><i data-backup-operation-bar></i></div>
        </div>
        <p class="backup-operation-message" data-backup-operation-message hidden role="alert"></p>
      </div>
      <div class="settings-subsection settings-restore-section">
        <h4>数据恢复</h4>
        <p class="settings-note">恢复会覆盖当前全部业务数据。恢复前会自动创建一份“恢复前”备份。</p>
        <div class="backup-records" data-backup-records><p class="settings-note">正在读取备份记录…</p></div>
      </div>
    </section>
    </div>
    </div>
  </div>`;
  const emailValue = overlay.querySelector<HTMLElement>('.settings-email strong')!;
  emailValue.textContent = email;
  const input = overlay.querySelector<HTMLInputElement>('[data-access-token]')!;
  const note = overlay.querySelector<HTMLElement>('[data-settings-note]')!;
  const skillsBox = overlay.querySelector<HTMLElement>('.skill-downloads')!;
  const skills: { id: string; name: string; filename: string }[] = [];
  const providerInput = overlay.querySelector<HTMLSelectElement>('[data-model-provider]')!;
  const modelInput = overlay.querySelector<HTMLInputElement>('[data-model-name]')!;
  const baseUrlInput = overlay.querySelector<HTMLInputElement>('[data-model-base-url]')!;
  const apiKeyInput = overlay.querySelector<HTMLInputElement>('[data-model-api-key]')!;
  const saveModel = overlay.querySelector<HTMLButtonElement>('[data-save-model]')!;
  const deleteModel = overlay.querySelector<HTMLButtonElement>('[data-delete-model]')!;
  const modelNote = overlay.querySelector<HTMLElement>('[data-model-note]')!;
  const platformSource = overlay.querySelector<HTMLElement>('[data-platform-source]')!;
  const userSource = overlay.querySelector<HTMLElement>('[data-user-source]')!;
  const translationDomains = Array.from(overlay.querySelectorAll<HTMLInputElement>('[data-translation-domains] input[type="checkbox"]'));
  const translationMarket = overlay.querySelector<HTMLSelectElement>('[data-translation-market]')!;
  const translationMode = overlay.querySelector<HTMLSelectElement>('[data-translation-mode]')!;
  const translationContext = overlay.querySelector<HTMLTextAreaElement>('[data-translation-context]')!;
  const saveTranslation = overlay.querySelector<HTMLButtonElement>('[data-save-translation]')!;
  const translationNote = overlay.querySelector<HTMLElement>('[data-translation-note]')!;
  const backupDirectoryInput = overlay.querySelector<HTMLInputElement>('[data-backup-directory]')!;
  const backupSchedule = overlay.querySelector<HTMLInputElement>('[data-backup-schedule]')!;
  const backupRecords = overlay.querySelector<HTMLElement>('[data-backup-records]')!;
  const backupOperation = overlay.querySelector<HTMLElement>('[data-backup-operation]')!;
  const backupOperationText = overlay.querySelector<HTMLElement>('[data-backup-operation-text]')!;
  const backupOperationPercent = overlay.querySelector<HTMLElement>('[data-backup-operation-percent]')!;
  const backupOperationBar = overlay.querySelector<HTMLElement>('[data-backup-operation-bar]')!;
  const backupOperationTrack = overlay.querySelector<HTMLElement>('.backup-operation-track')!;
  const backupOperationMessage = overlay.querySelector<HTMLElement>('[data-backup-operation-message]')!;
  const settingsScope = scope === 'analysis' || scope === 'web' ? 'web' : 'desktop';
  if (settingsScope === 'desktop') {
    overlay.querySelector('[data-settings-category="account"]')?.remove();
  } else {
    for (const name of ['local', 'agent', 'translation', 'data', 'screen-lock']) {
      overlay.querySelector(`[data-settings-category="${name}"]`)?.remove();
    }
  }
  const categoryButtons = Array.from(overlay.querySelectorAll<HTMLButtonElement>('[data-settings-category]'));
  const categoryPanels = Array.from(overlay.querySelectorAll<HTMLElement>('[data-settings-panel]'));
  let accessToken = '';
  const showNote = (text: string) => { note.hidden = false; note.textContent = text; };
  const showBackupProgress = (progress: BackupProgress) => {
    const percent = Math.max(0, Math.min(100, Number(progress.percent) || 0));
    backupOperation.hidden = false;
    backupOperationText.textContent = progress.message;
    backupOperationPercent.textContent = `${percent}%`;
    backupOperationBar.style.width = `${percent}%`;
    backupOperationTrack.setAttribute('aria-valuenow', String(percent));
  };
  const showBackupMessage = (text: string, error = false) => {
    backupOperationMessage.hidden = false;
    backupOperationMessage.textContent = text;
    backupOperationMessage.classList.toggle('is-error', error);
  };
  const stopBackupWatch = window.youju?.onBackupProgress?.(showBackupProgress);
  const setToken = (token: string) => {
    accessToken = token;
    input.value = token.length > 12 ? `${token.slice(0, 6)}••••••••${token.slice(-4)}` : token;
  };
  type ModelConfig = {
    configured: boolean; provider: string; model: string; base_url: string; key_last4: string;
    mode: number; source: 'platform' | 'user'; can_save: boolean; active_configured: boolean;
    active_model: string; active_error: string;
  };
  const setModelConfig = (config: ModelConfig) => {
    providerInput.value = config.provider || 'deepseek';
    modelInput.value = config.model || 'deepseek-flash';
    baseUrlInput.value = config.base_url || 'https://api.deepseek.com';
    apiKeyInput.value = '';
    apiKeyInput.placeholder = config.configured && config.key_last4 ? `已安全保存（末尾 ${config.key_last4}）` : 'sk-...';
    const usePlatform = config.source === 'platform';
    platformSource.classList.toggle('is-selected', usePlatform);
    userSource.classList.toggle('is-selected', !usePlatform);
    for (const field of [modelInput, baseUrlInput, apiKeyInput]) field.disabled = !config.can_save;
    saveModel.disabled = !config.can_save;
    deleteModel.hidden = !config.configured || !config.can_save;
    const state = config.active_configured ? `当前生效：${config.active_model}` : (config.active_error || '尚未配置可用模型。');
    modelNote.textContent = config.can_save
      ? `${state} API Key 仅在服务端以 AES-256-GCM 加密保存，页面不会回显完整密钥。`
      : `${state} 当前由平台配置控制，用户自有模型编辑已锁定。`;
  };
  const close = () => { stopBackupWatch?.(); overlay.remove(); };
  const selectCategory = (category: string) => {
    categoryButtons.forEach(button => {
      const selected = button.dataset.settingsCategory === category;
      button.classList.toggle('is-active', selected);
      button.setAttribute('aria-selected', String(selected));
    });
    categoryPanels.forEach(panel => { panel.hidden = panel.dataset.settingsPanel !== category; });
  };
  categoryButtons.forEach(button => button.addEventListener('click', () => selectCategory(button.dataset.settingsCategory!)));
  const remoteInput = overlay.querySelector<HTMLInputElement>('[data-remote-base]')!;
  const pdfInput = overlay.querySelector<HTMLInputElement>('[data-pdf-dir]')!;
  remoteInput.value = remoteBase();
  if (settingsScope !== 'web') {
    void office.json<{ pdf_dir: string; pdf_dir_default: string }>('/local/preferences').then(prefs => {
      pdfInput.placeholder = prefs.pdf_dir_default || '留空使用默认目录';
      if (prefs.pdf_dir && prefs.pdf_dir !== prefs.pdf_dir_default) pdfInput.value = prefs.pdf_dir;
    }).catch(() => {});
  }
  const saveLocal = async (reset: boolean) => {
    const remote = reset ? DEFAULT_REMOTE_BASE : remoteInput.value.trim();
    const pdfDir = reset ? '' : pdfInput.value.trim();
    setRemoteBase(remote);
    remoteInput.value = remoteBase();
    if (reset) pdfInput.value = '';
    try {
      if (settingsScope !== 'web') {
        await office.json('/local/preferences', { method: 'PUT', body: JSON.stringify({ pdf_dir: pdfDir }) });
        await window.youju?.setConfig?.({ remoteBaseUrl: remoteBase(), pdfDir });
      }
      showNote(reset ? '已恢复默认。' : '本机配置已保存。');
    } catch (e) {
      showNote(e instanceof Error ? e.message : String(e));
    }
  };
  overlay.querySelector('[data-save-local]')!.addEventListener('click', () => { void saveLocal(false); });
  overlay.querySelector('[data-reset-local]')!.addEventListener('click', () => { void saveLocal(true); });
  bindShortcutSettings(overlay);
  bindScreenLockSettings(overlay);
  const versionLabel = overlay.querySelector<HTMLElement>('[data-app-version]')!;
  const versionStatus = overlay.querySelector<HTMLElement>('[data-version-status]')!;
  const checkVersion = overlay.querySelector<HTMLButtonElement>('[data-check-version]')!;
  const restartUpdate = overlay.querySelector<HTMLButtonElement>('[data-restart-update]')!;
  versionLabel.textContent = window.youju?.appVersion ? `v${window.youju.appVersion}` : 'Web 版';
  checkVersion.hidden = !window.youju?.checkVersion;
  checkVersion.onclick = async () => {
    if (!window.youju?.checkVersion) return;
    checkVersion.disabled = true; restartUpdate.hidden = true;
    versionStatus.textContent = '正在检查更新…';
    try {
      const result = await window.youju.checkVersion();
      versionLabel.textContent = `v${result.currentVersion}`;
      if (result.error || result.offline) versionStatus.textContent = `检查未完成：${result.error || '版本服务暂时不可用，请稍后重试。'}`;
      else if (result.available && result.latestVersion) {
        versionStatus.textContent = `发现新版本 v${result.latestVersion}，重启后进入更新流程。`;
        restartUpdate.hidden = !window.youju.restartForUpdate;
      } else versionStatus.textContent = result.latestVersion ? '当前已是最新版本。' : '暂无适用于当前平台的新版本。';
    } catch (error) { versionStatus.textContent = error instanceof Error ? error.message : String(error); }
    finally { checkVersion.disabled = false; }
  };
  restartUpdate.onclick = async () => {
    if (!window.youju?.restartForUpdate) return;
    if (!await askConfirm('将保存当前修改并重启应用，随后检查和下载新版本。是否继续？', '重启以更新')) return;
    restartUpdate.disabled = true;
    try {
      await flushSave();
      if (hasUnsavedWork()) throw new Error('当前修改尚未保存，请先处理保存问题后再重启。');
      await window.youju.restartForUpdate();
    } catch (error) { versionStatus.textContent = error instanceof Error ? error.message : String(error); restartUpdate.disabled = false; }
  };
  const refreshBackups = async () => {
    await renderBackupRecords(backupRecords, email);
  };
  overlay.querySelector('[data-save-backup-directory]')!.addEventListener('click', async () => {
    try {
      if (!window.youju?.setBackupDirectory) throw new Error('桌面备份服务未就绪，请完整退出并重新打开应用。');
      await window.youju.setBackupDirectory(backupDirectoryInput.value.trim());
      showBackupMessage('备份目录已保存，将在每日 12:00 和 18:00 自动备份。');
      await refreshBackups();
    } catch (e) {
      showBackupMessage(e instanceof Error ? e.message : String(e), true);
    }
  });
  backupSchedule.addEventListener('change', async () => {
    const enabled = backupSchedule.checked;
    try {
      if (!window.youju?.setBackupScheduleEnabled) throw new Error('桌面备份服务未就绪，请完整退出并重新打开应用。');
      await window.youju.setBackupScheduleEnabled(enabled);
      showBackupMessage(enabled ? '已开启自动备份，将在每日 12:00 和 18:00 执行。' : '已暂停自动备份，仍可随时手动备份。');
    } catch (e) {
      backupSchedule.checked = !enabled;
      showBackupMessage(e instanceof Error ? e.message : String(e), true);
    }
  });
  overlay.querySelector('[data-create-backup]')!.addEventListener('click', async () => {
    const button = overlay.querySelector<HTMLButtonElement>('[data-create-backup]')!;
    let unsubscribe: (() => void) | undefined;
    try {
      if (!window.youju?.createBackup) throw new Error('桌面备份服务未就绪，请完整退出并重新打开应用。');
      button.disabled = true;
      backupOperationMessage.hidden = true;
      showBackupProgress({ phase: 'preparing', percent: 0, message: '正在启动备份…' });
      unsubscribe = window.youju.onBackupProgress?.(showBackupProgress);
      const result = await window.youju.createBackup();
      showBackupMessage(result.warning || '备份完成，本地与服务器均已保存。', Boolean(result.warning));
      await refreshBackups();
    } catch (e) {
      showBackupMessage(e instanceof Error ? e.message : String(e), true);
    } finally {
      unsubscribe?.();
      button.disabled = false;
    }
  });
  overlay.addEventListener('click', e => { if (e.target === overlay) close(); });
  overlay.querySelector('[data-close]')!.addEventListener('click', close);
  overlay.querySelector('[data-copy]')!.addEventListener('click', async () => {
    if (!accessToken) return;
    try {
      await navigator.clipboard.writeText(accessToken);
      showNote('已复制令牌。');
    } catch {
      const fallback = document.createElement('textarea');
      fallback.value = accessToken;
      fallback.style.position = 'fixed';
      fallback.style.opacity = '0';
      document.body.append(fallback);
      fallback.select();
      const copied = document.execCommand('copy');
      fallback.remove();
      showNote(copied ? '已复制令牌。' : '浏览器不允许自动复制，请更换支持剪贴板权限的浏览器。');
    }
  });
  overlay.querySelector('[data-rotate]')!.addEventListener('click', async () => {
    if (!confirm('重新生成后，旧令牌立即失效。将重新下载写入新令牌的 skill。确定吗？')) return;
    try {
      if (settingsScope === 'web') { showNote('外部 Agent 令牌在桌面端设置里管理。'); return; }
      const data = await office.json<{ access_token: string }>('/auth/access-token/rotate', { method: 'POST' });
      setToken(data.access_token);
      showNote('已生成新令牌。请重新下载并安装 Agent Skill，旧令牌已失效。');
    } catch (e) {
      showNote(e instanceof Error ? e.message : String(e));
    }
  });
  overlay.querySelector<HTMLFormElement>('[data-password-form]')!.addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget as HTMLFormElement;
    const currentPassword = new FormData(form).get('current_password')?.toString() || '';
    const newPassword = new FormData(form).get('new_password')?.toString() || '';
    const confirmPassword = new FormData(form).get('confirm_password')?.toString() || '';
    if (newPassword !== confirmPassword) { showNote('两次输入的新密码不一致。'); return; }
    try {
      if (!remoteToken()) { showNote('请先登录远程账号后再修改密码。'); return; }
      await changeRemotePassword(currentPassword, newPassword);
      form.reset();
      if (settingsScope === 'web') { showNote('密码已更新。'); return; }
      try {
        await syncLocalPassword(newPassword);
        showNote('密码已更新，本机离线凭据已同步。');
      } catch {
        showNote('远程账号密码已更新；本机离线凭据同步失败，下次在线登录时会自动更新。');
      }
    } catch (e) {
      showNote(e instanceof Error ? e.message : String(e));
    }
  });
  saveModel.addEventListener('click', async () => {
    const apiKey = apiKeyInput.value.trim();
    if (!apiKey) { showNote('请填写 API Key；已保存的密钥不会再次显示。'); return; }
    saveModel.disabled = true;
    try {
      const payload = { provider: providerInput.value, model: modelInput.value.trim(), base_url: baseUrlInput.value.trim(), api_key: apiKey };
      await remoteJson<ModelConfig>('/api/account/model-config', { method: 'PUT', body: JSON.stringify(payload) });
      setModelConfig(await remoteJson<ModelConfig>('/api/account/model-config'));
      apiKeyInput.value = '';
      showNote('已按当前登录账号加密保存到远程服务。');
    } catch (e) {
      showNote(e instanceof Error ? e.message : String(e));
      saveModel.disabled = false;
    }
  });
  deleteModel.addEventListener('click', async () => {
    if (!confirm('移除后将无法使用这份自有模型配置。确定吗？')) return;
    try {
      await remoteJson('/api/account/model-config', { method: 'DELETE' });
      setModelConfig(await remoteJson<ModelConfig>('/api/account/model-config'));
      showNote('已移除自有模型配置。');
    } catch (e) {
      showNote(e instanceof Error ? e.message : String(e));
    }
  });
  saveTranslation.addEventListener('click', async () => {
    const domains = translationDomains.filter(input => input.checked).map(input => input.value);
    if (!domains.length) { translationNote.textContent = '请至少选择一个专业场景。'; return; }
    if (domains.length > 4) { translationNote.textContent = '最多可选择四个专业场景。'; return; }
    saveTranslation.disabled = true;
    try {
      if (settingsScope === 'web') { translationNote.textContent = '翻译设置在桌面端。'; return; }
      await office.json('/auth/translation-settings', {
        method: 'PUT',
        body: JSON.stringify({ domains, market: translationMarket.value, mode: translationMode.value, context: translationContext.value.trim() }),
      });
      translationNote.textContent = '翻译设置已保存，将用于之后的逐页翻译。';
    } catch (e) {
      translationNote.textContent = e instanceof Error ? e.message : String(e);
    } finally {
      saveTranslation.disabled = false;
    }
  });
  const accountAction = overlay.querySelector<HTMLButtonElement>('[data-account-action]')!;
  const signedIn = Boolean(remoteToken());
  accountAction.classList.toggle('settings-nav-logout', signedIn);
  accountAction.querySelector('i')?.setAttribute('data-lucide', signedIn ? 'log-out' : 'log-in');
  accountAction.querySelector('span')!.textContent = signedIn ? '退出登录' : '去登录';
  accountAction.addEventListener('click', () => {
    close();
    if (signedIn) onLogout();
    else onLogin();
  });
  document.body.append(overlay);
  if (settingsScope === 'web') selectCategory('account');
  createIcons({ icons });
  const readBackupStatus = window.youju?.backupStatus;
  if (readBackupStatus) {
    void readBackupStatus(email).then(status => {
      backupDirectoryInput.value = status.directory;
      backupSchedule.checked = status.enabled;
      return renderBackupRecords(backupRecords, email);
    }).catch(e => { backupRecords.textContent = e instanceof Error ? e.message : String(e); });
  }
  if (!remoteToken()) {
    modelNote.textContent = '请先登录账号。大模型配置按登录账号分开保存在远程服务。';
  } else {
    void remoteJson<ModelConfig>('/api/account/model-config').then(setModelConfig).catch(e => {
      modelNote.textContent = e instanceof Error ? e.message : String(e);
    });
  }
  if (settingsScope !== 'web') {
  void office.json<{ access_token: string }>('/auth/access-token').then(data => {
    setToken(data.access_token);
  }).catch(e => {
    showNote(e instanceof Error ? e.message : String(e));
  });
  void office.json<{ domains: string[]; market: string; mode: string; context: string }>('/auth/translation-settings').then(config => {
    const selected = new Set(config.domains || []);
    translationDomains.forEach(input => { input.checked = selected.has(input.value); });
    translationMarket.value = config.market || 'global';
    translationMode.value = config.mode || 'research';
    translationContext.value = config.context || '';
  }).catch(e => { translationNote.textContent = e instanceof Error ? e.message : String(e); });
  void office.json<{ skills: { id: string; name: string; filename: string }[] }>('/auth/skills').then(catalog => {
    skills.push(...catalog.skills);
    for (const skill of skills) {
      const button = document.createElement('button');
      button.type = 'button';
      button.innerHTML = `<i data-lucide="download"></i><span>下载 ${skill.name}</span>`;
      button.addEventListener('click', async () => {
        try {
          await office.download(`/auth/skills/${skill.id}`, skill.filename);
          showNote(`已下载 ${skill.filename}（含当前令牌）。`);
        } catch (e) {
          showNote(e instanceof Error ? e.message : String(e));
        }
      });
      skillsBox.append(button);
    }
    createIcons({ icons });
  }).catch(e => {
    showNote(e instanceof Error ? e.message : String(e));
  });
  }
}

export interface NavHandlers {
  onSurface: (kind: Kind) => void;
  onSelectAsset: (kind: Kind, id: string) => void;
  onSelectRecentAsset: (id: string) => void;
  onCloseRecentAsset: (id: string) => void;
  onReorderRecentAssets: (ids: string[]) => void;
  onNewAsset: (kind: Kind) => void;
  onRenameAsset: (kind: Kind, id: string) => void;
  onDeletePdf: (id: string) => Promise<boolean>;
  onDeleteAsset: (kind: Kind, id: string) => void;
  onSelectProject: (id: string) => void;
  onNewProject: () => void;
  onRenameProject: (id: string) => void;
  onLogout: () => void;
  onLogin: () => void;
  onOpenCalc: () => void;
  onOpenNotebook: () => void;
  onOpenTodos: () => void;
  onOpenPortfolio: () => void;
  onOpenPaper: () => void;
  /** 从资料库入口返回项目工作区。 */
  onClosePortfolio: () => void;
  onSelectPortfolio: (id: number) => void;
  onNewPortfolio: () => void;
  onRenamePortfolio: (id: number) => void;
  onDeletePortfolio: (id: number) => void;
  onPortfolioView: (view: PortfolioNavView) => void;
  onOpenInformation: () => void;
  onCloseInformation: () => void;
  onSelectInformation: (id: number) => void;
  onNewInformation: () => void;
  onRenameInformation: (id: number) => void;
  onDeleteInformation: (id: number) => void;
  onInformationView: (view: InformationNavView) => void;
  onOpenValuation: () => void;
  onValuationView: (view: ValuationNavView) => void;
  /** 打开只有入口、尚未实现的二级菜单。 */
  onOpenPlaceholder: (entry: PlaceholderEntry) => void;
}

export type PortfolioNavView = 'holdings' | 'stats' | 'backtest';
export interface PortfolioNavState {
  active: boolean;
  items: Array<{ id: number; name: string }>;
  currentId: number | null;
  view: PortfolioNavView;
  /** 持仓为 true。模拟仓不提供「全部持仓统计」。 */
  aggregate: boolean;
  noun: string;
  /** 模拟仓在净值统计之后提供回测。 */
  backtest?: boolean;
}

export type InformationNavView = 'today' | 'review';
export interface InformationNavState {
  active: boolean;
  items: InformationGroup[];
  currentId: number | null;
  view: InformationNavView;
}

export type ValuationNavView = 'analyses' | 'operations' | 'favorites';
/** 位置预留、尚未实现的二级菜单：配置管理、行业、股票池、交易计划。 */
export type PlaceholderEntry = 'allocation' | 'industry' | 'pool' | 'plan';
/** 分析库、交易两个一级菜单下，除资讯和持仓以外的入口状态。 */
export interface ModuleNavState {
  active: 'valuation' | PlaceholderEntry | null;
  valuationView: ValuationNavView;
}

type RailEntry = 'valuation' | 'information' | 'portfolio' | 'paper' | PlaceholderEntry;
/** label 里的 | 表示换行：侧栏只放得下三个字。 */
const RAIL_GROUPS: Array<{ id: Exclude<RailGroup, 'library'>; label: string; icon: string; entries: Array<{ id: RailEntry; label: string; title: string; icon: string }> }> = [
  { id: 'analysis', label: '分析库', icon: 'chart-no-axes-combined', entries: [
    { id: 'allocation', label: '配置|管理', title: '配置管理', icon: 'chart-pie' },
    { id: 'industry', label: '行业', title: '行业', icon: 'factory' },
    { id: 'valuation', label: '公司', title: '公司分析', icon: 'building-2' },
    { id: 'information', label: '资讯', title: '资讯', icon: 'newspaper' },
  ] },
  { id: 'trade', label: '交易', icon: 'arrow-left-right', entries: [
    { id: 'pool', label: '股票池', title: '股票池', icon: 'list-checks' },
    { id: 'paper', label: '模拟仓', title: '模拟仓', icon: 'flask-conical' },
    { id: 'plan', label: '交易|计划', title: '交易计划', icon: 'clipboard-list' },
    { id: 'portfolio', label: '持仓', title: '持仓管理', icon: 'briefcase-business' },
  ] },
];

let lastRailCurrent = '';
/** 上一次绘制时当前页面所在的一级菜单；换了菜单就把新的那个展开。 */
let lastActiveGroup: RailGroup | null = null;

export const PLACEHOLDER_LABELS: Record<PlaceholderEntry, { group: string; name: string; icon: string }> = {
  allocation: { group: '分析库', name: '配置管理', icon: 'chart-pie' },
  industry: { group: '分析库', name: '行业', icon: 'factory' },
  pool: { group: '交易', name: '股票池', icon: 'list-checks' },
  plan: { group: '交易', name: '交易计划', icon: 'clipboard-list' },
};

/** 「全部持仓统计」虚拟组合：不需要用户创建，列在所有组合之后、新建按钮之前。 */
export const ALL_PORTFOLIOS_ID = 0;
export const ALL_PORTFOLIOS_NAME = '全部持仓统计';

const PORTFOLIO_VIEWS: Array<{ id: PortfolioNavView; label: string; icon: string }> = [
  { id: 'holdings', label: '实时组合市值', icon: 'table-2' },
  { id: 'stats', label: '净值和收益统计', icon: 'chart-line' },
];

function closeMenus(event?: Event) {
  hidePdfNameBubble();
  if (event?.target instanceof Element && event.target.closest('.split-tab')) return;
  libraryOpenKind = null;
  document.querySelectorAll<HTMLElement>('.menu').forEach(menu => { menu.hidden = true; });
  document.querySelectorAll<HTMLButtonElement>('[data-caret], #settings-btn, #project-current').forEach(btn => btn.setAttribute('aria-expanded', 'false'));
}
if (!('officeMenuBound' in document)) {
  document.addEventListener('click', closeMenus);
  Object.assign(document, { officeMenuBound: true });
}

let pdfQuery = '';
let movingPdfId = '';
let pdfNameBubble: HTMLElement | null = null;
let documentQuery = '';
let movingDocumentId = '';

function showPdfNameBubble(anchor: HTMLElement, text: string) {
  if (!pdfNameBubble) {
    pdfNameBubble = document.createElement('div');
    pdfNameBubble.className = 'pdf-name-bubble';
    pdfNameBubble.setAttribute('role', 'tooltip');
    document.body.append(pdfNameBubble);
  }
  pdfNameBubble.textContent = text;
  pdfNameBubble.hidden = false;
  const rect = anchor.getBoundingClientRect();
  const width = pdfNameBubble.offsetWidth;
  const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
  pdfNameBubble.style.left = `${left}px`;
  pdfNameBubble.style.top = `${rect.bottom + 6}px`;
}

function hidePdfNameBubble() {
  if (pdfNameBubble) pdfNameBubble.hidden = true;
}

function reopenPdfMenu(workspace: Workspace, surface: Kind, handlers: NavHandlers) {
  libraryOpenKind = 'pdf';
  renderNav(workspace, surface, handlers);
  const menu = document.querySelector<HTMLElement>('.asset-rail .library-menu');
  const button = document.querySelector<HTMLButtonElement>('[data-rail-kind="pdf"]');
  if (!menu || !button) return;
  menu.hidden = false;
  menu.style.top = `${button.getBoundingClientRect().top}px`;
  button.setAttribute('aria-expanded', 'true');
  const search = menu.querySelector<HTMLInputElement>('.pdf-tree-search');
  if (search && pdfQuery) {
    search.focus();
    search.setSelectionRange(search.value.length, search.value.length);
  }
}

function fillProjectMenu(menu: HTMLElement, workspace: Workspace, handlers: NavHandlers) {
  const userId = workspace.user.id;
  let query = '';
  let moving = '';
  let busy = false;
  let error = '';
  const projects = workspace.projects;
  const projectIds = projects.map(project => project.id);
  const byId = new Map(projects.map(project => [project.id, project]));
  menu.classList.add('project-group-menu');
  menu.addEventListener('click', event => event.stopPropagation());

  const act = async (change: (next: ProjectGroupStore) => void) => {
    const stored = loadProjectGroups(userId);
    if (!stored || busy) return;
    const next = JSON.parse(JSON.stringify(stored)) as ProjectGroupStore;
    next.placements = Object.fromEntries(Object.entries(next.placements).filter(([id]) => byId.has(id)));
    change(next);
    busy = true;
    error = '';
    render();
    try { await saveProjectGroups(userId, next); moving = ''; }
    catch (cause) { error = `分组保存失败：${cause instanceof Error ? cause.message : String(cause)}`; }
    finally { busy = false; if (menu.isConnected) render(); }
  };

  const render = () => {
    const focused = menu.querySelector('input') === document.activeElement;
    const cursor = menu.querySelector('input')?.selectionStart;
    menu.replaceChildren();
    const store = loadProjectGroups(userId);
    const search = document.createElement('input');
    search.type = 'search';
    search.className = 'pdf-tree-search';
    search.placeholder = '查找项目或分组';
    search.setAttribute('aria-label', search.placeholder);
    search.value = query;
    search.oninput = () => { query = search.value; render(); };
    menu.append(search);
    if (error) {
      const message = document.createElement('div');
      message.className = 'project-group-error';
      message.setAttribute('role', 'alert');
      message.textContent = error;
      menu.append(message);
    }
    if (!store) {
      const retry = document.createElement('button');
      retry.textContent = error ? '重试加载分组' : '正在加载分组…';
      retry.disabled = !error;
      retry.onclick = () => { error = ''; render(); void hydrate(); };
      menu.append(retry);
    } else {
      const q = query.trim().toLowerCase();
      const appendProject = (id: string, depth: number, force = false) => {
        const project = byId.get(id);
        if (!project || (!force && q && !project.name.toLowerCase().includes(q))) return;
        const row = document.createElement('div');
        row.className = 'menu-row pdf-tree-row';
        row.style.paddingLeft = `${depth * 14}px`;
        const open = document.createElement('button');
        open.type = 'button';
        open.dataset.projectId = id;
        open.className = id === workspace.project.id ? 'active' : '';
        open.textContent = project.name;
        open.title = project.name;
        open.onclick = () => { closeMenus(); handlers.onSelectProject(id); };
        const move = iconButton('folder-input', `移动 ${project.name} 到分组`, () => { moving = moving === id ? '' : id; render(); });
        const edit = iconButton('pencil', `重命名 ${project.name}`, () => { closeMenus(); handlers.onRenameProject(id); });
        const copy = titleCopyButton(project.name, '复制项目定位标题');
        row.append(open, move, edit, copy);
        menu.append(row);
        if (moving !== id) return;
        const picker = document.createElement('div');
        picker.className = 'pdf-tree-move';
        for (const choice of [{ id: '', path: '未分组' }, ...folderPaths(store.folders)]) {
          const button = document.createElement('button');
          button.textContent = choice.path;
          button.onclick = () => { void act(next => placePdf(next, id, choice.id || null)); };
          picker.append(button);
        }
        menu.append(picker);
      };
      const appendGroup = (group: PdfFolder, depth: number, ancestorMatch = false) => {
        if (q && !ancestorMatch && !folderMatches(group, q, id => byId.get(id)?.name || '', store)) return;
        const named = ancestorMatch || !q || group.name.toLowerCase().includes(q);
        const expanded = Boolean(q) || !store.collapsed[group.id];
        const row = document.createElement('div');
        row.className = 'menu-row pdf-tree-row pdf-tree-folder';
        row.style.paddingLeft = `${depth * 14}px`;
        const toggle = document.createElement('button');
        toggle.className = 'pdf-tree-folder-name';
        toggle.setAttribute('aria-expanded', String(expanded));
        toggle.innerHTML = `<i data-lucide="${expanded ? 'chevron-down' : 'chevron-right'}"></i><i data-lucide="folder"></i><span></span>`;
        toggle.querySelector('span')!.textContent = group.name;
        toggle.onclick = () => { if (!q) void act(next => { next.collapsed[group.id] = !next.collapsed[group.id]; }); };
        const add = iconButton('folder-plus', `在 ${group.name} 下新建分组`, async () => {
          const name = await askText('新建子分组', '分组名称');
          if (name?.trim()) await act(next => { addPdfFolder(next, group.id, name.trim()); });
        });
        const edit = iconButton('pencil', `重命名分组 ${group.name}`, async () => {
          const name = await askText('重命名分组', '分组名称', group.name);
          if (name?.trim()) await act(next => renamePdfFolder(next, group.id, name.trim()));
        });
        const remove = iconButton('trash-2', `删除分组 ${group.name}`, async () => {
          if (await askConfirm(`删除分组「${group.name}」？项目不会删除，其项目和子分组将移到上一级。`, '删除分组')) {
            await act(next => deletePdfFolder(next, group.id));
          }
        });
        row.append(toggle, add, edit, remove);
        menu.append(row);
        if (!expanded) return;
        group.children.forEach(child => appendGroup(child, depth + 1, named));
        pdfsInFolder(store, group.id, projectIds).forEach(id => appendProject(id, depth + 1, named));
      };
      store.folders.forEach(group => appendGroup(group, 0));
      pdfsInFolder(store, null, projectIds).forEach(id => appendProject(id, 0));
      const addGroup = document.createElement('button');
      addGroup.className = 'menu-new';
      addGroup.textContent = '新建分组';
      addGroup.onclick = async () => {
        const name = await askText('新建分组', '分组名称');
        if (name?.trim()) await act(next => { addPdfFolder(next, null, name.trim()); });
      };
      menu.append(addGroup);
    }
    const addProject = document.createElement('button');
    addProject.id = 'new-project';
    addProject.className = 'menu-new';
    addProject.textContent = '新建项目';
    addProject.onclick = () => { closeMenus(); handlers.onNewProject(); };
    menu.append(addProject);
    menu.setAttribute('aria-busy', String(busy));
    if (busy) menu.querySelectorAll<HTMLButtonElement>('button').forEach(button => { button.disabled = true; });
    createIcons({ icons });
    if (focused) { search.focus(); search.setSelectionRange(cursor ?? query.length, cursor ?? query.length); }
  };
  const hydrate = async () => {
    try { await hydrateProjectGroups(userId); }
    catch (cause) { error = `分组读取失败：${cause instanceof Error ? cause.message : String(cause)}`; }
    if (menu.isConnected) render();
  };
  render();
  void hydrate();
}

function fillPdfMenu(
  menu: HTMLElement,
  assets: Asset[],
  currentId: string,
  projectId: string,
  projectName: string,
  refresh: () => void,
  onDelete: (id: string) => Promise<boolean>,
) {
  hidePdfNameBubble();
  void hydratePdfFolders(projectId).then(changed => { if (changed) refresh(); });
  const store = loadPdfFolders(projectId);
  const byId = new Map(assets.map(asset => [asset.id, asset]));
  const assetName = (id: string) => byId.get(id)?.name || '';

  const search = document.createElement('input');
  search.className = 'pdf-tree-search';
  search.type = 'search';
  search.placeholder = '查找 PDF 或文件夹';
  search.value = pdfQuery;
  search.setAttribute('aria-label', '查找 PDF 或文件夹');
  search.addEventListener('click', e => e.stopPropagation());
  search.addEventListener('input', () => {
    pdfQuery = search.value;
    refresh();
  });
  menu.append(search);

  const query = pdfQuery.trim().toLowerCase();
  const visible = (asset: Asset) => !query || asset.name.toLowerCase().includes(query);

  const appendPdf = (parent: HTMLElement, asset: Asset, depth: number, force = false) => {
    if (!force && !visible(asset)) return;
    const row = document.createElement('div');
    row.className = 'menu-row pdf-tree-row';
    row.style.paddingLeft = `${depth * 14}px`;
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.assetId = asset.id;
    button.className = currentId === asset.id ? 'active' : '';
    button.innerHTML = '<i data-lucide="file-text"></i>';
    const name = document.createElement('span');
    name.textContent = asset.name;
    button.append(name);
    const fullName = asset.filename || asset.name;
    button.addEventListener('mouseenter', () => showPdfNameBubble(button, fullName));
    button.addEventListener('mouseleave', hidePdfNameBubble);
    button.addEventListener('click', hidePdfNameBubble);
    const move = document.createElement('button');
    move.type = 'button';
    move.className = 'menu-edit';
    move.title = '移动到文件夹';
    move.setAttribute('aria-label', `移动 ${asset.name}`);
    move.innerHTML = '<i data-lucide="folder-input"></i>';
    move.addEventListener('click', e => {
      e.stopPropagation();
      movingPdfId = movingPdfId === asset.id ? '' : asset.id;
      refresh();
    });
    const edit = document.createElement('button');
    edit.type = 'button';
    edit.className = 'menu-edit';
    edit.dataset.renameAsset = asset.id;
    edit.title = '重命名';
    edit.setAttribute('aria-label', `重命名 ${asset.name}`);
    edit.innerHTML = '<i data-lucide="pencil"></i>';
    const copy = titleCopyButton(`${projectName}-${asset.name}`, `复制 ${LABELS.pdf}定位标题`);
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'menu-edit';
    remove.title = '删除';
    remove.setAttribute('aria-label', `删除 ${asset.name}`);
    remove.innerHTML = '<i data-lucide="trash-2"></i>';
    remove.addEventListener('click', async e => {
      e.stopPropagation();
      if (await onDelete(asset.id)) refresh();
    });
    row.append(button, move, edit, copy, remove);
    parent.append(row);
    if (movingPdfId !== asset.id) return;
    const picker = document.createElement('div');
    picker.className = 'pdf-tree-move';
    const choices: { id: string | null; path: string }[] = [
      { id: null, path: '根目录' },
      ...folderPaths(store.folders),
    ];
    for (const choice of choices) {
      const item = document.createElement('button');
      item.type = 'button';
      item.textContent = choice.path;
      item.addEventListener('click', e => {
        e.stopPropagation();
        const next = loadPdfFolders(projectId);
        placePdf(next, asset.id, choice.id);
        savePdfFolders(projectId, next);
        movingPdfId = '';
        refresh();
      });
      picker.append(item);
    }
    parent.append(picker);
  };

  const appendFolder = (parent: HTMLElement, folder: PdfFolder, depth: number) => {
    if (query && !folderMatches(folder, query, assetName, store)) return;
    const named = !query || folder.name.toLowerCase().includes(query);
    const open = query ? true : !store.collapsed[folder.id];
    const row = document.createElement('div');
    row.className = 'menu-row pdf-tree-row pdf-tree-folder';
    row.style.paddingLeft = `${depth * 14}px`;
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'pdf-tree-folder-name';
    toggle.innerHTML = `<i data-lucide="${open ? 'chevron-down' : 'chevron-right'}"></i><i data-lucide="folder"></i>`;
    const label = document.createElement('span');
    label.textContent = folder.name;
    toggle.append(label);
    toggle.addEventListener('click', e => {
      e.stopPropagation();
      if (query) return;
      const next = loadPdfFolders(projectId);
      next.collapsed[folder.id] = !next.collapsed[folder.id];
      savePdfFolders(projectId, next);
      refresh();
    });
    const add = iconButton('folder-plus', `在 ${folder.name} 下新建文件夹`, async () => {
      const name = await askText('新建文件夹', '文件夹名称');
      if (!name) return;
      const next = loadPdfFolders(projectId);
      addPdfFolder(next, folder.id, name);
      savePdfFolders(projectId, next);
      refresh();
    });
    const edit = iconButton('pencil', `重命名 ${folder.name}`, async () => {
      const name = await askText('重命名文件夹', '文件夹名称', folder.name);
      if (!name) return;
      const next = loadPdfFolders(projectId);
      renamePdfFolder(next, folder.id, name);
      savePdfFolders(projectId, next);
      refresh();
    });
    const remove = iconButton('trash-2', `删除文件夹 ${folder.name}`, () => {
      const next = loadPdfFolders(projectId);
      deletePdfFolder(next, folder.id);
      savePdfFolders(projectId, next);
      refresh();
    });
    row.append(toggle, add, edit, remove);
    parent.append(row);
    if (!open) return;
    for (const child of folder.children) appendFolder(parent, child, depth + 1);
    for (const id of pdfsInFolder(store, folder.id, assets.map(asset => asset.id))) {
      const asset = byId.get(id);
      if (asset) appendPdf(parent, asset, depth + 1, named);
    }
  };

  for (const folder of store.folders) appendFolder(menu, folder, 0);
  for (const id of pdfsInFolder(store, null, assets.map(asset => asset.id))) {
    const asset = byId.get(id);
    if (asset) appendPdf(menu, asset, 0);
  }

  const addFolder = document.createElement('button');
  addFolder.type = 'button';
  addFolder.className = 'menu-new';
  addFolder.textContent = '新建文件夹';
  addFolder.addEventListener('click', async e => {
    e.stopPropagation();
    const name = await askText('新建文件夹', '文件夹名称');
    if (!name) return;
    const next = loadPdfFolders(projectId);
    addPdfFolder(next, null, name);
    savePdfFolders(projectId, next);
    refresh();
  });
  menu.append(addFolder);
}

function reopenDocumentMenu(workspace: Workspace, surface: Kind, handlers: NavHandlers) {
  libraryOpenKind = 'document';
  renderNav(workspace, surface, handlers);
  const menu = document.querySelector<HTMLElement>('.asset-rail .library-menu');
  const button = document.querySelector<HTMLButtonElement>('[data-rail-kind="document"]');
  if (!menu || !button) return;
  menu.hidden = false;
  menu.style.top = `${button.getBoundingClientRect().top}px`;
  button.setAttribute('aria-expanded', 'true');
  const search = menu.querySelector<HTMLInputElement>('.pdf-tree-search');
  if (search && documentQuery) {
    search.focus();
    search.setSelectionRange(search.value.length, search.value.length);
  }
}

function fillDocumentMenu(
  menu: HTMLElement,
  assets: Asset[],
  currentId: string,
  projectId: string,
  projectName: string,
  refresh: () => void,
) {
  hidePdfNameBubble();
  void hydrateDocumentFolders(projectId).then(changed => { if (changed) refresh(); });
  const store = loadDocumentFolders(projectId);
  const byId = new Map(assets.map(asset => [asset.id, asset]));
  const assetName = (id: string) => byId.get(id)?.name || '';

  const search = document.createElement('input');
  search.className = 'pdf-tree-search';
  search.type = 'search';
  search.placeholder = '查找文档或文件夹';
  search.value = documentQuery;
  search.setAttribute('aria-label', '查找文档或文件夹');
  search.addEventListener('click', e => e.stopPropagation());
  search.addEventListener('input', () => {
    documentQuery = search.value;
    refresh();
  });
  menu.append(search);

  const query = documentQuery.trim().toLowerCase();
  const visible = (asset: Asset) => !query || asset.name.toLowerCase().includes(query);

  const appendDocument = (parent: HTMLElement, asset: Asset, depth: number, force = false) => {
    if (!force && !visible(asset)) return;
    const row = document.createElement('div');
    row.className = 'menu-row pdf-tree-row';
    row.style.paddingLeft = `${depth * 14}px`;
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.assetId = asset.id;
    button.className = currentId === asset.id ? 'active' : '';
    button.innerHTML = '<i data-lucide="file-text"></i>';
    const name = document.createElement('span');
    name.textContent = asset.name;
    button.append(name);
    const scope = document.createElement('small');
    scope.className = 'asset-visibility';
    scope.textContent = asset.placement === 'user' ? '我可见' : '项目可见';
    button.append(scope);
    button.addEventListener('mouseenter', () => showPdfNameBubble(button, asset.name));
    button.addEventListener('mouseleave', hidePdfNameBubble);
    button.addEventListener('click', hidePdfNameBubble);
    const move = document.createElement('button');
    move.type = 'button';
    move.className = 'menu-edit';
    move.title = '移动到文件夹';
    move.setAttribute('aria-label', `移动 ${asset.name}`);
    move.innerHTML = '<i data-lucide="folder-input"></i>';
    move.addEventListener('click', e => {
      e.stopPropagation();
      movingDocumentId = movingDocumentId === asset.id ? '' : asset.id;
      refresh();
    });
    const edit = document.createElement('button');
    edit.type = 'button';
    edit.className = 'menu-edit';
    edit.dataset.renameAsset = asset.id;
    edit.title = '编辑';
    edit.setAttribute('aria-label', `编辑 ${asset.name}`);
    edit.innerHTML = '<i data-lucide="pencil"></i>';
    const copy = titleCopyButton(`${projectName}-${asset.name}`, `复制 ${LABELS.document}定位标题`);
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'menu-edit menu-delete';
    remove.dataset.deleteAsset = asset.id;
    remove.title = '删除';
    remove.setAttribute('aria-label', `删除 ${asset.name}`);
    remove.innerHTML = '<i data-lucide="trash-2"></i>';
    row.append(button, move, edit, copy, remove);
    parent.append(row);
    if (movingDocumentId !== asset.id) return;
    const picker = document.createElement('div');
    picker.className = 'pdf-tree-move';
    const choices: { id: string | null; path: string }[] = [
      { id: null, path: '根目录' },
      ...documentFolderPaths(store.folders),
    ];
    for (const choice of choices) {
      const item = document.createElement('button');
      item.type = 'button';
      item.textContent = choice.path;
      item.addEventListener('click', e => {
        e.stopPropagation();
        const next = loadDocumentFolders(projectId);
        placeDocument(next, asset.id, choice.id);
        saveDocumentFolders(projectId, next);
        movingDocumentId = '';
        refresh();
      });
      picker.append(item);
    }
    parent.append(picker);
  };

  const appendFolder = (parent: HTMLElement, folder: DocumentFolder, depth: number) => {
    if (query && !documentFolderMatches(folder, query, assetName, store)) return;
    const named = !query || folder.name.toLowerCase().includes(query);
    const open = query ? true : !store.collapsed[folder.id];
    const row = document.createElement('div');
    row.className = 'menu-row pdf-tree-row pdf-tree-folder';
    row.style.paddingLeft = `${depth * 14}px`;
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'pdf-tree-folder-name';
    toggle.innerHTML = `<i data-lucide="${open ? 'chevron-down' : 'chevron-right'}"></i><i data-lucide="folder"></i>`;
    const label = document.createElement('span');
    label.textContent = folder.name;
    toggle.append(label);
    toggle.addEventListener('click', e => {
      e.stopPropagation();
      if (query) return;
      const next = loadDocumentFolders(projectId);
      next.collapsed[folder.id] = !next.collapsed[folder.id];
      saveDocumentFolders(projectId, next);
      refresh();
    });
    const add = iconButton('folder-plus', `在 ${folder.name} 下新建文件夹`, async () => {
      const name = await askText('新建文件夹', '文件夹名称');
      if (!name) return;
      const next = loadDocumentFolders(projectId);
      addDocumentFolder(next, folder.id, name);
      saveDocumentFolders(projectId, next);
      refresh();
    });
    const edit = iconButton('pencil', `重命名 ${folder.name}`, async () => {
      const name = await askText('重命名文件夹', '文件夹名称', folder.name);
      if (!name) return;
      const next = loadDocumentFolders(projectId);
      renameDocumentFolder(next, folder.id, name);
      saveDocumentFolders(projectId, next);
      refresh();
    });
    const remove = iconButton('trash-2', `删除文件夹 ${folder.name}`, () => {
      const next = loadDocumentFolders(projectId);
      deleteDocumentFolder(next, folder.id);
      saveDocumentFolders(projectId, next);
      refresh();
    });
    row.append(toggle, add, edit, remove);
    parent.append(row);
    if (!open) return;
    for (const child of folder.children) appendFolder(parent, child, depth + 1);
    for (const id of documentsInFolder(store, folder.id, assets.map(asset => asset.id))) {
      const asset = byId.get(id);
      if (asset) appendDocument(parent, asset, depth + 1, named);
    }
  };

  for (const folder of store.folders) appendFolder(menu, folder, 0);
  for (const id of documentsInFolder(store, null, assets.map(asset => asset.id))) {
    const asset = byId.get(id);
    if (asset) appendDocument(menu, asset, 0);
  }

  const addFolder = document.createElement('button');
  addFolder.type = 'button';
  addFolder.className = 'menu-new';
  addFolder.textContent = '新建文件夹';
  addFolder.addEventListener('click', async e => {
    e.stopPropagation();
    const name = await askText('新建文件夹', '文件夹名称');
    if (!name) return;
    const next = loadDocumentFolders(projectId);
    addDocumentFolder(next, null, name);
    saveDocumentFolders(projectId, next);
    refresh();
  });
  menu.append(addFolder);
}

function iconButton(icon: string, label: string, run: () => void) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'menu-edit';
  button.title = label;
  button.setAttribute('aria-label', label);
  button.innerHTML = `<i data-lucide="${icon}"></i>`;
  button.addEventListener('click', e => {
    e.stopPropagation();
    run();
  });
  return button;
}

let titleCopyNotice: HTMLElement | null = null;
let titleCopyNoticeTimer: number | undefined;

function showTitleCopyNotice(text: string) {
  if (!titleCopyNotice) {
    titleCopyNotice = document.createElement('div');
    titleCopyNotice.className = 'title-copy-notice';
    titleCopyNotice.setAttribute('role', 'status');
    titleCopyNotice.setAttribute('aria-live', 'polite');
    document.body.append(titleCopyNotice);
  }

  titleCopyNotice.textContent = `已复制：${text}`;
  titleCopyNotice.hidden = false;

  if (titleCopyNoticeTimer !== undefined) {
    window.clearTimeout(titleCopyNoticeTimer);
  }
  titleCopyNoticeTimer = window.setTimeout(() => {
    if (titleCopyNotice) titleCopyNotice.hidden = true;
  }, 1800);
}

async function copyTitlePath(button: HTMLButtonElement, text: string) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      const input = document.createElement('textarea');
      input.value = text;
      input.setAttribute('readonly', '');
      input.style.cssText = 'position:fixed;opacity:0;pointer-events:none';
      document.body.append(input);
      input.select();
      const copied = document.execCommand('copy');
      input.remove();
      if (!copied) throw new Error('浏览器未允许复制。');
    }
    const title = button.title;
    button.title = '已复制';
    showTitleCopyNotice(text);
    window.setTimeout(() => { button.title = title; }, 1200);
  } catch (error) {
    window.dispatchEvent(new CustomEvent('office-error', {
      detail: error instanceof Error ? `复制失败：${error.message}` : '复制失败。',
    }));
  }
}

function titleCopyButton(text: string, label: string) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'menu-edit';
  button.title = label;
  button.setAttribute('aria-label', label);
  button.innerHTML = '<i data-lucide="copy"></i>';
  button.addEventListener('click', event => {
    event.stopPropagation();
    void copyTitlePath(button, text);
  });
  return button;
}

export function renderNav(workspace: Workspace, surface: Kind, handlers: NavHandlers, portfolio?: PortfolioNavState, information?: InformationNavState, modules?: ModuleNavState, shell: AppShell = 'desktop') {
  hidePdfNameBubble();
  const left = document.querySelector<HTMLElement>('.workspace-nav')!;
  const right = document.querySelector('.account-nav')!;
  const main = document.querySelector('#app > main')!;
  let rail = document.querySelector<HTMLElement>('.asset-rail');
  if (!rail) {
    rail = document.createElement('nav');
    rail.className = 'asset-rail';
    rail.setAttribute('aria-label', shell === 'analysis' ? '分析库、交易与设置' : '资料库与设置');
    main.prepend(rail);
  }
  const bookActive = Boolean(portfolio?.active);
  const paperActive = bookActive && portfolio?.aggregate === false;
  const portfolioActive = bookActive && !paperActive;
  const informationActive = Boolean(information?.active);
  const moduleActive = modules?.active ?? null;
  const activeEntry: RailEntry | null = paperActive ? 'paper' : portfolioActive ? 'portfolio' : informationActive ? 'information' : moduleActive;
  const libraryActive = !activeEntry && LIBRARY_KINDS.includes(surface);
  // 一级菜单同一时间只展开一个；没有保存过时展开当前页面所在的那个。
  const railGroupsSource = shell === 'desktop' ? [] : RAIL_GROUPS;
  const activeGroup: RailGroup = railGroupsSource.find(group => group.entries.some(entry => entry.id === activeEntry))?.id ?? (shell === 'analysis' ? 'analysis' : 'library');
  let openGroup = openRailGroup(workspace.user.id, activeGroup);
  // 不经侧栏也能换页面（比如关闭持仓回到项目），展开的菜单跟着当前页面走。
  if (lastActiveGroup && lastActiveGroup !== activeGroup && openGroup !== activeGroup) {
    openGroup = activeGroup;
    saveOpenRailGroup(workspace.user.id, activeGroup);
  }
  lastActiveGroup = activeGroup;
  const groupCurrent: Record<RailGroup, boolean> = {
    library: libraryActive,
    analysis: Boolean(activeEntry) && activeGroup === 'analysis',
    trade: Boolean(activeEntry) && activeGroup === 'trade',
  };
  const groupClass = (group: RailGroup) => `asset-rail-group${group === 'library' ? ' asset-rail-library' : ''}${openGroup === group ? ' is-open' : ''}`;
  const libraryGroupExpanded = openGroup === 'library';
  // Recent items clip within their own strip; the navigation itself must let menus extend below the header.
  left.style.overflow = 'visible';
  const bookNoun = portfolio?.noun || '投资组合';
  left.innerHTML = bookActive
    ? `<div class="split-tab project-tab portfolio-tab">
    <button id="portfolio-current" type="button" title="当前${bookNoun}" aria-haspopup="menu" aria-expanded="false"><i data-lucide="${portfolio?.aggregate === false ? 'flask-conical' : 'briefcase-business'}"></i><span></span><i data-lucide="chevron-down"></i></button>
    <div class="menu" role="menu" hidden></div>
  </div><span class="nav-divider" aria-hidden="true"></span><div class="portfolio-views" role="tablist" aria-label="组合功能"></div>`
    : informationActive
    ? `<div class="split-tab project-tab portfolio-tab information-tab"><button id="information-current" type="button" aria-haspopup="menu" aria-expanded="false"><i data-lucide="newspaper"></i><span></span><i data-lucide="chevron-down"></i></button><div class="menu" role="menu" hidden></div></div><span class="nav-divider" aria-hidden="true"></span><div class="portfolio-views information-views" role="tablist" aria-label="资讯功能"></div>`
    : moduleActive
    ? `<div class="module-current"><i data-lucide="${moduleActive === 'valuation' ? 'building-2' : PLACEHOLDER_LABELS[moduleActive].icon}"></i><span>${moduleActive === 'valuation' ? '分析库 · 公司' : `${PLACEHOLDER_LABELS[moduleActive].group} · ${PLACEHOLDER_LABELS[moduleActive].name}`}</span></div>${moduleActive === 'valuation' ? '<span class="nav-divider" aria-hidden="true"></span><div class="portfolio-views valuation-views" role="tablist" aria-label="公司分析功能"></div>' : ''}`
    : `<div class="split-tab project-tab">
    <button id="project-current" type="button" title="当前项目" aria-haspopup="menu" aria-expanded="false"><span></span><i data-lucide="chevron-down"></i></button>
    <div class="menu" role="menu" hidden></div>
  </div><span class="nav-divider" aria-hidden="true"></span><div class="recent-assets" aria-label="最近打开"></div>`;

  const brand = `<div class="asset-rail-brand" role="img" aria-label="youjulab"><img src="/brand/youju-logo.png" alt="youjulab"></div>`;
  const groupHtml = railGroupsSource.map(group => {
    const expanded = openGroup === group.id;
    const current = groupCurrent[group.id];
    return `<div class="${groupClass(group.id)}">
    <button type="button" class="asset-rail-item library-group-toggle${current && !expanded ? ' is-current' : ''}" data-group-toggle="${group.id}" title="${expanded ? '折叠' : '展开'}${group.label}" aria-label="${group.label}" aria-controls="${group.id}-group-items" aria-expanded="${expanded}"><i data-lucide="${group.icon}"></i><span>${group.label}</span><i class="library-group-caret" data-lucide="chevron-right" aria-hidden="true"></i></button>
    <div class="asset-rail-items" id="${group.id}-group-items" role="group" aria-label="${group.label}"${expanded ? '' : ' hidden'}>${group.entries.map(entry => {
      const active = entry.id === activeEntry;
      // 持仓、资讯沿用原来的 id 和 aria-pressed。
      const legacy = entry.id === 'portfolio' || entry.id === 'information' ? ` aria-pressed="${active}"` : '';
      return `<button id="${entry.id}-btn" type="button" class="asset-rail-item${entry.label.includes('|') ? ' is-two-line' : ''}" data-rail-entry="${entry.id}" title="${entry.title}" aria-label="${entry.title}"${legacy}${active ? ' aria-current="page"' : ''}><i data-lucide="${entry.icon}"></i><span>${entry.label.replace('|', '<br>')}</span></button>`;
    }).join('')}</div></div>`;
  }).join('');
  // 重绘会重建侧栏，记住滚动位置，免得点一下就跳回顶部。
  const railScroll = rail.querySelector<HTMLElement>('.asset-rail-groups')?.scrollTop ?? 0;
  const libraryRail = shell === 'analysis' ? '' : `<div class="${groupClass('library')}">
    <button type="button" id="library-group-toggle" data-group-toggle="library" class="asset-rail-item library-group-toggle${libraryActive && !libraryGroupExpanded ? ' is-current' : ''}" title="${libraryGroupExpanded ? '折叠' : '展开'}资料库" aria-label="资料库" aria-controls="library-group-items" aria-expanded="${libraryGroupExpanded}"><i data-lucide="library-big"></i><span>资料库</span><i class="library-group-caret" data-lucide="chevron-right" aria-hidden="true"></i></button>
    <div class="asset-rail-items" id="library-group-items" role="group" aria-label="资料库资产类型"${libraryGroupExpanded ? '' : ' hidden'}>${LIBRARY_KINDS.map(kind => { const label = kind === 'project_plan' ? '计划' : LABELS[kind]; return `<button type="button" class="asset-rail-item" data-rail-kind="${kind}" title="${LABELS[kind]}" aria-label="${LABELS[kind]}" aria-haspopup="menu" aria-expanded="false"${libraryActive && surface === kind ? ' aria-current="page"' : ''}><i data-lucide="${kindIcon(kind)}"></i><span>${label}</span></button>`; }).join('')}</div></div>`;
  const libraryTab = shell === 'analysis' ? '' : `<div class="split-tab library-tab"><div class="menu library-menu" role="menu" hidden></div></div>`;
  rail.innerHTML = `${brand}<div class="asset-rail-groups">${libraryRail}${groupHtml}</div>
    ${libraryTab}
    <div class="asset-rail-bottom"><button id="settings-btn" type="button" aria-haspopup="dialog" aria-label="设置"><i data-lucide="settings"></i><span>设置</span></button></div>`;
  const railGroups = rail.querySelector<HTMLElement>('.asset-rail-groups')!;

  const openEntry = (entry: RailEntry) => {
    if (entry === 'portfolio') handlers.onOpenPortfolio();
    else if (entry === 'paper') handlers.onOpenPaper();
    else if (entry === 'information') handlers.onOpenInformation();
    else if (entry === 'valuation') handlers.onOpenValuation();
    else handlers.onOpenPlaceholder(entry);
  };
  for (const group of RAIL_GROUPS) {
    if (activeEntry && group.entries.some(entry => entry.id === activeEntry)) {
      rememberRailEntry(workspace.user.id, group.id, activeEntry);
    }
  }
  rail.querySelectorAll<HTMLButtonElement>('[data-rail-entry]').forEach(button => {
    button.onclick = event => {
      event.stopPropagation();
      closeMenus();
      const entry = button.dataset.railEntry as RailEntry;
      openEntry(entry);
    };
  });
  const library = rail.querySelector<HTMLElement>('.library-tab');
  const libraryMenu = rail.querySelector<HTMLElement>('.library-menu');
  const railButton = (kind: Kind) => rail!.querySelector<HTMLButtonElement>(`[data-rail-kind="${kind}"]`)!;
  const showLibraryRoot = () => {
    if (!library || !libraryMenu) return;
    libraryOpenKind = null;
    delete library.dataset.kind;
    libraryMenu.replaceChildren();
    libraryMenu.hidden = true;
    rail!.querySelectorAll<HTMLButtonElement>('[data-rail-kind]').forEach(button => button.setAttribute('aria-expanded', 'false'));
  };
  const showLibraryKind = (kind: Kind) => {
    if (!library || !libraryMenu) return;
    libraryOpenKind = kind;
    library.dataset.kind = kind;
    rail!.querySelectorAll<HTMLButtonElement>('[data-rail-kind]').forEach(button => button.setAttribute('aria-expanded', String(button.dataset.railKind === kind)));
    libraryMenu.replaceChildren();
    const items = workspace.assets[kind];
    const current = workspace.selected[kind];
    if (kind === 'pdf') {
      fillPdfMenu(
        libraryMenu, items, current?.id || '', workspace.project.id, workspace.project.name,
        () => reopenPdfMenu(workspace, surface, handlers), id => handlers.onDeletePdf(id),
      );
    } else if (kind === 'document') {
      fillDocumentMenu(
        libraryMenu, items, current?.id || '', workspace.project.id, workspace.project.name,
        () => reopenDocumentMenu(workspace, surface, handlers),
      );
    } else {
      items.forEach(asset => {
        const row = document.createElement('div');
        row.className = 'menu-row';
        const button = document.createElement('button');
        button.type = 'button';
        button.dataset.assetId = asset.id;
        button.className = current?.id === asset.id ? 'active' : '';
        button.textContent = '';
        const name = document.createElement('span');
        name.textContent = asset.name;
        button.append(name);
        appendEncryptedLock(button, asset.encrypted);
        const edit = document.createElement('button');
        edit.type = 'button';
        edit.className = 'menu-edit';
        edit.dataset.renameAsset = asset.id;
        const scoped = kind === 'sheet' || kind === 'diagram' || kind === 'project_plan' || kind === 'research' || kind === 'strategy';
        const editLabel = scoped ? '编辑' : '重命名';
        edit.title = editLabel;
        edit.setAttribute('aria-label', `${editLabel} ${asset.name}`);
        edit.innerHTML = '<i data-lucide="pencil"></i>';
        const copy = (kind === 'sheet' || kind === 'diagram' || kind === 'mindmap' || kind === 'project_plan' || kind === 'strategy')
          ? titleCopyButton(`${workspace.project.name}-${asset.name}`, `复制 ${LABELS[kind]}定位标题`)
          : null;
        if (scoped) {
          const scope = document.createElement('small');
          scope.className = 'asset-visibility';
          scope.textContent = asset.placement === 'user' ? '我可见' : '项目可见';
          button.append(scope);
          row.append(button, edit);
          if (copy) row.append(copy);
          if (kind === 'strategy' || kind === 'diagram') {
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'menu-edit menu-delete';
            remove.dataset.deleteAsset = asset.id;
            remove.title = '删除';
            remove.setAttribute('aria-label', `删除 ${asset.name}`);
            remove.innerHTML = '<i data-lucide="trash-2"></i>';
            row.append(remove);
          }
        } else {
          row.append(button, edit);
          if (copy) row.append(copy);
        }
        libraryMenu.append(row);
      });
    }
    const create = document.createElement('button');
    create.type = 'button';
    create.dataset.new = kind;
    create.className = 'menu-new';
    create.textContent = NEW_LABELS[kind];
    libraryMenu.append(create);
    libraryMenu.hidden = false;
    createIcons({ icons });
  };
  if (libraryGroupExpanded && libraryOpenKind) showLibraryKind(libraryOpenKind); else showLibraryRoot();
  // 资产菜单按按钮位置固定定位，侧栏一滚动就对不上了，直接收起。
  railGroups.onscroll = () => { if (libraryMenu && !libraryMenu.hidden) showLibraryRoot(); };
  /** 展开一个一级菜单并折叠其它的；传 null 全部折叠。 */
  const setOpenGroup = (next: RailGroup | null) => {
    if (openGroup === next) return;
    if (openGroup === 'library') {
      showLibraryRoot();
      hidePdfNameBubble();
    }
    openGroup = next;
    rail!.querySelectorAll<HTMLButtonElement>('[data-group-toggle]').forEach(toggle => {
      const group = toggle.dataset.groupToggle as RailGroup;
      const expanded = group === next;
      const groupItems = rail!.querySelector<HTMLElement>(`#${group}-group-items`);
      if (groupItems) groupItems.hidden = !expanded;
      toggle.closest('.asset-rail-group')?.classList.toggle('is-open', expanded);
      toggle.setAttribute('aria-expanded', String(expanded));
      toggle.title = `${expanded ? '折叠' : '展开'}${toggle.getAttribute('aria-label')}`;
      toggle.classList.toggle('is-current', groupCurrent[group] && !expanded);
    });
    saveOpenRailGroup(workspace.user.id, next);
  };
  rail.querySelectorAll<HTMLButtonElement>('[data-group-toggle]').forEach(toggle => {
    const group = toggle.dataset.groupToggle as RailGroup;
    toggle.onclick = event => {
      event.stopPropagation();
      closeMenus();
      // 在分析库、交易的页面里点资料库：展开资料库并回到项目视图。
      if (group === 'library' && activeEntry) {
        setOpenGroup('library');
        if (informationActive) handlers.onCloseInformation();
        else handlers.onClosePortfolio();
        return;
      }
      if (group !== 'library') {
        const entries = RAIL_GROUPS.find(item => item.id === group)!.entries.map(entry => entry.id);
        const target = lastRailEntry(workspace.user.id, group, entries, group === 'analysis' ? 'valuation' : 'portfolio');
        if (activeEntry !== target) {
          setOpenGroup(group);
          openEntry(target);
          return;
        }
      }
      setOpenGroup(openGroup === group ? null : group);
    };
    toggle.onkeydown = event => {
      if (event.key === 'ArrowRight') { event.preventDefault(); setOpenGroup(group); }
      else if (event.key === 'ArrowLeft') { event.preventDefault(); if (openGroup === group) setOpenGroup(null); }
    };
  });
  libraryMenu?.addEventListener('click', event => {
    const button = (event.target as Element).closest<HTMLButtonElement>('[data-asset-id], [data-new], [data-rename-asset], [data-delete-asset]');
    if (!button || !library) return;
    event.stopPropagation();
    const kind = library.dataset.kind as Kind | undefined;
    if (!kind) return;
    if (button.dataset.assetId) {
      closeMenus();
      handlers.onSelectAsset(kind, button.dataset.assetId);
      return;
    }
    if (button.dataset.new) {
      closeMenus();
      handlers.onNewAsset(kind);
      return;
    }
    if (button.dataset.renameAsset) {
      closeMenus();
      handlers.onRenameAsset(kind, button.dataset.renameAsset);
      return;
    }
    if (button.dataset.deleteAsset) {
      closeMenus();
      handlers.onDeleteAsset(kind, button.dataset.deleteAsset);
    }
  });
  rail.querySelectorAll<HTMLButtonElement>('[data-rail-kind]').forEach(button => {
    button.onclick = event => {
      event.stopPropagation();
      const kind = button.dataset.railKind as Kind;
      if (!libraryMenu) return;
      if (libraryOpenKind === kind && !libraryMenu.hidden) {
        showLibraryRoot();
        return;
      }
      showLibraryKind(kind);
      libraryMenu.style.top = `${button.getBoundingClientRect().top}px`;
    };
  });

  let draggedRecent: HTMLElement | null = null;
  let suppressRecentClick = false;
  const recent = left.querySelector<HTMLElement>('.recent-assets');
  if (recent) {
  const recentAssets = workspace.recentAssets.filter(asset => asset.kind !== 'strategy');
  recent.setAttribute('role', 'tablist');
  recentAssets.slice(0, 8).forEach(asset => {
    const selected = workspace.selected[surface]?.id === asset.id;
    const tab = document.createElement('div');
    tab.className = `recent-tab${selected ? ' is-active' : ''}`;
    tab.draggable = true;
    tab.dataset.recentAsset = asset.id;
    tab.title = `${asset.project_name} - ${asset.name}${asset.encrypted ? '（已加密）' : ''}`;
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-selected', String(selected));
    const open = document.createElement('button');
    open.type = 'button';
    open.className = 'recent-tab-open';
    open.dataset.recentOpen = asset.id;
    open.innerHTML = `<i data-lucide="${kindIcon(asset.kind as Kind)}"></i><span></span>`;
    open.querySelector('span')!.textContent = asset.name;
    appendEncryptedLock(open, asset.encrypted);
    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'recent-tab-close';
    close.dataset.closeRecent = asset.id;
    close.title = '关闭';
    close.setAttribute('aria-label', `关闭 ${asset.name}`);
    close.innerHTML = '<i data-lucide="x"></i>';
    tab.append(open, close);
    recent.append(tab);
  });
  recent.addEventListener('dragstart', event => {
    const origin = event.target as Element;
    if (origin.closest('[data-close-recent]')) {
      event.preventDefault();
      return;
    }
    const tab = origin.closest<HTMLElement>('[data-recent-asset]');
    if (!tab) return;
    draggedRecent = tab;
    tab.classList.add('is-dragging');
    event.dataTransfer?.setData('text/plain', tab.dataset.recentAsset || '');
    if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move';
  });
  recent.addEventListener('dragover', event => {
    if (!draggedRecent) return;
    event.preventDefault();
    const target = (event.target as Element).closest<HTMLElement>('[data-recent-asset]');
    if (!target || target === draggedRecent) return;
    const midpoint = target.getBoundingClientRect().left + target.offsetWidth / 2;
    recent.insertBefore(draggedRecent, event.clientX < midpoint ? target : target.nextSibling);
  });
  recent.addEventListener('drop', event => {
    if (!draggedRecent) return;
    event.preventDefault();
    const ids = Array.from(recent.querySelectorAll<HTMLElement>('[data-recent-asset]'))
      .map(tab => tab.dataset.recentAsset || '')
      .filter(Boolean);
    handlers.onReorderRecentAssets(ids);
  });
  recent.addEventListener('dragend', () => {
    draggedRecent?.classList.remove('is-dragging');
    draggedRecent = null;
    suppressRecentClick = true;
    window.setTimeout(() => { suppressRecentClick = false; }, 160);
  });
  }
  right.innerHTML = shell === 'analysis' ? '' : '<span class="nav-divider" aria-hidden="true"></span><div class="tool-group"><button type="button" id="open-calc" title="计算器" aria-label="计算器"><i data-lucide="calculator"></i></button><button type="button" id="open-calendar" title="日历" aria-label="日历" aria-selected="' + (surface === 'calendar') + '"><i data-lucide="calendar-days"></i></button><button type="button" id="open-todos" title="待办事项" aria-label="待办事项"><i data-lucide="list-todo"></i></button><button type="button" id="open-notebook" title="笔记本" aria-label="笔记本"><i data-lucide="notebook-pen"></i></button></div>';
  right.querySelector<HTMLButtonElement>('#open-todos')?.addEventListener('click', event => {
    event.stopPropagation();
    closeMenus();
    handlers.onOpenTodos();
  });
  right.querySelector<HTMLButtonElement>('#open-notebook')?.addEventListener('click', event => {
    event.stopPropagation();
    closeMenus();
    handlers.onOpenNotebook();
  });
  right.querySelector<HTMLButtonElement>('#open-calendar')?.addEventListener('click', event => {
    event.stopPropagation();
    closeMenus();
    handlers.onSurface('calendar');
  });
  if (bookActive && portfolio) {
    renderPortfolioNav(left, portfolio, handlers);
  } else if (informationActive && information) {
    renderInformationNav(left, information, handlers);
  } else if (moduleActive && modules) {
    if (moduleActive === 'valuation') renderValuationNav(left, modules, handlers);
  } else {
  left.querySelector<HTMLElement>('#project-current span')!.textContent = workspace.project.name;
  const projectMenu = left.querySelector<HTMLElement>('.project-tab .menu')!;
  fillProjectMenu(projectMenu, workspace, handlers);
  }
  createIcons({ icons });
  // 图标渲染后高度才定，这时再恢复滚动位置；切换了入口才把它滚进视野，平时不打扰用户的滚动。
  railGroups.scrollTop = railScroll;
  const railCurrent = activeEntry ?? surface;
  if (railCurrent !== lastRailCurrent) {
    lastRailCurrent = railCurrent;
    railGroups.querySelector<HTMLElement>('[aria-current="page"]')?.scrollIntoView?.({ block: 'nearest' });
  }

  document.querySelectorAll<HTMLButtonElement>('header [data-tab]').forEach(button => {
    button.onclick = () => handlers.onSurface(button.dataset.tab as Kind);
  });
  document.querySelectorAll<HTMLButtonElement>('[data-caret]').forEach(button => {
    button.onclick = e => {
      e.stopPropagation();
      const menu = button.parentElement!.querySelector<HTMLElement>('.menu')!;
      const open = menu.hidden;
      closeMenus();
      menu.hidden = !open;
      button.setAttribute('aria-expanded', String(open));
    };
  });
  document.querySelectorAll<HTMLButtonElement>('header [data-asset-id]').forEach(button => {
    button.onclick = () => {
      const kind = button.closest<HTMLElement>('[data-kind]')?.dataset.kind as Kind | undefined;
      if (!kind) return;
      closeMenus();
      handlers.onSelectAsset(kind, button.dataset.assetId!);
    };
  });
  document.querySelectorAll<HTMLButtonElement>('header [data-recent-open]').forEach(button => {
    button.onclick = () => {
      if (suppressRecentClick) return;
      closeMenus();
      handlers.onSelectRecentAsset(button.dataset.recentOpen!);
    };
  });
  document.querySelectorAll<HTMLButtonElement>('header [data-close-recent]').forEach(button => {
    button.onclick = event => {
      event.stopPropagation();
      if (suppressRecentClick) return;
      closeMenus();
      handlers.onCloseRecentAsset(button.dataset.closeRecent!);
    };
  });
  document.querySelectorAll<HTMLButtonElement>('header [data-new]').forEach(button => {
    button.onclick = () => { closeMenus(); handlers.onNewAsset(button.dataset.new as Kind); };
  });
  document.querySelectorAll<HTMLButtonElement>('header [data-rename-asset]').forEach(button => {
    button.onclick = e => {
      e.stopPropagation();
      const kind = button.closest<HTMLElement>('[data-kind]')?.dataset.kind as Kind | undefined;
      if (!kind) return;
      closeMenus();
      handlers.onRenameAsset(kind, button.dataset.renameAsset!);
    };
  });
  document.querySelectorAll<HTMLButtonElement>('header [data-delete-asset]').forEach(button => {
    button.onclick = e => {
      e.stopPropagation();
      const kind = button.closest<HTMLElement>('[data-kind]')?.dataset.kind as Kind | undefined;
      if (!kind) return;
      closeMenus();
      handlers.onDeleteAsset(kind, button.dataset.deleteAsset!);
    };
  });
  left.querySelectorAll<HTMLButtonElement>('[data-project-id]').forEach(button => {
    button.onclick = () => { closeMenus(); handlers.onSelectProject(button.dataset.projectId!); };
  });
  left.querySelectorAll<HTMLButtonElement>('[data-rename-project]').forEach(button => {
    button.onclick = e => {
      e.stopPropagation();
      closeMenus();
      handlers.onRenameProject(button.dataset.renameProject!);
    };
  });
  right.querySelector<HTMLButtonElement>('#open-calc')?.addEventListener('click', () => { closeMenus(); handlers.onOpenCalc(); });
  const projectCurrent = left.querySelector<HTMLButtonElement>('#project-current');
  if (projectCurrent) {
    projectCurrent.onclick = e => {
      e.stopPropagation();
      const button = e.currentTarget as HTMLButtonElement;
      const menu = left.querySelector<HTMLElement>('.project-tab .menu')!;
      const open = menu.hidden;
      closeMenus();
      menu.hidden = !open;
      button.setAttribute('aria-expanded', String(open));
    };
    left.querySelector<HTMLButtonElement>('#new-project')!.onclick = () => { closeMenus(); handlers.onNewProject(); };
  }
  const settings = rail.querySelector<HTMLButtonElement>('#settings-btn')!;
  settings.onclick = e => {
    e.stopPropagation();
    closeMenus();
    void openSettingsDialog(workspace.user.email, handlers.onLogout, handlers.onLogin, shell);
  };
}

/** 持仓模式下的顶部导航：投资组合下拉（新建/重命名/删除）+ 两个功能链接。 */
function renderPortfolioNav(left: HTMLElement, state: PortfolioNavState, handlers: NavHandlers) {
  const noun = state.noun || '投资组合';
  const isAll = state.aggregate !== false && state.currentId === ALL_PORTFOLIOS_ID && state.items.length > 0;
  const current = isAll ? { id: ALL_PORTFOLIOS_ID, name: ALL_PORTFOLIOS_NAME } : (state.items.find(item => item.id === state.currentId) ?? null);
  const trigger = left.querySelector<HTMLButtonElement>('#portfolio-current')!;
  trigger.querySelector('span')!.textContent = current ? current.name : (state.items.length ? `选择${noun}` : `新建${noun}`);
  trigger.classList.toggle('is-aggregate', isAll);
  trigger.querySelector('i[data-lucide]')?.setAttribute('data-lucide', isAll ? 'layers' : (state.aggregate === false ? 'flask-conical' : 'briefcase-business'));
  const menu = left.querySelector<HTMLElement>('.portfolio-tab .menu')!;
  state.items.forEach(item => {
    const row = document.createElement('div');
    row.className = 'menu-row';
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.portfolioId = String(item.id);
    button.className = item.id === state.currentId ? 'active' : '';
    button.textContent = item.name;
    button.addEventListener('click', () => { closeMenus(); handlers.onSelectPortfolio(item.id); });
    const edit = document.createElement('button');
    edit.type = 'button';
    edit.className = 'menu-edit';
    edit.title = '重命名';
    edit.setAttribute('aria-label', `重命名 ${item.name}`);
    edit.innerHTML = '<i data-lucide="pencil"></i>';
    edit.addEventListener('click', e => { e.stopPropagation(); closeMenus(); handlers.onRenamePortfolio(item.id); });
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'menu-edit menu-delete';
    remove.title = '删除';
    remove.setAttribute('aria-label', `删除 ${item.name}`);
    remove.innerHTML = '<i data-lucide="trash-2"></i>';
    remove.addEventListener('click', e => { e.stopPropagation(); closeMenus(); handlers.onDeletePortfolio(item.id); });
    row.append(button, edit, remove);
    menu.append(row);
  });
  if (state.aggregate !== false && state.items.length) {
    const all = document.createElement('button');
    all.type = 'button';
    all.className = `menu-aggregate${isAll ? ' active' : ''}`;
    all.dataset.portfolioId = String(ALL_PORTFOLIOS_ID);
    all.title = '所有组合的持仓合并后的市值与收益统计';
    all.innerHTML = '<i data-lucide="layers"></i><span></span>';
    all.querySelector('span')!.textContent = ALL_PORTFOLIOS_NAME;
    all.addEventListener('click', () => { closeMenus(); handlers.onSelectPortfolio(ALL_PORTFOLIOS_ID); });
    menu.append(all);
  }
  const add = document.createElement('button');
  add.type = 'button';
  add.className = 'menu-new';
  add.textContent = `新建${noun}`;
  add.addEventListener('click', () => { closeMenus(); handlers.onNewPortfolio(); });
  menu.append(add);
  trigger.onclick = e => {
    e.stopPropagation();
    const open = menu.hidden;
    closeMenus();
    menu.hidden = !open;
    trigger.setAttribute('aria-expanded', String(open));
  };

  const views = left.querySelector<HTMLElement>('.portfolio-views')!;
  const viewItems = state.backtest
    ? [...PORTFOLIO_VIEWS, { id: 'backtest' as const, label: '净值和收益回测', icon: 'history' }]
    : PORTFOLIO_VIEWS;
  viewItems.forEach(item => {
    const link = document.createElement('button');
    link.type = 'button';
    link.className = 'portfolio-view-link recent-link';
    link.setAttribute('role', 'tab');
    link.setAttribute('aria-selected', String(state.view === item.id));
    link.disabled = !current;
    link.innerHTML = `<i data-lucide="${item.icon}"></i><span></span>`;
    link.querySelector('span')!.textContent = item.label;
    link.addEventListener('click', () => { closeMenus(); handlers.onPortfolioView(item.id); });
    views.append(link);
  });
}

const INFORMATION_VIEWS: Array<{ id: InformationNavView; label: string; icon: string }> = [
  { id: 'today', label: '今日资讯', icon: 'sunrise' },
  { id: 'review', label: '深入点评', icon: 'scan-search' },
];

function renderInformationNav(left: HTMLElement, state: InformationNavState, handlers: NavHandlers) {
  const current = state.items.find(item => item.id === state.currentId) ?? null;
  const trigger = left.querySelector<HTMLButtonElement>('#information-current')!;
  trigger.querySelector('span')!.textContent = current ? current.name : (state.items.length ? '选择资讯组' : '新建资讯组');
  const menu = left.querySelector<HTMLElement>('.information-tab .menu')!;
  state.items.forEach(item => {
    const row = document.createElement('div');
    row.className = 'menu-row';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = item.id === state.currentId ? 'active' : '';
    button.textContent = item.name;
    button.addEventListener('click', () => { closeMenus(); handlers.onSelectInformation(item.id); });
    row.append(button);
    if (item.kind !== 'favorites') {
      const edit = document.createElement('button');
      edit.type = 'button';
      edit.className = 'menu-edit';
      edit.title = '编辑';
      edit.setAttribute('aria-label', `编辑 ${item.name}`);
      edit.innerHTML = '<i data-lucide="pencil"></i>';
      edit.addEventListener('click', e => { e.stopPropagation(); closeMenus(); handlers.onRenameInformation(item.id); });
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'menu-edit menu-delete';
      remove.title = '删除';
      remove.setAttribute('aria-label', `删除 ${item.name}`);
      remove.innerHTML = '<i data-lucide="trash-2"></i>';
      remove.addEventListener('click', e => { e.stopPropagation(); closeMenus(); handlers.onDeleteInformation(item.id); });
      row.append(edit, remove);
    }
    menu.append(row);
  });
  const add = document.createElement('button');
  add.type = 'button';
  add.className = 'menu-new';
  add.textContent = '新建资讯组';
  add.addEventListener('click', () => { closeMenus(); handlers.onNewInformation(); });
  menu.append(add);
  trigger.onclick = e => {
    e.stopPropagation();
    const open = menu.hidden;
    closeMenus();
    menu.hidden = !open;
    trigger.setAttribute('aria-expanded', String(open));
  };

  const views = left.querySelector<HTMLElement>('.information-views')!;
  INFORMATION_VIEWS.forEach(item => {
    const link = document.createElement('button');
    link.type = 'button';
    link.className = 'portfolio-view-link recent-link';
    link.setAttribute('role', 'tab');
    link.setAttribute('aria-selected', String(state.view === item.id));
    link.disabled = !current;
    link.innerHTML = `<i data-lucide="${item.icon}"></i><span></span>`;
    link.querySelector('span')!.textContent = item.label;
    link.addEventListener('click', () => { closeMenus(); handlers.onInformationView(item.id); });
    views.append(link);
  });
}

const VALUATION_VIEWS: Array<{ id: ValuationNavView; label: string; icon: string }> = [
  { id: 'analyses', label: '指标分析', icon: 'chart-column' },
  { id: 'operations', label: '经营预测', icon: 'chart-no-axes-combined' },
  { id: 'favorites', label: '分析收藏夹', icon: 'bookmark' },
];

function renderValuationNav(left: HTMLElement, state: ModuleNavState, handlers: NavHandlers) {
  const views = left.querySelector<HTMLElement>('.valuation-views')!;
  VALUATION_VIEWS.forEach(item => {
    const link = document.createElement('button');
    link.type = 'button';
    link.className = 'portfolio-view-link recent-link';
    link.setAttribute('role', 'tab');
    link.setAttribute('aria-selected', String(state.valuationView === item.id));
    link.innerHTML = `<i data-lucide="${item.icon}"></i><span></span>`;
    link.querySelector('span')!.textContent = item.label;
    link.addEventListener('click', () => { closeMenus(); handlers.onValuationView(item.id); });
    views.append(link);
  });
}
