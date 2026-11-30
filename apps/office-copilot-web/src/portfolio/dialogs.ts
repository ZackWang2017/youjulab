import { createIcons, icons } from 'lucide';
import {
  portfolioApi, type BuyBody, type FxRates, type Holding, type HoldingAction, type ScheduledTask, type SecurityHit, type Transaction, type TransactionBody,
} from './api';
import { formatRatio, rateToCny, ratioFromShares, ratiosCloseToOne, sharesFromRatio } from './batch';
import { bookedOccurredAt, formatDateTime, formatMoney, formatMoneyWithCurrency, formatShares, localDateInputValue, toNumber } from './format';

const esc = (value: string) => value.replace(/[&<>'"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]!));

const CASH_CURRENCIES = ['CNY', 'HKD', 'USD'] as const;
const CASH_OPTIONS = [
  { ticker_code: 'CNY.CASH', name: '人民币现金 (CNY)' },
  { ticker_code: 'HKD.CASH', name: '港元现金 (HKD)' },
  { ticker_code: 'USD.CASH', name: '美元现金 (USD)' },
];

/** 1 单位报价币种 ≈ 多少结算币种（经人民币交叉）。 */
function crossRate(fx: FxRates | undefined, quote: string, settle: string): number | null {
  if (quote === settle) return 1;
  if (!fx) return null;
  const toCny = (ccy: string) => {
    if (ccy === 'CNY') return 1;
    if (ccy === 'USD') return toNumber(fx.usd_cny);
    if (ccy === 'HKD') return toNumber(fx.hkd_cny);
    return null;
  };
  const q = toCny(quote);
  const s = toCny(settle);
  if (q == null || s == null || s === 0) return null;
  return q / s;
}

function settleCurrencyOptions(
  cashBalances: Record<string, number>,
  preferred: string,
  options: { allowEmpty?: boolean } = {},
): string[] {
  const owned = CASH_CURRENCIES.filter(ccy => cashBalances[ccy] !== undefined);
  const list = options.allowEmpty ? [...CASH_CURRENCIES] : (owned.length ? owned : [...CASH_CURRENCIES]);
  return list.includes(preferred as typeof CASH_CURRENCIES[number])
    ? [preferred, ...list.filter(c => c !== preferred)]
    : list;
}

function settlePanelHtml(direction: 'out' | 'in'): string {
  return `<div class="portfolio-settle" data-settle-wrap hidden>
      <label class="portfolio-check"><input data-settle type="checkbox"><span>${direction === 'out' ? '用组合现金结算' : '卖出所得转入组合现金'}</span></label>
      <div class="portfolio-grid-2" data-settle-fields hidden>
        <label><span>结算币种</span><select data-settle-currency></select></label>
        <label><span>账户余额</span><div class="portfolio-settle-balance" data-settle-balance>—</div></label>
      </div>
      <p class="portfolio-hint" data-settle-fx hidden></p>
    </div>`;
}

function bindSettlePanel(
  root: HTMLElement,
  opts: {
    cashBalances: Record<string, number>;
    fx?: FxRates;
    quoteCurrency: () => string;
    quoteAmount: () => number | null;
    direction: 'out' | 'in';
    /** 买入侧仅展示已有现金账户；卖出侧允许选任意币种并自动建账 */
    allowCreate?: boolean;
  },
) {
  const wrap = root.querySelector<HTMLElement>('[data-settle-wrap]')!;
  const settle = root.querySelector<HTMLInputElement>('[data-settle]')!;
  const fields = root.querySelector<HTMLElement>('[data-settle-fields]')!;
  const select = root.querySelector<HTMLSelectElement>('[data-settle-currency]')!;
  const balanceEl = root.querySelector<HTMLElement>('[data-settle-balance]')!;
  const fxEl = root.querySelector<HTMLElement>('[data-settle-fx]')!;

  const refreshOptions = () => {
    const quote = opts.quoteCurrency();
    const currencies = settleCurrencyOptions(opts.cashBalances, quote, { allowEmpty: !!opts.allowCreate });
    const previous = select.value;
    select.innerHTML = currencies.map(ccy => {
      const bal = opts.cashBalances[ccy];
      const label = bal === undefined ? `${ccy}（将新建）` : `${ccy}（余额 ${formatMoney(bal, 2)}）`;
      return `<option value="${ccy}">${label}</option>`;
    }).join('');
    select.value = currencies.includes(previous as typeof CASH_CURRENCIES[number]) ? previous : currencies[0] ?? quote;
  };

  const updatePreview = () => {
    const quote = opts.quoteCurrency();
    const settleCcy = select.value || quote;
    const bal = opts.cashBalances[settleCcy];
    balanceEl.textContent = bal === undefined ? (opts.direction === 'in' ? '将新建账户' : '无此现金账户') : formatMoney(bal, 2);
    fields.hidden = !settle.checked;
    const amount = opts.quoteAmount();
    if (!settle.checked || amount == null || amount <= 0) {
      fxEl.hidden = true;
      fxEl.textContent = '';
      return;
    }
    if (settleCcy === quote) {
      fxEl.hidden = false;
      fxEl.textContent = `${opts.direction === 'out' ? '扣款' : '入账'} ${formatMoneyWithCurrency(amount, quote, 2)}（同币种，无需换汇）`;
      return;
    }
    const rate = crossRate(opts.fx, quote, settleCcy);
    if (rate == null) {
      fxEl.hidden = false;
      fxEl.textContent = `将按服务端最新汇率把 ${formatMoneyWithCurrency(amount, quote, 2)} 换算为 ${settleCcy}`;
      return;
    }
    const settled = amount * rate;
    fxEl.hidden = false;
    fxEl.textContent = `汇率 1 ${quote} = ${rate.toFixed(6)} ${settleCcy}；${opts.direction === 'out' ? '预计扣款' : '预计入账'} ${formatMoneyWithCurrency(settled, settleCcy, 2)}（流水将记一条换汇）`;
  };

  const show = (visible: boolean, defaultChecked = true) => {
    wrap.hidden = !visible;
    if (!visible) {
      settle.checked = false;
      fields.hidden = true;
      fxEl.hidden = true;
      return;
    }
    refreshOptions();
    settle.checked = defaultChecked;
    updatePreview();
  };

  settle.addEventListener('change', updatePreview);
  select.addEventListener('change', updatePreview);
  return { show, updatePreview, checked: () => !wrap.hidden && settle.checked, currency: () => select.value };
}
const PRODUCT_OPTIONS: SecurityHit[] = [
  { ticker_code: 'NEW.FIXED', name: '固收（金额余额型）' },
  { ticker_code: 'NEW.FUND', name: '基金产品（份额净值型）' },
];
const ENTRY_OPTIONS = [...CASH_OPTIONS, ...PRODUCT_OPTIONS];

function currencyOfTicker(ticker: string): string {
  const [code, market] = ticker.toUpperCase().split('.');
  if (market === 'CASH') return code;
  if (market === 'US') return 'USD';
  if (market === 'HK') return 'HKD';
  if (market === 'SH' && code.startsWith('9')) return 'USD';
  if (market === 'SZ' && code.startsWith('200')) return 'HKD';
  return 'CNY';
}

/** 搜索结果里的市场标签：A 股 / B 股 / 港股 / 美股 / 美股ETF。 */
function marketTag(item: SecurityHit): string {
  const [code, market] = item.ticker_code.toUpperCase().split('.');
  if (market === 'CASH') return '现金';
  if (market === 'FIXED') return '固收';
  if (market === 'FUND') return '基金';
  if (market === 'US') return item.security_type === '基金' ? '美股ETF' : '美股';
  if (market === 'HK') return '港股';
  if (item.security_type === '基金') return '场内基金';
  if ((market === 'SH' && code.startsWith('9')) || (market === 'SZ' && code.startsWith('200'))) return 'B 股';
  return 'A 股';
}

function overlay(html: string) {
  const el = document.createElement('div');
  el.className = 'dialog-overlay portfolio-dialog-overlay';
  el.innerHTML = html;
  document.body.append(el);
  createIcons({ icons });
  return el;
}

function showError(form: HTMLElement, message: string) {
  const box = form.querySelector<HTMLElement>('[data-error]');
  if (!box) return;
  box.hidden = !message;
  box.textContent = message;
}

function busy(form: HTMLFormElement, on: boolean) {
  form.querySelectorAll<HTMLButtonElement>('button').forEach(button => { button.disabled = on; });
}

function occurredAt(dateValue: string): string | undefined {
  return bookedOccurredAt(dateValue);
}

/** 买入 / 存入现金。cashBalances：组合里已有现金账户；fx 用于异币种结算预览。 */
export function openBuyDialog(portfolioId: number, cashBalances: Record<string, number>, fx?: FxRates): Promise<boolean> {
  return new Promise(resolve => {
    const el = overlay(`<form class="name-dialog portfolio-dialog portfolio-buy-dialog">
      <h2>买入 / 存入</h2>
      <label class="field-label">证券、现金或产品</label>
      <div class="portfolio-combobox">
        <input data-search autocomplete="off" placeholder="搜索证券，或选择现金、固收、基金产品" required>
        <div class="portfolio-suggest" data-suggest hidden></div>
      </div>
      <div class="portfolio-picked" data-picked hidden></div>
      <div class="portfolio-grid-2" data-product-fields hidden>
        <label><span>产品名称</span><input data-product-name maxlength="128"></label>
        <label><span>币种</span><select data-product-currency><option>CNY</option><option>HKD</option><option>USD</option></select></label>
      </div>
      <div class="portfolio-grid-2">
        <label><span data-price-label>买入价格</span><input data-price type="number" step="any" min="0" placeholder="0.00"></label>
        <label><span data-shares-label>数量</span><input data-shares type="number" step="any" min="0" required placeholder="0"></label>
      </div>
      <div class="portfolio-grid-2">
        <label><span>发生日期</span><input data-date type="date" value="${localDateInputValue()}"></label>
        <label><span>目标占比 %（可选）</span><input data-target type="number" step="0.01" min="0" max="100" placeholder="如 20"></label>
      </div>
      ${settlePanelHtml('out')}
      <label><span>备注（可选）</span><input data-note maxlength="200"></label>
      <p class="portfolio-hint" data-hint>买入证券时若不勾选「用组合现金结算」，这笔金额会记为外部资金投入，用于净值法与 XIRR 计算。选择非报价币种时会按当前汇率换汇并记流水。</p>
      <div class="portfolio-dialog-error" data-error role="alert" hidden></div>
      <div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary" type="submit">确认买入</button></div>
    </form>`);
    const form = el.querySelector('form')!;
    const search = el.querySelector<HTMLInputElement>('[data-search]')!;
    const suggest = el.querySelector<HTMLElement>('[data-suggest]')!;
    const picked = el.querySelector<HTMLElement>('[data-picked]')!;
    const price = el.querySelector<HTMLInputElement>('[data-price]')!;
    const shares = el.querySelector<HTMLInputElement>('[data-shares]')!;
    let selected: SecurityHit | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let seq = 0;
    const quoteCurrency = () => {
      if (!selected) return 'CNY';
      if (PRODUCT_OPTIONS.some(p => p.ticker_code === selected!.ticker_code)) {
        return el.querySelector<HTMLSelectElement>('[data-product-currency]')!.value;
      }
      return currencyOfTicker(selected.ticker_code);
    };
    const settleUi = bindSettlePanel(el, {
      cashBalances,
      fx,
      quoteCurrency,
      quoteAmount: () => {
        const qty = toNumber(shares.value);
        const px = selected?.ticker_code.endsWith('.FIXED') ? 1 : toNumber(price.value);
        if (qty == null || px == null || qty <= 0 || px <= 0) return null;
        return qty * px;
      },
      direction: 'out',
    });
    price.addEventListener('input', () => settleUi.updatePreview());
    shares.addEventListener('input', () => settleUi.updatePreview());

    const finish = (changed: boolean) => { el.remove(); resolve(changed); };

    const renderSuggest = (items: SecurityHit[], note = '') => {
      suggest.innerHTML = '';
      if (note) {
        const p = document.createElement('div');
        p.className = 'portfolio-suggest-note';
        p.textContent = note;
        suggest.append(p);
      }
      items.forEach(item => {
        const button = document.createElement('button');
        button.type = 'button';
        button.dataset.ticker = item.ticker_code;
        button.innerHTML = `<span>${esc(item.name)}</span><small><em>${esc(marketTag(item))}</em>${PRODUCT_OPTIONS.some(p => p.ticker_code === item.ticker_code) ? '手动录入' : esc(item.ticker_code)}</small>`;
        button.addEventListener('click', () => pick(item));
        suggest.append(button);
      });
      suggest.hidden = suggest.childElementCount === 0;
    };

    const pick = (item: SecurityHit) => {
      seq++;
      clearTimeout(timer);
      selected = item;
      const isCash = item.ticker_code.endsWith('.CASH');
      const product = PRODUCT_OPTIONS.some(p => p.ticker_code === item.ticker_code);
      const fixed = product && item.ticker_code.endsWith('.FIXED');
      const nameInput = el.querySelector<HTMLInputElement>('[data-product-name]')!;
      el.querySelector<HTMLElement>('[data-product-fields]')!.hidden = !product;
      nameInput.required = product;
      price.parentElement!.hidden = fixed;
      search.value = product ? item.name : `${item.name}（${item.ticker_code}）`;
      suggest.hidden = true;
      picked.hidden = false;
      picked.textContent = product ? item.name : isCash ? '现金账户：金额按 1:1 记账' : `计价币种 ${currencyOfTicker(item.ticker_code)}`;
      el.querySelector('[data-price-label]')!.textContent = product ? '买入单位净值' : isCash ? '价格（现金固定为 1）' : '买入价格';
      el.querySelector('[data-shares-label]')!.textContent = fixed ? '转入金额' : product ? '确认份额' : isCash ? '存入金额' : '数量';
      price.disabled = isCash || fixed;
      price.required = !isCash && !fixed;
      if (isCash || fixed) price.value = '1';
      else if (price.value === '1') price.value = '';
      form.querySelector<HTMLButtonElement>('button[type="submit"]')!.textContent = product ? '确认转入' : isCash ? '确认存入' : '确认买入';
      const hasCash = Object.keys(cashBalances).length > 0;
      settleUi.show(!isCash && hasCash, true);
      el.querySelector<HTMLElement>('[data-hint]')!.hidden = isCash;
      (product ? nameInput : isCash ? shares : price).focus();
    };
    el.querySelector('[data-product-currency]')!.addEventListener('change', () => { if (selected) pick(selected); });

    search.addEventListener('input', () => {
      selected = null;
      el.querySelector<HTMLElement>('[data-product-fields]')!.hidden = true;
      el.querySelector<HTMLInputElement>('[data-product-name]')!.required = false;
      picked.hidden = true;
      settleUi.show(false);
      const text = search.value.trim();
      clearTimeout(timer);
      if (!text) { renderSuggest(ENTRY_OPTIONS, '现金与产品'); return; }
      const cashHits = ENTRY_OPTIONS.filter(c => c.name.toLowerCase().includes(text.toLowerCase()) || c.ticker_code.toLowerCase().includes(text.toLowerCase()));
      const current = ++seq;
      timer = setTimeout(async () => {
        let items: SecurityHit[] = [];
        try { items = await portfolioApi.searchSecurities(text); } catch { items = []; }
        if (current !== seq) return;
        // 美股代码在证券表里查不到时（尚未同步 US 清单），允许手动输入
        const usCode = text.toUpperCase().replace(/\.US$/, '');
        const manual: SecurityHit[] = /^[A-Za-z]{1,6}(\.US)?$/i.test(text) && !items.some(i => i.ticker_code === `${usCode}.US`)
          ? [{ ticker_code: `${usCode}.US`, name: `${usCode}（美股，手动输入）` }]
          : [];
        renderSuggest([...cashHits, ...items, ...manual], items.length || cashHits.length || manual.length ? '' : '没有匹配的证券');
      }, 220);
    });
    search.addEventListener('focus', () => { if (!selected && !search.value.trim()) renderSuggest(ENTRY_OPTIONS, '现金与产品'); });
    el.addEventListener('click', e => { if (e.target === el) finish(false); if (!(e.target as Element).closest('.portfolio-combobox')) suggest.hidden = true; });
    el.querySelector('[data-cancel]')!.addEventListener('click', () => finish(false));

    form.addEventListener('submit', async e => {
      e.preventDefault();
      if (!selected) { showError(form, '请先从搜索结果中选择证券或现金。'); search.focus(); return; }
      const isCash = selected.ticker_code.endsWith('.CASH');
      const product = PRODUCT_OPTIONS.some(p => p.ticker_code === selected!.ticker_code);
      const fixed = product && selected.ticker_code.endsWith('.FIXED');
      const qty = toNumber(shares.value);
      if (!qty || qty <= 0) { showError(form, isCash ? '请输入存入金额。' : '请输入数量。'); return; }
      const useSettle = !isCash && settleUi.checked();
      const body: BuyBody = {
        ticker_code: selected.ticker_code,
        name: isCash ? undefined : selected.name.replace(/（.*$/, ''),
        shares: shares.value.trim(),
        price: isCash ? '1' : price.value.trim(),
        occurred_at: occurredAt(el.querySelector<HTMLInputElement>('[data-date]')!.value),
        note: el.querySelector<HTMLInputElement>('[data-note]')!.value.trim() || undefined,
        target_allocation_pct: el.querySelector<HTMLInputElement>('[data-target]')!.value.trim() || undefined,
        settle_with_cash: useSettle,
        settle_currency: useSettle ? settleUi.currency() : undefined,
      };
      if (product) {
        body.asset_type = fixed ? 'fixed_income' : 'fund';
        body.currency = el.querySelector<HTMLSelectElement>('[data-product-currency]')!.value;
        body.name = el.querySelector<HTMLInputElement>('[data-product-name]')!.value.trim();
        if (fixed) body.amount = shares.value.trim();
      }
      if (!isCash && !(toNumber(body.price) && toNumber(body.price)! > 0)) { showError(form, '请输入买入价格。'); return; }
      showError(form, '');
      busy(form, true);
      try {
        await portfolioApi.buy(portfolioId, body);
        finish(true);
      } catch (error) {
        busy(form, false);
        showError(form, error instanceof Error ? error.message : String(error));
      }
    });
    search.focus();
  });
}

const ACTION_LABEL: Record<HoldingAction, string> = { add: '增持', reduce: '减持', close: '清仓', deposit: '存入', withdraw: '取出', dividend: '分红', valuation: '更新估值' };

/** 分红入账：金额记入该现金账户，并归属到组合里的一只证券，供分红统计使用。 */
export function openDividendDialog(portfolioId: number, cash: Holding, sources: Holding[]): Promise<boolean> {
  return new Promise(resolve => {
    const options = sources.map(h => `<option value="${esc(h.ticker_code)}">${esc(h.name)}（${esc(h.ticker_code)}）</option>`).join('');
    const el = overlay(`<form class="name-dialog portfolio-dialog">
      <h2>分红 · ${esc(cash.name)}</h2>
      <p class="portfolio-dialog-sub">分红记入 ${esc(cash.currency)} 现金账户，现有余额 ${formatMoney(cash.shares, 2)}。分红是持仓收益，不计入外部资金投入，不影响净值。</p>
      <label><span>分红来源标的</span><select data-source required>${options || '<option value="">组合里还没有证券</option>'}</select></label>
      <div class="portfolio-grid-2">
        <label><span>分红金额（${esc(cash.currency)}）</span><input data-amount type="number" step="any" min="0" required placeholder="0.00"></label>
        <label><span>到账日期</span><input data-date type="date" value="${localDateInputValue()}"></label>
      </div>
      <label><span>备注（可选）</span><input data-note maxlength="120" placeholder="如：2025 年度分红"></label>
      <div class="portfolio-dialog-error" data-error role="alert" hidden></div>
      <div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary" type="submit">确认入账</button></div>
    </form>`);
    const form = el.querySelector('form')!;
    const finish = (changed: boolean) => { el.remove(); resolve(changed); };
    el.addEventListener('click', e => { if (e.target === el) finish(false); });
    el.querySelector('[data-cancel]')!.addEventListener('click', () => finish(false));
    form.addEventListener('submit', async e => {
      e.preventDefault();
      const amount = el.querySelector<HTMLInputElement>('[data-amount]')!.value.trim();
      const source = el.querySelector<HTMLSelectElement>('[data-source]')!.value;
      if (!source) { showError(form, '请选择分红来源标的。'); return; }
      if (!(toNumber(amount) && toNumber(amount)! > 0)) { showError(form, '请输入分红金额。'); return; }
      showError(form, '');
      busy(form, true);
      try {
        await portfolioApi.transact(portfolioId, cash.id, {
          action: 'dividend',
          shares: amount,
          source_ticker: source,
          occurred_at: occurredAt(el.querySelector<HTMLInputElement>('[data-date]')!.value),
          note: el.querySelector<HTMLInputElement>('[data-note]')!.value.trim() || undefined,
        });
        finish(true);
      } catch (error) {
        busy(form, false);
        showError(form, error instanceof Error ? error.message : String(error));
      }
    });
    el.querySelector<HTMLInputElement>('[data-amount]')!.focus();
  });
}

/** 对已有持仓的增持 / 减持 / 清仓，或现金账户的存入 / 取出。 */
export function openAdjustDialog(
  portfolioId: number,
  holding: Holding,
  action: HoldingAction,
  cashBalances: Record<string, number>,
  fx?: FxRates,
): Promise<boolean> {
  if (holding.asset_type) return openProductDialog(portfolioId, holding, action, cashBalances, fx);
  return new Promise(resolve => {
    const isCash = holding.market_code === 'CASH';
    const label = ACTION_LABEL[action];
    const currentShares = toNumber(holding.shares) ?? 0;
    const canSettle = !isCash && (action !== 'add' || Object.keys(cashBalances).length > 0);
    const el = overlay(`<form class="name-dialog portfolio-dialog">
      <h2>${label} · ${esc(holding.name)}</h2>
      <p class="portfolio-dialog-sub">${esc(holding.ticker_code)} · 现有 ${isCash ? formatMoney(holding.shares, 2) : formatShares(holding.shares)}${isCash ? ` ${esc(holding.currency)}` : ' 股'} · 均价 ${formatMoneyWithCurrency(holding.avg_cost, holding.currency, 4)}</p>
      <div class="portfolio-grid-2">
        ${isCash ? '' : `<label><span>${action === 'close' ? '清仓价格' : `${label}价格`}</span><input data-price type="number" step="any" min="0" required value="${esc(holding.current_price ?? '')}"></label>`}
        <label><span>${isCash ? `${label}金额` : action === 'close' ? '数量（全部）' : `${label}数量`}</span><input data-shares type="number" step="any" min="0" required ${action === 'close' ? `value="${currentShares}" readonly` : ''}></label>
      </div>
      <div class="portfolio-grid-2">
        <label><span>发生日期</span><input data-date type="date" value="${localDateInputValue()}"></label>
        <label><span>目标占比 %（可选）</span><input data-target type="number" step="0.01" min="0" max="100" value="${esc(holding.target_allocation_pct ?? '')}"></label>
      </div>
      ${canSettle ? settlePanelHtml(action === 'add' ? 'out' : 'in') : ''}
      <label><span>备注（可选）</span><input data-note maxlength="200"></label>
      ${isCash ? `<p class="portfolio-hint">${action === 'deposit' ? '存入' : '取出'}会记为外部资金${action === 'deposit' ? '投入' : '取出'}，用于净值法与 XIRR 计算。</p>` : `<p class="portfolio-hint">不勾选现金结算时，${action === 'add' ? '增持金额记为外部资金投入' : '卖出金额记为外部资金取出'}。选择非报价币种时会按当前汇率换汇并记流水。</p>`}
      <div class="portfolio-dialog-error" data-error role="alert" hidden></div>
      <div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary ${action === 'close' ? 'portfolio-danger' : ''}" type="submit">确认${label}</button></div>
    </form>`);
    const form = el.querySelector('form')!;
    const priceInput = el.querySelector<HTMLInputElement>('[data-price]');
    const sharesInput = el.querySelector<HTMLInputElement>('[data-shares]')!;
    const settleUi = canSettle
      ? bindSettlePanel(el, {
          cashBalances,
          fx,
          quoteCurrency: () => holding.currency,
          quoteAmount: () => {
            const qty = toNumber(sharesInput.value);
            const px = toNumber(priceInput?.value ?? '');
            if (qty == null || px == null || qty <= 0 || px <= 0) return null;
            return qty * px;
          },
          direction: action === 'add' ? 'out' : 'in',
          allowCreate: action !== 'add',
        })
      : null;
    settleUi?.show(true, true);
    priceInput?.addEventListener('input', () => settleUi?.updatePreview());
    sharesInput.addEventListener('input', () => settleUi?.updatePreview());
    const finish = (changed: boolean) => { el.remove(); resolve(changed); };
    el.addEventListener('click', e => { if (e.target === el) finish(false); });
    el.querySelector('[data-cancel]')!.addEventListener('click', () => finish(false));
    form.addEventListener('submit', async e => {
      e.preventDefault();
      const shares = sharesInput.value.trim();
      const useSettle = settleUi?.checked() ?? false;
      const body: TransactionBody = {
        action,
        shares,
        price: isCash ? '1' : priceInput?.value.trim(),
        occurred_at: occurredAt(el.querySelector<HTMLInputElement>('[data-date]')!.value),
        note: el.querySelector<HTMLInputElement>('[data-note]')!.value.trim() || undefined,
        target_allocation_pct: el.querySelector<HTMLInputElement>('[data-target]')!.value.trim() || undefined,
        settle_with_cash: useSettle,
        settle_currency: useSettle ? settleUi?.currency() : undefined,
      };
      if (!(toNumber(shares) && toNumber(shares)! > 0)) { showError(form, isCash ? '请输入金额。' : '请输入数量。'); return; }
      if (!isCash && !(toNumber(body.price) && toNumber(body.price)! > 0)) { showError(form, '请输入价格。'); return; }
      showError(form, '');
      busy(form, true);
      try {
        await portfolioApi.transact(portfolioId, holding.id, body);
        finish(true);
      } catch (error) {
        busy(form, false);
        showError(form, error instanceof Error ? error.message : String(error));
      }
    });
    (priceInput ?? sharesInput).focus();
  });
}

function openProductDialog(
  portfolioId: number,
  holding: Holding,
  action: HoldingAction,
  cashBalances: Record<string, number>,
  fx?: FxRates,
): Promise<boolean> {
  const fixed = holding.asset_type === 'fixed_income';
  const valuation = action === 'valuation';
  const label = valuation ? (fixed ? '更新金额' : '更新净值') : action === 'add' ? '转入' : '转出';
  return new Promise(resolve => {
    const el = overlay(`<form class="name-dialog portfolio-dialog">
      <h2>${label} · ${esc(holding.name)}</h2>
      <p class="portfolio-dialog-sub">${esc(holding.currency)} · ${fixed ? `持有金额 ${formatMoney(holding.market_value, 2)}` : `持有份额 ${formatShares(holding.shares)}`}</p>
      ${!valuation && action !== 'add' ? '<label class="portfolio-check"><input data-all type="checkbox"><span>全部转出</span></label>' : ''}
      <div class="portfolio-grid-2">
        ${!fixed ? `<label><span>${valuation ? '最新单位净值' : '成交单位净值'}</span><input data-value type="number" min="0" step="any" required value="${esc(holding.current_price ?? '')}"></label>` : ''}
        ${fixed || !valuation ? `<label><span>${fixed ? valuation ? '当前持有总金额（含收益）' : '转入／转出金额' : '确认份额'}</span><input data-quantity type="number" min="0" step="any" required value="${fixed && valuation ? esc(holding.market_value ?? '') : ''}"></label>` : ''}
        <label><span>${valuation ? '估值日期' : '发生日期'}</span><input data-date type="date" required value="${localDateInputValue()}" max="${localDateInputValue()}"></label>
      </div>
      ${!valuation ? settlePanelHtml(action === 'add' ? 'out' : 'in') : ''}
      <label><span>备注（可选）</span><input data-note maxlength="200"></label>
      <p class="portfolio-hint">${valuation ? '仅更新估值，不记作转入或收益入账。' : '未选择组合现金结算时，记为外部资金进出。选择非产品币种时会按当前汇率换汇并记流水。'}</p>
      <div class="portfolio-dialog-error" data-error role="alert" hidden></div>
      <div class="dialog-actions"><button type="button" data-cancel>取消</button><button type="submit" class="primary">确认${label}</button></div>
    </form>`);
    const form = el.querySelector('form')!;
    const finish = (changed: boolean) => { el.remove(); resolve(changed); };
    el.querySelector('[data-cancel]')!.addEventListener('click', () => finish(false));
    el.addEventListener('click', event => { if (event.target === el) finish(false); });
    const all = el.querySelector<HTMLInputElement>('[data-all]');
    const quantity = el.querySelector<HTMLInputElement>('[data-quantity]');
    const valueInput = el.querySelector<HTMLInputElement>('[data-value]');
    const settleUi = !valuation
      ? bindSettlePanel(el, {
          cashBalances,
          fx,
          quoteCurrency: () => holding.currency,
          quoteAmount: () => {
            if (fixed) return toNumber(quantity?.value ?? '');
            const qty = toNumber(quantity?.value ?? '');
            const px = toNumber(valueInput?.value ?? '');
            if (qty == null || px == null || qty <= 0 || px <= 0) return null;
            return qty * px;
          },
          direction: action === 'add' ? 'out' : 'in',
          allowCreate: action !== 'add',
        })
      : null;
    if (settleUi) {
      if (action === 'add') settleUi.show(Object.keys(cashBalances).length > 0, true);
      else settleUi.show(true, true);
    }
    all?.addEventListener('change', () => {
      quantity!.value = all.checked ? fixed ? holding.market_value ?? '0' : holding.shares : '';
      quantity!.readOnly = all.checked && !fixed;
      settleUi?.updatePreview();
    });
    quantity?.addEventListener('input', () => settleUi?.updatePreview());
    valueInput?.addEventListener('input', () => settleUi?.updatePreview());
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const useSettle = settleUi?.checked() ?? false;
      const body: TransactionBody = {
        action: all?.checked ? 'close' : action,
        shares: fixed || valuation ? '0' : quantity!.value,
        price: fixed ? '1' : el.querySelector<HTMLInputElement>('[data-value]')!.value,
        amount: fixed ? quantity!.value : undefined,
        occurred_at: occurredAt(el.querySelector<HTMLInputElement>('[data-date]')!.value),
        settle_with_cash: useSettle,
        settle_currency: useSettle ? settleUi?.currency() : undefined,
        note: el.querySelector<HTMLInputElement>('[data-note]')!.value.trim() || undefined,
      };
      busy(form, true);
      showError(form, '');
      try {
        await portfolioApi.transact(portfolioId, holding.id, body);
        finish(true);
      } catch (error) {
        busy(form, false);
        showError(form, error instanceof Error ? error.message : String(error));
      }
    });
  });
}

