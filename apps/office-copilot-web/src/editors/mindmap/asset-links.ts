import { getAssetIndexDeps } from '../../asset-index/bind';
import { queryAssetIndex, selectionFromItem } from '../../asset-index/controller';
import { createAssetIndexPopup, type AssetIndexPopup } from '../../asset-index/popup';
import type { AssetRef, ParsedAssetQuery } from '../../asset-index/types';
import '../../asset-index/style.css';

const PREFIX = '#/asset/';

export function assetLink(id: string) { return `${PREFIX}${encodeURIComponent(id)}`; }

export function linkedAsset(href: string): string | null {
  if (!href.startsWith(PREFIX)) return null;
  try { return decodeURIComponent(href.slice(PREFIX.length)) || null; }
  catch { return null; }
}

export function referenceQuery(text: string, caret: number) {
  const before = text.slice(0, caret);
  const start = before.lastIndexOf('#/');
  if (start < 0 || /[\r\n]/.test(before.slice(start))) return null;
  return { start, end: caret, query: before.slice(start + 1) };
}

/** Adapt the shared asset picker to Mind Elixir's plaintext-only node editor. */
export function bindMindmapAssetLinks(host: HTMLElement, insert: (ref: AssetRef) => void) {
  let popup: AssetIndexPopup | null = null;
  let editor: HTMLElement | null = null;
  let current: (ReturnType<typeof referenceQuery> & {}) | null = null;
  let parsed: ParsedAssetQuery | null = null;
  let request = 0;
  let composing = false;

  const close = () => {
    request += 1;
    popup?.destroy();
    popup = null;
    editor = null;
    current = null;
    parsed = null;
  };

  const update = async () => {
    const deps = getAssetIndexDeps();
    const active = document.activeElement;
    if (!deps?.catalog || !(active instanceof HTMLElement) || active.id !== 'input-box' || !host.contains(active)) {
      close();
      return;
    }
    const selection = window.getSelection();
    if (!selection?.rangeCount || !selection.isCollapsed || !active.contains(selection.anchorNode)) { close(); return; }
    const range = selection.getRangeAt(0).cloneRange();
    range.selectNodeContents(active);
    range.setEnd(selection.anchorNode!, selection.anchorOffset);
    const match = referenceQuery(active.textContent || '', range.toString().length);
    if (!match) { close(); return; }
    editor = active;
    current = match;
    parsed = null;
    popup?.destroy();
    popup = null;
    const ticket = ++request;
    try {
      const result = await queryAssetIndex(deps.catalog, match.query);
      if (ticket !== request || !active.isConnected || document.activeElement !== active) return;
      parsed = result.parsed;
      popup = createAssetIndexPopup(item => {
        if (!editor || !current || !parsed) return;
        const target = editor;
        const choice = selectionFromItem(parsed, item);
        const replacement = choice.type === 'advance' ? `#${choice.pathWithoutHash}` : item.asset!.label;
        const value = target.textContent || '';
        const offset = current.start + replacement.length;
        target.textContent = value.slice(0, current.start) + replacement + value.slice(current.end);
        const caret = document.createRange();
        caret.setStart(target.firstChild!, offset);
        caret.collapse(true);
        selection.removeAllRanges();
        selection.addRange(caret);
        if (choice.type === 'insert') {
          close();
          target.focus();
          target.blur();
          // Some embedded/hidden windows do not deliver native blur to contenteditable.
          if (target.isConnected) target.dispatchEvent(new FocusEvent('blur'));
          insert(item.asset!);
        } else void update();
      });
      popup.setItems(result.items, parsed.stage === 'projects' ? '项目' : parsed.stage === 'kinds' ? '类别' : '资产');
      popup.position(() => active.getBoundingClientRect());
    } catch {
      if (ticket === request) {
        close();
        popup = createAssetIndexPopup(() => undefined);
        popup.setItems([], '加载失败，请重试');
        popup.element.textContent = '无法加载资料，请重新输入 #/ 重试';
        popup.position(() => active.getBoundingClientRect());
      }
    }
  };

  host.addEventListener('input', () => { if (!composing) void update(); });
  host.addEventListener('compositionstart', () => { composing = true; close(); });
  host.addEventListener('compositionend', () => { composing = false; void update(); });
  host.addEventListener('focusout', () => { close(); });
  host.addEventListener('keydown', event => {
    if (event.isComposing || composing || !current) return;
    if (!['Escape', 'ArrowDown', 'ArrowUp', 'Enter', 'Tab'].includes(event.key)) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (event.key === 'Escape') close();
    else if (event.key === 'ArrowDown') popup?.move(1);
    else if (event.key === 'ArrowUp') popup?.move(-1);
    else {
      const selected = popup?.selectedItem();
      if (selected) popup?.element.querySelector<HTMLButtonElement>(`[data-index="${popup.selectedIndex()}"]`)?.dispatchEvent(
        new MouseEvent('mousedown', { bubbles: true, cancelable: true }),
      );
    }
  }, true);
  host.addEventListener('keyup', event => {
    if (['ArrowLeft', 'ArrowRight', 'Home', 'End', 'Backspace', 'Delete'].includes(event.key) && !composing) void update();
  });
  host.addEventListener('click', event => {
    const link = (event.target as Element).closest<HTMLAnchorElement>('a.hyper-link');
    const id = link && linkedAsset(link.getAttribute('href') || '');
    if (!id) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    void getAssetIndexDeps()?.openAsset(id);
  }, true);
  return { close };
}
