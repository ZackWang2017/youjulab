import { createIcons, icons } from '../../office-copilot-web/node_modules/lucide';
import '../../office-copilot-web/src/style.css';
import {
  PLACEHOLDER_LABELS, askConfirm, askText, renderAuth, renderChrome, renderNav,
  type InformationNavState, type InformationNavView, type PlaceholderEntry,
  type PortfolioNavState, type PortfolioNavView, type ValuationNavView,
} from '../../office-copilot-web/src/workspace/nav';
import { mountPortfolio, type PortfolioController } from '../../office-copilot-web/src/portfolio';
import { ALL_PORTFOLIOS_ID, portfolioApi, type PortfolioKind } from '../../office-copilot-web/src/portfolio/api';
import { mountInformation, type InformationController } from '../../office-copilot-web/src/information';
import { informationApi } from '../../office-copilot-web/src/information/api';
import { closeInformationDialogs, openGroupDialog } from '../../office-copilot-web/src/information/dialogs';
import { mountValuation, type ValuationController } from '../../office-copilot-web/src/valuation';
import { valuationApi } from '../../office-copilot-web/src/valuation/api';
import { closeValuationDialogs } from '../../office-copilot-web/src/valuation/dialogs';
import {
  RemoteAuthError, RemoteDownError, remoteBase, remoteEmail, remoteHealthy, remoteLogin, remoteRegister,
  remoteToken, setRemoteBase, setRemoteEmail, setRemoteToken,
} from '../../office-copilot-web/src/remote/client';
import { logout, type Kind, type Workspace } from '../../office-copilot-web/src/workspace/session';

type AnalysisView = 'portfolio' | 'paper' | 'information' | 'valuation' | 'placeholder';

const root = document.querySelector<HTMLElement>('#app')!;
const $ = <T extends HTMLElement>(selector: string) => document.querySelector<T>(selector)!;

let view: AnalysisView = 'valuation';
let portfolioController: PortfolioController | null = null;
const portfolioNav: PortfolioNavState = { active: false, items: [], currentId: null, view: 'holdings', aggregate: true, noun: '投资组合' };
let paperController: PortfolioController | null = null;
const paperNav: PortfolioNavState = { active: false, items: [], currentId: null, view: 'holdings', aggregate: false, noun: '模拟组合', backtest: true };
let informationController: InformationController | null = null;
const informationNav: InformationNavState = { active: false, items: [], currentId: null, view: 'today' };
let valuationController: ValuationController | null = null;
let valuationView: ValuationNavView = 'analyses';
let placeholderEntry: PlaceholderEntry | null = null;
let workspace: Workspace | null = null;

function saved(key: string) {
  return localStorage.getItem(key) || '';
}
function persist(key: string, value: unknown) {
  if (value === null || value === undefined || value === '') localStorage.removeItem(key);
  else localStorage.setItem(key, String(value));
}
function fail(error: unknown) {
  const message = error instanceof Error ? error.message : String(error);
  const footer = document.querySelector<HTMLElement>('#footer-surface');
  if (footer) footer.textContent = message;
  else window.alert(message);
}

function stubWorkspace(email: string, id: string): Workspace {
  const kinds: Kind[] = ['sheet', 'document', 'pdf', 'strategy', 'mindmap', 'research', 'diagram', 'project_plan', 'calendar'];
  const assets = Object.fromEntries(kinds.map(kind => [kind, []])) as unknown as Workspace['assets'];
  const selected = Object.fromEntries(kinds.map(kind => [kind, null])) as unknown as Workspace['selected'];
  const last = Object.fromEntries(kinds.map(kind => [kind, null])) as unknown as Workspace['user']['last_assets'];
  return {
    user: { id, email, last_project_id: null, last_assets: last },
    projects: [],
    project: { id: 'analysis', name: '分析', created_at: '', updated_at: '' },
    assets,
    selected,
    calc: null,
    notebook: null,
    recentAssets: [],
  };
}

function paintFooter() {
  const email = remoteEmail();
  const user = document.querySelector<HTMLElement>('#footer-user');
  const surface = document.querySelector<HTMLElement>('#footer-surface');
  if (user) user.textContent = email;
  if (!surface) return;
  if (view === 'portfolio') {
    const name = portfolioNav.items.find(item => item.id === portfolioNav.currentId)?.name;
    surface.textContent = name ? `持仓 · ${name}` : '持仓管理';
  } else if (view === 'paper') {
    const name = paperNav.items.find(item => item.id === paperNav.currentId)?.name;
    surface.textContent = name ? `模拟仓 · ${name}` : '模拟仓';
  } else if (view === 'information') {
    const name = informationNav.items.find(item => item.id === informationNav.currentId)?.name;
    surface.textContent = name ? `资讯 · ${name}` : '资讯';
  } else if (view === 'valuation') {
    surface.textContent = `公司 · ${{ analyses: '指标分析', operations: '经营预测', favorites: '分析收藏夹' }[valuationView]}`;
  } else if (placeholderEntry) {
    const label = PLACEHOLDER_LABELS[placeholderEntry];
    surface.textContent = `${label.group} · ${label.name}`;
  }
}