const TX_LABEL: Record<string, string> = {
  buy: '买入', add: '增持', reduce: '减持', close: '清仓', deposit: '存入', withdraw: '取出', dividend: '分红',
  cash_in: '现金入账', cash_out: '现金扣款', fx_in: '换汇入账', fx_out: '换汇扣款', valuation: '更新估值',
};

export async function openTransactionsDialog(portfolioId: number, holding?: Holding) {
  const el = overlay(`<div class="name-dialog portfolio-dialog portfolio-tx-dialog" role="dialog">
    <h2>${holding ? `交易流水 · ${esc(holding.name)}` : '组合流水'}</h2>
    <div class="portfolio-tx-body" data-body><p class="portfolio-hint">正在加载…</p></div>
    <div class="dialog-actions"><button type="button" class="primary" data-close>关闭</button></div>
  </div>`);
  const finish = () => el.remove();
  el.addEventListener('click', e => { if (e.target === el) finish(); });
  el.querySelector('[data-close]')!.addEventListener('click', finish);
  const body = el.querySelector<HTMLElement>('[data-body]')!;
  try {
    const rows = await portfolioApi.transactions(portfolioId, holding?.id);
    body.innerHTML = rows.length ? renderTxTable(rows) : '<p class="portfolio-hint">暂无流水。</p>';
  } catch (error) {
    body.innerHTML = `<p class="portfolio-dialog-error">${esc(error instanceof Error ? error.message : String(error))}</p>`;
  }
}

function renderTxTable(rows: Transaction[]) {
  return `<table class="portfolio-table portfolio-tx-table"><thead><tr><th>时间</th><th>品种</th><th>动作</th><th class="num">价格</th><th class="num">数量/金额</th><th class="num">金额</th><th class="num">外部资金</th><th>备注</th></tr></thead><tbody>${rows.map(t => `<tr>
    <td>${formatDateTime(t.occurred_at)}</td>
    <td>${esc(t.ticker_code)}</td>
    <td>${esc(TX_LABEL[t.action] ?? t.action)}</td>
    <td class="num">${formatMoney(t.price, 4)}</td>
    <td class="num">${formatShares(t.shares)}</td>
    <td class="num">${formatMoneyWithCurrency(t.amount, t.currency, 2)}</td>
    <td class="num ${toNumber(t.external_flow) ? (toNumber(t.external_flow)! > 0 ? 'is-up' : 'is-down') : ''}">${toNumber(t.external_flow) ? formatMoneyWithCurrency(t.external_flow, t.currency, 2) : '-'}</td>
    <td>${esc(t.note ?? '')}</td>
  </tr>`).join('')}</tbody></table>`;
}

const STATUS_LABEL: Record<string, string> = { success: '已完成', failed: '失败', running: '执行中' };