function paintNav() {
  if (!workspace) return;
  const owner = workspace;
  renderNav(workspace, 'sheet', {
    onSurface: () => {},
    onSelectAsset: () => {},
    onSelectRecentAsset: () => {},
    onCloseRecentAsset: () => {},
    onReorderRecentAssets: () => {},
    onNewAsset: () => {},
    onRenameAsset: () => {},
    onDeletePdf: async () => false,
    onDeleteAsset: () => {},
    onSelectProject: () => {},
    onNewProject: () => {},
    onRenameProject: () => {},
    onLogout: () => {
      setRemoteToken(null);
      logout();
      void boot();
    },
    onLogin: () => { void boot(); },
    onOpenCalc: () => {},
    onOpenTodos: () => {},
    onOpenNotebook: () => {},
    onOpenPortfolio: () => { void run(() => enterPortfolio()); },
    onOpenPaper: () => { void run(() => enterPaper()); },
    onClosePortfolio: () => {},
    onSelectPortfolio: id => { void run(() => showBook(id, bookNav().view)); },
    onPortfolioView: next => { void run(() => showBook(bookNav().currentId, next)); },
    onNewPortfolio: () => { void run(async () => {
      const paper = view === 'paper';
      const noun = paper ? '模拟组合' : '投资组合';
      const name = await askText(`新建${noun}`, paper ? '组合名称，如：策略验证、网格试验' : '组合名称，如：A股核心、港股打新');
      if (!name) return;
      const created = await portfolioApi.create(name, bookKind());
      bookNav().items = await portfolioApi.list(bookKind());
      await showBook(created.id, 'holdings');
    }); },
    onRenamePortfolio: id => { void run(async () => {
      const nav = bookNav();
      const item = nav.items.find(item => item.id === id);
      if (!item) return;
      const name = await askText(`重命名${nav.noun}`, '组合名称', item.name);
      if (!name || name === item.name) return;
      await portfolioApi.rename(id, name);
      nav.items = await portfolioApi.list(bookKind());
      paintNav();
      paintFooter();
    }); },
    onDeletePortfolio: id => { void run(async () => {
      const nav = bookNav();
      const item = nav.items.find(item => item.id === id);
      if (!item) return;
      if (!await askConfirm(`删除${nav.noun}「${item.name}」？其下所有持仓、流水与净值记录都会一并删除。`)) return;
      await portfolioApi.remove(id);
      nav.items = await portfolioApi.list(bookKind());
      const next = nav.currentId === id || !nav.items.length ? (nav.items[0]?.id ?? null) : nav.currentId;
      await showBook(next, nav.view);
    }); },
    onOpenInformation: () => { void run(() => enterInformation()); },
    onCloseInformation: () => {},
    onSelectInformation: id => { void run(() => showInformation(id, informationNav.view)); },
    onInformationView: next => { void run(() => showInformation(informationNav.currentId, next)); },
    onNewInformation: () => { void run(async () => {
      const created = await openGroupDialog();
      if (!created || workspace !== owner) return;
      informationNav.items = await informationApi.list();
      await showInformation(created.id, 'today');
    }); },
    onRenameInformation: id => { void run(async () => {
      const groups = await informationApi.list();
      const full = groups.find(group => group.id === id);
      if (!full || !await openGroupDialog(full) || workspace !== owner) return;
      informationNav.items = await informationApi.list();
      paintNav();
      paintFooter();
      await informationController?.refresh();
    }); },
    onDeleteInformation: id => { void run(async () => {
      const item = informationNav.items.find(group => group.id === id);
      if (!item || !await askConfirm(`删除资讯组「${item.name}」？该组下未收藏的资讯会一并删除。`)) return;
      await informationApi.remove(id);
      informationNav.items = await informationApi.list();
      const next = informationNav.currentId === id ? (informationNav.items[0]?.id ?? null) : informationNav.currentId;
      await showInformation(next, informationNav.view);
    }); },
    onOpenValuation: () => { void run(() => enterValuation()); },
    onValuationView: next => { void run(() => showValuation(next)); },
    onOpenPlaceholder: entry => { showPlaceholder(entry); },
  }, { ...(view === 'paper' ? paperNav : portfolioNav), active: view === 'portfolio' || view === 'paper' }, { ...informationNav, active: view === 'information' }, {
    active: view === 'valuation' ? 'valuation' : view === 'placeholder' ? placeholderEntry : null,
    valuationView,
  }, 'analysis');
}