export async function openSchedulerDialog() {
  const el = overlay(`<div class="name-dialog portfolio-dialog portfolio-scheduler-dialog" role="dialog">
    <h2>收盘后计划任务</h2>
    <p class="portfolio-dialog-sub">工作日固定时间自动执行：快照汇率 → 补收盘价 → 按净值法重算每日净值。服务晚于触发时间启动时会自动补跑。</p>
    <div data-body><p class="portfolio-hint">正在加载…</p></div>
    <div class="dialog-actions"><button type="button" class="primary" data-close>关闭</button></div>
  </div>`);
  const finish = () => el.remove();
  el.addEventListener('click', e => { if (e.target === el) finish(); });
  el.querySelector('[data-close]')!.addEventListener('click', finish);
  const body = el.querySelector<HTMLElement>('[data-body]')!;
  const load = async () => {
    try {
      const data = await portfolioApi.tasks();
      body.innerHTML = renderTasks(data.tasks, data.history);
      body.querySelectorAll<HTMLButtonElement>('[data-run]').forEach(button => {
        button.onclick = async () => {
          button.disabled = true;
          button.textContent = '执行中…';
          try { await portfolioApi.runTask(button.dataset.run!); }
          catch (error) { window.dispatchEvent(new CustomEvent('office-error', { detail: error instanceof Error ? error.message : String(error) })); }
          await load();
        };
      });
    } catch (error) {
      body.innerHTML = `<p class="portfolio-dialog-error">${esc(error instanceof Error ? error.message : String(error))}</p>`;
    }
  };
  await load();
}

interface BasketRow {
  root: HTMLElement;
  code: HTMLInputElement;
  suggest: HTMLElement;
  price: HTMLInputElement;
  ratio: HTMLInputElement;
  shares: HTMLInputElement;
  selected: SecurityHit | null;
  basis: 'ratio' | 'shares';
  timer?: ReturnType<typeof setTimeout>;
  seq: number;
}

/** 模拟仓一次建仓：总金额按人民币。比例合计不是 1 时，差额记入现金后仍可提交。 */
export function openBatchDialog(portfolioId: number, fx?: FxRates): Promise<boolean> {
  return new Promise(resolve => {
    const el = overlay(`<form class="name-dialog portfolio-dialog portfolio-batch-dialog">
      <h2>组合建仓</h2>
      <p class="portfolio-dialog-sub">按人民币总金额一次买入多只证券。填写资金比例会自动算出数量，填写数量会反推比例。比例合计不是 1 时，差额按正负记入人民币现金，每一笔都记入流水。</p>
      <div class="portfolio-grid-2">
        <label><span>总金额（人民币）</span><input data-total type="number" step="any" min="0" required placeholder="100000"></label>
        <label><span>发生日期</span><input data-date type="date" value="${localDateInputValue()}"></label>
      </div>
      <div class="portfolio-batch-head" aria-hidden="true"><span>代码</span><span>价格</span><span></span><span>资金比例</span><span>数量</span><span></span></div>
      <div class="portfolio-batch-rows" data-rows></div>
      <button type="button" data-add>添加代码</button>
      <p class="portfolio-hint" data-sum>合计比例 0</p>
      <div class="portfolio-dialog-error" data-error role="alert" hidden></div>
      <div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary" type="submit">确认建仓</button></div>
    </form>`);
    const form = el.querySelector('form')!;
    const totalInput = el.querySelector<HTMLInputElement>('[data-total]')!;
    const rowsHost = el.querySelector<HTMLElement>('[data-rows]')!;
    const sumEl = el.querySelector<HTMLElement>('[data-sum]')!;
    const rows: BasketRow[] = [];
    const finish = (changed: boolean) => { el.remove(); resolve(changed); };

    const lineRatio = (row: BasketRow): number | null => {
      if (!row.selected) return null;
      const total = toNumber(totalInput.value);
      const price = toNumber(row.price.value);
      const rate = rateToCny(currencyOfTicker(row.selected.ticker_code), fx);
      if (row.basis === 'shares') {
        const shares = toNumber(row.shares.value);
        if (total == null || price == null || shares == null || rate == null) return null;
        return ratioFromShares(total, shares, price, rate);
      }
      return toNumber(row.ratio.value);
    };

    const paintDerived = (row: BasketRow) => {
      const total = toNumber(totalInput.value);
      const price = toNumber(row.price.value);
      const rate = row.selected ? rateToCny(currencyOfTicker(row.selected.ticker_code), fx) : null;
      if (row.basis === 'ratio') {
        const ratio = toNumber(row.ratio.value);
        const shares = total != null && ratio != null && price != null && rate != null
          ? sharesFromRatio(total, ratio, price, rate) : null;
        row.shares.value = shares == null ? '' : String(shares);
      } else {
        const shares = toNumber(row.shares.value);
        const ratio = total != null && shares != null && price != null && rate != null
          ? ratioFromShares(total, shares, price, rate) : null;
        row.ratio.value = ratio == null ? '' : formatRatio(ratio);
      }
    };

    const refreshSum = () => {
      let sum = 0;
      let pending = false;
      rows.forEach(row => {
        const ratio = lineRatio(row);
        if (ratio == null) pending = true;
        else sum += ratio;
      });
      if (!rows.length) {
        sumEl.textContent = '请添加代码。';
        return;
      }
      const shown = formatRatio(sum);
      const total = toNumber(totalInput.value);
      const gap = total != null ? total * (1 - sum) : null;
      if (!pending && ratiosCloseToOne(sum)) sumEl.textContent = `合计比例 ${shown}`;
      else if (pending) sumEl.textContent = `合计比例 ${shown}，还有未填完的行`;
      else sumEl.textContent = `合计比例 ${shown}，差额 ${gap == null ? '' : formatMoney(gap)} 元将记入现金`;
    };

    const renderSuggest = (row: BasketRow, items: SecurityHit[], note = '') => {
      row.suggest.replaceChildren();
      if (note) {
        const p = document.createElement('div');
        p.className = 'portfolio-suggest-note';
        p.textContent = note;
        row.suggest.append(p);
      }
      items.forEach(item => {
        const button = document.createElement('button');
        button.type = 'button';
        button.innerHTML = `<span>${esc(item.name)}</span><small><em>${esc(marketTag(item))}</em>${esc(item.ticker_code)}</small>`;
        button.addEventListener('click', () => {
          row.selected = item;
          row.code.value = `${item.name}（${item.ticker_code}）`;
          row.suggest.hidden = true;
          paintDerived(row);
          refreshSum();
          row.price.focus();
        });
        row.suggest.append(button);
      });
      row.suggest.hidden = row.suggest.childElementCount === 0;
    };

    const addRow = () => {
      const root = document.createElement('div');
      root.className = 'portfolio-batch-row';
      root.innerHTML = `<div class="portfolio-combobox"><input data-code autocomplete="off" placeholder="搜索代码或名称"><div class="portfolio-suggest" data-suggest hidden></div></div>
        <input data-price type="number" step="any" min="0" placeholder="价格" aria-label="价格">
        <button type="button" data-market>当前市价</button>
        <input data-ratio type="number" step="0.0001" min="0" max="1" placeholder="0.25" aria-label="资金比例">
        <input data-shares type="number" step="any" min="0" placeholder="数量" aria-label="数量">
        <button type="button" data-remove aria-label="删除这一行">删除</button>`;
      const row: BasketRow = {
        root,
        code: root.querySelector('[data-code]')!,
        suggest: root.querySelector('[data-suggest]')!,
        price: root.querySelector('[data-price]')!,
        ratio: root.querySelector('[data-ratio]')!,
        shares: root.querySelector('[data-shares]')!,
        selected: null,
        basis: 'ratio',
        seq: 0,
      };
      row.code.addEventListener('input', () => {
        row.selected = null;
        const text = row.code.value.trim();
        clearTimeout(row.timer);
        if (!text) { renderSuggest(row, []); refreshSum(); return; }
        const current = ++row.seq;
        row.timer = setTimeout(async () => {
          let items: SecurityHit[] = [];
          try { items = await portfolioApi.searchSecurities(text); } catch { items = []; }
          if (current !== row.seq) return;
          const usCode = text.toUpperCase().replace(/\.US$/, '');
          const manual: SecurityHit[] = /^[A-Za-z]{1,6}(\.US)?$/i.test(text) && !items.some(i => i.ticker_code === `${usCode}.US`)
            ? [{ ticker_code: `${usCode}.US`, name: usCode }]
            : [];
          renderSuggest(row, [...items, ...manual], items.length || manual.length ? '' : '没有匹配的证券');
        }, 220);
      });
      row.price.addEventListener('input', () => { paintDerived(row); refreshSum(); });
      row.ratio.addEventListener('input', () => { row.basis = 'ratio'; paintDerived(row); refreshSum(); });
      row.shares.addEventListener('input', () => { row.basis = 'shares'; paintDerived(row); refreshSum(); });
      root.querySelector<HTMLButtonElement>('[data-market]')!.addEventListener('click', async () => {
        if (!row.selected) { showError(form, '请先选择代码。'); row.code.focus(); return; }
        showError(form, '');
        const button = root.querySelector<HTMLButtonElement>('[data-market]')!;
        button.disabled = true;
        try {
          const [quote] = await portfolioApi.quotes([row.selected.ticker_code]);
          if (!quote?.price) { showError(form, `${row.selected.ticker_code} 暂无市价，请手动输入价格。`); return; }
          row.price.value = quote.price;
          paintDerived(row);
          refreshSum();
        } catch (error) {
          showError(form, error instanceof Error ? error.message : String(error));
        } finally {
          button.disabled = false;
        }
      });
      root.querySelector('[data-remove]')!.addEventListener('click', () => {
        clearTimeout(row.timer);
        const index = rows.indexOf(row);
        if (index >= 0) rows.splice(index, 1);
        root.remove();
        refreshSum();
      });
      rows.push(row);
      rowsHost.append(root);
      refreshSum();
      return row;
    };

    addRow();
    addRow();
    el.querySelector('[data-add]')!.addEventListener('click', () => addRow().code.focus());
    totalInput.addEventListener('input', () => { rows.forEach(paintDerived); refreshSum(); });
    el.addEventListener('click', event => {
      if (event.target === el) finish(false);
      if (!(event.target as Element).closest('.portfolio-combobox')) rows.forEach(row => { row.suggest.hidden = true; });
    });
    el.querySelector('[data-cancel]')!.addEventListener('click', () => finish(false));
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const total = toNumber(totalInput.value);
      if (total == null || total <= 0) { showError(form, '请输入总金额。'); return; }
      if (!rows.length) { showError(form, '请至少添加一只代码。'); return; }
      const seen = new Set<string>();
      const lines = [];
      for (const row of rows) {
        if (!row.selected) { showError(form, '请从搜索结果中选择代码。'); row.code.focus(); return; }
        if (seen.has(row.selected.ticker_code)) { showError(form, `${row.selected.ticker_code} 重复，请合并为一行。`); return; }
        seen.add(row.selected.ticker_code);
        const price = toNumber(row.price.value);
        if (price == null || price <= 0) { showError(form, `${row.selected.ticker_code} 请输入价格，或使用当前市价。`); return; }
        const rate = rateToCny(currencyOfTicker(row.selected.ticker_code), fx);
        if (rate == null || rate <= 0) { showError(form, `缺少 ${currencyOfTicker(row.selected.ticker_code)} 汇率，请先刷新行情。`); return; }
        if (row.basis === 'shares') {
          const shares = toNumber(row.shares.value);
          if (shares == null || shares <= 0) { showError(form, `${row.selected.ticker_code} 请输入数量。`); return; }
          lines.push({ ticker_code: row.selected.ticker_code, name: row.selected.name, price: row.price.value.trim(), basis: 'shares' as const, shares: row.shares.value.trim() });
        } else {
          const ratio = toNumber(row.ratio.value);
          if (ratio == null || ratio <= 0) { showError(form, `${row.selected.ticker_code} 请输入资金比例。`); return; }
          lines.push({ ticker_code: row.selected.ticker_code, name: row.selected.name.replace(/（.*$/, ''), price: row.price.value.trim(), basis: 'ratio' as const, ratio: row.ratio.value.trim() });
        }
      }
      const sum = rows.reduce((acc, row) => acc + (lineRatio(row) ?? 0), 0);
      if (!ratiosCloseToOne(sum)) {
        const gap = total * (1 - sum);
        const proceed = await confirmCashGap(`合计比例 ${formatRatio(sum)}，不是 1。差额 ${formatMoney(gap)} 元将记入人民币现金，正负都记，之后可以手工调整。`);
        if (!proceed) return;
      }
      showError(form, '');
      busy(form, true);
      try {
        await portfolioApi.openBasket(portfolioId, {
          total: totalInput.value.trim(),
          occurred_at: occurredAt(el.querySelector<HTMLInputElement>('[data-date]')!.value),
          lines,
        });
        finish(true);
      } catch (error) {
        busy(form, false);
        showError(form, error instanceof Error ? error.message : String(error));
      }
    });
    totalInput.focus();
  });
}