async function run(task: () => Promise<void> | void) {
  try { await task(); } catch (error) { fail(error); }
}

function bookNav() {
  return view === 'paper' ? paperNav : portfolioNav;
}
function bookKind(): PortfolioKind {
  return view === 'paper' ? 'paper' : 'holding';
}
function showBook(id: number | null, next: PortfolioNavView) {
  return view === 'paper' ? showPaper(id, next) : showPortfolio(id, next);
}

function showSurface(id: string) {
  document.querySelectorAll<HTMLElement>('.surface').forEach(el => { el.hidden = el.id !== id; });
}

async function enterPortfolio() {
  const items = await portfolioApi.list();
  portfolioNav.items = items;
  view = 'portfolio';
  persist('analysis-view', 'portfolio');
  showSurface('portfolio');
  if (!portfolioController) portfolioController = mountPortfolio($('#portfolio'), fail);
  const remembered = Number(saved('analysis-portfolio-id'));
  const valid = (id: number | null) => id !== null && items.length > 0 && (id === ALL_PORTFOLIOS_ID || items.some(item => item.id === id));
  const currentId = valid(portfolioNav.currentId) ? portfolioNav.currentId : valid(remembered) ? remembered : (items[0]?.id ?? null);
  const stored = saved('analysis-portfolio-view');
  await showPortfolio(currentId, stored === 'stats' ? 'stats' : 'holdings');
}

async function showPortfolio(id: number | null, next: PortfolioNavView) {
  portfolioNav.currentId = id;
  portfolioNav.view = next;
  persist('analysis-portfolio-id', id);
  persist('analysis-portfolio-view', next);
  paintNav();
  paintFooter();
  await portfolioController?.show(id, next);
}

async function enterPaper() {
  const items = await portfolioApi.list('paper');
  paperNav.items = items;
  view = 'paper';
  persist('analysis-view', 'paper');
  showSurface('paper');
  if (!paperController) paperController = mountPortfolio($('#paper'), fail, { aggregate: false, noun: '模拟组合', batchOpen: true, backtest: true });
  const remembered = Number(saved('analysis-paper-id'));
  const valid = (id: number | null) => id !== null && items.some(item => item.id === id);
  const currentId = valid(paperNav.currentId) ? paperNav.currentId : valid(remembered) ? remembered : (items[0]?.id ?? null);
  const stored = saved('analysis-paper-view');
  await showPaper(currentId, stored === 'stats' || stored === 'backtest' ? stored : 'holdings');
}

async function showPaper(id: number | null, next: PortfolioNavView) {
  paperNav.currentId = id;
  paperNav.view = next;
  persist('analysis-paper-id', id);
  persist('analysis-paper-view', next);
  paintNav();
  paintFooter();
  await paperController?.show(id, next);
}

async function enterInformation() {
  const owner = workspace;
  const items = await informationApi.list();
  if (workspace !== owner) return;
  informationNav.items = items;
  if (!informationController) {
    informationController = mountInformation($('#information'), fail, {
      onOpenFavorites: () => {
        const favorites = informationNav.items.find(item => item.kind === 'favorites');
        if (favorites) void run(() => showInformation(favorites.id, 'today'));
      },
    });
  }
  const remembered = Number(saved('analysis-information-id'));
  const valid = (id: number | null) => id !== null && items.some(item => item.id === id);
  const currentId = valid(informationNav.currentId) ? informationNav.currentId : valid(remembered) ? remembered : (items[0]?.id ?? null);
  await showInformation(currentId, saved('analysis-information-view') === 'review' ? 'review' : 'today');
}

async function showInformation(id: number | null, next: InformationNavView) {
  if (id !== null && !informationNav.items.some(group => group.id === id)) return;
  view = 'information';
  persist('analysis-view', 'information');
  showSurface('information');
  informationNav.currentId = id;
  informationNav.view = next;
  persist('analysis-information-id', id);
  persist('analysis-information-view', next);
  paintNav();
  paintFooter();
  await informationController?.show(id, next);
}

async function enterValuation() {
  try {
    await valuationApi.list();
  } catch (error) {
    if (error instanceof RemoteAuthError) {
      setRemoteToken(null);
      await boot();
      return;
    }
    if (error instanceof Error && error.message === 'HTTP 404') throw new Error('远程服务还没有价投接口，请重启 mcp-server 后再试。');
    throw error;
  }
  if (!valuationController) valuationController = mountValuation($('#valuation'), fail);
  const last = saved('analysis-valuation-view');
  await showValuation(last === 'favorites' || last === 'operations' ? last : 'analyses');
}