export function openBacktestDialog(): Promise<{
  name: string;
  mode: 'months' | 'years' | 'calendar';
  months?: number;
  years?: number;
  start_year?: number;
  end_year?: number;
  rebalance?: 'month' | 'quarter' | 'year';
  lot_size?: number;
} | null> {
  const thisYear = new Date().getFullYear();
  const years = Array.from({ length: thisYear - 1990 }, (_, index) => thisYear - index);
  const options = (selected: number) => years.map(year => `<option value="${year}"${year === selected ? ' selected' : ''}>${year}</option>`).join('');
  return new Promise(resolve => {
    const box = overlay(`<form class="name-dialog portfolio-dialog portfolio-backtest-dialog">
      <h2>增加回测</h2>
      <p class="portfolio-dialog-sub">按持仓上的目标配置回测。名称留空时，使用组合名称加回测区间。</p>
      <label class="portfolio-backtest-name"><span>名称</span><input data-name maxlength="80" placeholder="留空则使用组合名称加区间，选了再平衡再加周期"></label>
      <div class="portfolio-backtest-modes">
        <label class="portfolio-backtest-mode">
          <span class="portfolio-backtest-mode-head"><input type="radio" name="mode" value="months" checked><span>按月回测</span></span>
          <span class="portfolio-backtest-mode-body"><span>至今</span><input data-months type="number" min="1" max="120" step="1" value="12"><span>个月</span></span>
        </label>
        <label class="portfolio-backtest-mode">
          <span class="portfolio-backtest-mode-head"><input type="radio" name="mode" value="years"><span>按年回测</span></span>
          <span class="portfolio-backtest-mode-body"><span>至今</span><input data-years type="number" min="1" max="30" step="1" value="3"><span>年</span></span>
        </label>
        <label class="portfolio-backtest-mode">
          <span class="portfolio-backtest-mode-head"><input type="radio" name="mode" value="calendar"><span>整年回测</span></span>
          <span class="portfolio-backtest-mode-body"><span>从</span><select data-start>${options(thisYear - 3)}</select><span>到</span><select data-end>${options(thisYear)}</select></span>
        </label>
      </div>
      <div class="portfolio-backtest-rebalance">
        <span class="portfolio-backtest-rebalance-label">再平衡</span>
        <div class="portfolio-backtest-rebalance-options">
          <label><input type="radio" name="rebalance" value="" checked><span>不调整</span></label>
          <label><input type="radio" name="rebalance" value="month"><span>月度</span></label>
          <label><input type="radio" name="rebalance" value="quarter"><span>季度</span></label>
          <label><input type="radio" name="rebalance" value="year"><span>年度</span></label>
        </div>
        <label class="portfolio-backtest-lot" data-lot hidden><span>买入数量倍数</span><input data-lot-size type="number" min="1" max="100000" step="1" value="100"></label>
      </div>
      <p class="portfolio-hint">不选再平衡时，按目标配置建仓后一直持有。选了之后，在对应日期卖出高于目标的、买入低于目标的，股数按填写的倍数取整。行情临时获取，曲线和统计会保存。</p>
      <p data-error role="alert" hidden></p>
      <div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary" type="submit">开始回测</button></div>
    </form>`);
    const form = box.querySelector('form')!;
    const finish = (value: {
      name: string;
      mode: 'months' | 'years' | 'calendar';
      months?: number;
      years?: number;
      start_year?: number;
      end_year?: number;
      rebalance?: 'month' | 'quarter' | 'year';
      lot_size?: number;
    } | null) => {
      box.remove();
      resolve(value);
    };
    const modeOf = () => (form.querySelector<HTMLInputElement>('input[name="mode"]:checked')?.value || 'months') as 'months' | 'years' | 'calendar';
    const rebalanceOf = () => form.querySelector<HTMLInputElement>('input[name="rebalance"]:checked')?.value || '';
    const lotBox = form.querySelector<HTMLElement>('[data-lot]')!;
    const syncLot = () => { lotBox.hidden = rebalanceOf() === ''; };
    form.querySelectorAll<HTMLInputElement>('input[name="rebalance"]').forEach(radio => radio.addEventListener('change', syncLot));
    form.querySelectorAll<HTMLElement>('.portfolio-backtest-mode').forEach(card => {
      card.addEventListener('focusin', () => {
        const radio = card.querySelector<HTMLInputElement>('input[type="radio"]');
        if (radio) radio.checked = true;
      });
    });
    box.querySelector('[data-cancel]')!.addEventListener('click', () => finish(null));
    box.addEventListener('click', event => { if (event.target === box) finish(null); });
    form.addEventListener('submit', event => {
      event.preventDefault();
      const mode = modeOf();
      const name = form.querySelector<HTMLInputElement>('[data-name]')!.value.trim();
      const rebalance = rebalanceOf();
      let lotSize: number | undefined;
      if (rebalance) {
        lotSize = Number(form.querySelector<HTMLInputElement>('[data-lot-size]')!.value);
        if (!Number.isInteger(lotSize) || lotSize < 1 || lotSize > 100000) { showError(form, '买入数量倍数请填 1 到 100000 的整数。'); return; }
      }
      const extra = rebalance ? { rebalance: rebalance as 'month' | 'quarter' | 'year', lot_size: lotSize } : {};
      if (mode === 'months') {
        const months = Number(form.querySelector<HTMLInputElement>('[data-months]')!.value);
        if (!Number.isInteger(months) || months < 1 || months > 120) { showError(form, '月数请填 1 到 120。'); return; }
        finish({ name, mode, months, ...extra });
        return;
      }
      if (mode === 'years') {
        const yearsBack = Number(form.querySelector<HTMLInputElement>('[data-years]')!.value);
        if (!Number.isInteger(yearsBack) || yearsBack < 1 || yearsBack > 30) { showError(form, '年数请填 1 到 30。'); return; }
        finish({ name, mode, years: yearsBack, ...extra });
        return;
      }
      const startYear = Number(form.querySelector<HTMLSelectElement>('[data-start]')!.value);
      const endYear = Number(form.querySelector<HTMLSelectElement>('[data-end]')!.value);
      if (startYear > endYear) { showError(form, '起始年份不能晚于结束年份。'); return; }
      finish({ name, mode, start_year: startYear, end_year: endYear, ...extra });
    });
    form.querySelector<HTMLInputElement>('[data-name]')!.focus();
  });
}

export function askPortfolioConfirm(title: string, message: string, okLabel: string): Promise<boolean> {
  return new Promise(resolve => {
    const box = overlay(`<form class="name-dialog portfolio-dialog">
      <h2></h2>
      <p class="portfolio-dialog-sub" data-msg></p>
      <div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary" type="submit"></button></div>
    </form>`);
    box.querySelector('h2')!.textContent = title;
    box.querySelector('[data-msg]')!.textContent = message;
    box.querySelector<HTMLButtonElement>('.primary')!.textContent = okLabel;
    const finish = (value: boolean) => { box.remove(); resolve(value); };
    box.querySelector('[data-cancel]')!.addEventListener('click', () => finish(false));
    box.addEventListener('click', event => { if (event.target === box) finish(false); });
    box.querySelector('form')!.addEventListener('submit', event => { event.preventDefault(); finish(true); });
  });
}

function confirmCashGap(message: string): Promise<boolean> {
  return new Promise(resolve => {
    const box = overlay(`<form class="name-dialog portfolio-dialog">
      <h2>比例不是 1</h2>
      <p class="portfolio-dialog-sub" data-msg></p>
      <div class="dialog-actions"><button type="button" data-cancel>取消</button><button class="primary" type="submit">继续提交</button></div>
    </form>`);
    box.querySelector('[data-msg]')!.textContent = message;
    const finish = (value: boolean) => { box.remove(); resolve(value); };
    box.querySelector('[data-cancel]')!.addEventListener('click', () => finish(false));
    box.addEventListener('click', event => { if (event.target === box) finish(false); });
    box.querySelector('form')!.addEventListener('submit', event => { event.preventDefault(); finish(true); });
    box.querySelector<HTMLButtonElement>('[data-cancel]')!.focus();
  });
}