async function showValuation(next: ValuationNavView) {
  view = 'valuation';
  placeholderEntry = null;
  valuationView = next;
  persist('analysis-view', 'valuation');
  persist('analysis-valuation-view', next);
  showSurface('valuation');
  paintNav();
  paintFooter();
  await valuationController?.show(next);
}

function showPlaceholder(entry: PlaceholderEntry) {
  view = 'placeholder';
  placeholderEntry = entry;
  const label = PLACEHOLDER_LABELS[entry];
  const section = $('#placeholder');
  section.innerHTML = `<div class="placeholder-state"><i data-lucide="${label.icon}"></i><h1>${label.name}</h1><p>位置已预留，功能尚未开放。</p></div>`;
  showSurface('placeholder');
  paintNav();
  paintFooter();
  createIcons({ icons });
}

function bindAuth() {
  const form = $<HTMLFormElement>('#auth');
  const error = form.querySelector<HTMLElement>('#auth-error')!;
  const email = form.querySelector<HTMLInputElement>('#auth-email')!;
  const password = form.querySelector<HTMLInputElement>('#auth-password')!;
  const loginBtn = form.querySelector<HTMLButtonElement>('#auth-login')!;
  const registerBtn = form.querySelector<HTMLButtonElement>('#auth-register')!;
  form.querySelector<HTMLElement>('.auth-auto-login')?.remove();
  const showError = (message: string) => { error.hidden = false; error.textContent = message; };
  const remembered = remoteEmail();
  if (remembered) email.value = remembered;
  document.querySelector<HTMLButtonElement>('#auth-local-settings')!.onclick = () => {
    const overlay = document.createElement('div');
    overlay.className = 'dialog-overlay';
    overlay.innerHTML = `<form class="name-dialog">
      <h2>远程服务地址</h2>
      <input id="analysis-remote" spellcheck="false" placeholder="http://192.168.0.5:8000">
      <p class="auth-local-note">桌面端和这个网页各自登录，账号都在这台服务上。</p>
      <div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary" type="submit">保存</button></div>
    </form>`;
    const input = overlay.querySelector<HTMLInputElement>('#analysis-remote')!;
    input.value = remoteBase();
    const close = () => overlay.remove();
    overlay.querySelector('[data-cancel]')!.addEventListener('click', close);
    overlay.addEventListener('click', event => { if (event.target === overlay) close(); });
    overlay.querySelector('form')!.addEventListener('submit', event => {
      event.preventDefault();
      setRemoteBase(input.value.trim());
      close();
    });
    document.body.append(overlay);
    input.focus();
  };
  const submit = async (mode: 'login' | 'register') => {
    error.hidden = true;
    const body = { email: email.value.trim(), password: password.value };
    if (!body.email || body.password.length < 6) {
      showError('请填写邮箱和至少 6 位密码。');
      return;
    }
    loginBtn.disabled = true;
    registerBtn.disabled = true;
    try {
      if (!(await remoteHealthy())) throw new RemoteDownError('认证服务不可用，请检查网络或登录页设置里的服务地址。');
      const session = mode === 'register' ? await remoteRegister(body) : await remoteLogin(body);
      setRemoteEmail(body.email);
      workspace = stubWorkspace(body.email, session.user.id);
      await enterShell();
    } catch (reason) {
      showError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      loginBtn.disabled = false;
      registerBtn.disabled = false;
    }
  };
  form.addEventListener('submit', event => { event.preventDefault(); void submit('login'); });
  registerBtn.addEventListener('click', () => { void submit('register'); });
}

async function enterShell() {
  renderChrome(root, 'analysis');
  createIcons({ icons });
  const last = saved('analysis-view');
  if (last === 'portfolio') await enterPortfolio();
  else if (last === 'paper') await enterPaper();
  else if (last === 'information') await enterInformation();
  else if (last === 'placeholder') await enterValuation();
  else await enterValuation();
}

async function boot() {
  informationController?.destroy();
  closeInformationDialogs();
  informationController = null;
  paperController?.destroy();
  paperController = null;
  portfolioController?.destroy();
  portfolioController = null;
  valuationController?.destroy();
  closeValuationDialogs();
  valuationController = null;
  if (!remoteToken()) {
    workspace = null;
    renderAuth(root);
    createIcons({ icons });
    bindAuth();
    return;
  }
  workspace = stubWorkspace(remoteEmail() || '已登录', 'remote');
  await enterShell();
}

void boot().catch(fail);