function renderTasks(tasks: ScheduledTask[], history: Array<Record<string, string | null>>) {
  const taskRows = tasks.map(t => `<tr>
    <td><div class="portfolio-task-name">${esc(t.name)}</div><small>${esc(t.description)}</small></td>
    <td>${esc(t.at)} <small>${esc(t.timezone)}${t.weekdays_only ? ' · 工作日' : ''}</small></td>
    <td>${t.depends_on.length ? t.depends_on.map(esc).join('<br>') : '-'}</td>
    <td><span class="portfolio-badge ${t.today_status === 'success' ? 'is-ok' : t.today_status === 'failed' ? 'is-bad' : ''}">${t.running ? '执行中' : t.today_status ? STATUS_LABEL[t.today_status] ?? t.today_status : '今日未执行'}</span>${t.today_detail ? `<div class="portfolio-task-detail" title="${esc(t.today_detail)}">${esc(t.today_detail.slice(0, 120))}</div>` : ''}</td>
    <td><button type="button" data-run="${esc(t.name)}" ${t.running ? 'disabled' : ''}>立即执行</button></td>
  </tr>`).join('');
  const historyRows = history.slice(0, 15).map(h => `<tr><td>${esc(h.run_date ?? '')}</td><td>${esc(h.name ?? '')}</td><td><span class="portfolio-badge ${h.status === 'success' ? 'is-ok' : h.status === 'failed' ? 'is-bad' : ''}">${esc(STATUS_LABEL[h.status ?? ''] ?? h.status ?? '')}</span></td><td>${formatDateTime(h.finished_at)}</td><td class="portfolio-task-detail" title="${esc(h.detail ?? '')}">${esc((h.detail ?? '').slice(0, 90))}</td></tr>`).join('');
  return `<table class="portfolio-table portfolio-task-table"><thead><tr><th>任务</th><th>触发</th><th>依赖</th><th>今日状态</th><th></th></tr></thead><tbody>${taskRows}</tbody></table>
    <h3 class="portfolio-subtitle">最近运行</h3>
    ${historyRows ? `<table class="portfolio-table portfolio-task-table"><thead><tr><th>日期</th><th>任务</th><th>状态</th><th>完成时间</th><th>结果</th></tr></thead><tbody>${historyRows}</tbody></table>` : '<p class="portfolio-hint">还没有运行记录。</p>'}`;
}
