export function parseNumericInput(raw: string) {
  const cleaned = raw
    .replace(/[,\uFF0C\u2009\u202F\u00A0]/g, '')
    .replace(/[－−–]/g, '-')
    .replace(/^\((.*)\)$/, '-$1')
    .trim();
  if (cleaned === '' || cleaned === '-') return null;
  const num = Number(cleaned);
  return Number.isFinite(num) ? num : null;
}

export function parseCellRef(ref: string): [number, number] | null {
  const match = /^\$?([A-Z]+)\$?([1-9]\d*)$/i.exec(ref.trim());
  if (!match) return null;
  const letters = match[1].toUpperCase();
  let col = 0;
  for (let i = 0; i < letters.length; i += 1) col = col * 26 + (letters.charCodeAt(i) - 64);
  return [col - 1, Number(match[2]) - 1];
}

function expandRange(startRef: string, endRef: string) {
  const start = parseCellRef(startRef);
  const end = parseCellRef(endRef);
  if (!start || !end) return null;
  const x0 = Math.min(start[0], end[0]);
  const x1 = Math.max(start[0], end[0]);
  const y0 = Math.min(start[1], end[1]);
  const y1 = Math.max(start[1], end[1]);
  const refs: string[] = [];
  for (let y = y0; y <= y1; y += 1) {
    for (let x = x0; x <= x1; x += 1) {
      let col = '';
      let n = x + 1;
      while (n > 0) {
        const rem = (n - 1) % 26;
        col = String.fromCharCode(65 + rem) + col;
        n = Math.floor((n - 1) / 26);
      }
      refs.push(`${col}${y + 1}`);
    }
  }
  return refs;
}

function tokenizeArithmetic(expr: string) {
  const tokens: string[] = [];
  let i = 0;
  while (i < expr.length) {
    const ch = expr[i];
    if (/\s/.test(ch)) { i += 1; continue; }
    if ('+-*/()'.includes(ch)) {
      tokens.push(ch);
      i += 1;
      continue;
    }
    if (/[0-9.]/.test(ch)) {
      let j = i + 1;
      while (j < expr.length && /[0-9.]/.test(expr[j])) j += 1;
      tokens.push(expr.slice(i, j));
      i = j;
      continue;
    }
    throw new Error('invalid token');
  }
  return tokens;
}

function evaluateArithmetic(expr: string) {
  const tokens = tokenizeArithmetic(expr);
  let pos = 0;
  const peek = () => tokens[pos];
  const take = () => tokens[pos++];

  const parsePrimary = (): number => {
    const token = take();
    if (token === '(') {
      const value = parseExpr();
      if (take() !== ')') throw new Error('unbalanced');
      return value;
    }
    if (token === '+') return parsePrimary();
    if (token === '-') return -parsePrimary();
    if (token == null || !/^\d+(\.\d+)?$|^\.\d+$/.test(token)) throw new Error('number');
    const num = Number(token);
    if (!Number.isFinite(num)) throw new Error('number');
    return num;
  };

  const parseTerm = (): number => {
    let value = parsePrimary();
    while (peek() === '*' || peek() === '/') {
      const op = take();
      const right = parsePrimary();
      value = op === '*' ? value * right : value / right;
    }
    return value;
  };

  const parseExpr = (): number => {
    let value = parseTerm();
    while (peek() === '+' || peek() === '-') {
      const op = take();
      const right = parseTerm();
      value = op === '+' ? value + right : value - right;
    }
    return value;
  };

  const value = parseExpr();
  if (pos !== tokens.length) throw new Error('trailing');
  if (!Number.isFinite(value)) throw new Error('result');
  return value;
}

/**
 * Evaluate calculator formulas: cell refs, ranges, SUM(), and + - * / ( ).
 * Independent of jspreadsheet's formula engine so arithmetic stays reliable.
 */
export function evaluateCalcFormula(
  raw: string,
  readCell: (ref: string) => string,
  stack: Set<string> = new Set(),
): number {
  let expr = raw.trim();
  if (expr.startsWith('=')) expr = expr.slice(1).trim();
  if (!expr) return 0;
  expr = expr.replace(/[－−–]/g, '-');

  const resolveRef = (ref: string): number => {
    const key = ref.toUpperCase();
    if (stack.has(key)) throw new Error('cycle');
    const next = new Set(stack);
    next.add(key);
    const cell = String(readCell(key) ?? '').trim();
    if (!cell) return 0;
    if (cell.startsWith('=')) return evaluateCalcFormula(cell, readCell, next);
    const num = parseNumericInput(cell);
    if (num == null) throw new Error('cell');
    return num;
  };

  // SUM(A1:A3) / SUM(A1,A2)
  expr = expr.replace(/SUM\s*\(([^()]*)\)/gi, (_all, inner: string) => {
    const parts = String(inner).split(',').map(part => part.trim()).filter(Boolean);
    const values: number[] = [];
    for (const part of parts) {
      const range = /^(\$?[A-Z]+\$?\d+)\s*:\s*(\$?[A-Z]+\$?\d+)$/i.exec(part);
      if (range) {
        const refs = expandRange(range[1], range[2]);
        if (!refs) throw new Error('range');
        for (const ref of refs) values.push(resolveRef(ref));
        continue;
      }
      if (/^\$?[A-Z]+\$?\d+$/i.test(part)) {
        values.push(resolveRef(part));
        continue;
      }
      values.push(evaluateCalcFormula(part, readCell, stack));
    }
    return String(values.reduce((sum, n) => sum + n, 0));
  });

  // Bare ranges act as sums: A7:A8
  expr = expr.replace(/(\$?[A-Z]+\$?\d+)\s*:\s*(\$?[A-Z]+\$?\d+)/gi, (_all, a, b) => {
    const refs = expandRange(a, b);
    if (!refs) throw new Error('range');
    return `(${refs.map(ref => resolveRef(ref)).join('+') || '0'})`;
  });

  expr = expr.replace(/\$?[A-Z]+\$?\d+/gi, ref => String(resolveRef(ref)));

  if (/[A-Za-z]/.test(expr)) throw new Error('ident');
  return evaluateArithmetic(expr);
}

/** Flatten leftover engine results when a caller still uses executeFormula. */
export function coerceFormulaResult(value: unknown): number | string {
  if (typeof value === 'number') return Number.isFinite(value) ? value : '#NUM';
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (/^#/i.test(trimmed)) return trimmed === '#ERROR' ? '#ERR' : trimmed;
    const num = parseNumericInput(trimmed);
    return num == null ? '#ERR' : num;
  }
  if (Array.isArray(value)) {
    const nums = value
      .flat(Infinity)
      .map(item => (typeof item === 'number' ? item : parseNumericInput(String(item ?? ''))))
      .filter((item): item is number => item != null && Number.isFinite(item));
    if (!nums.length) return '#ERR';
    return nums.reduce((sum, item) => sum + item, 0);
  }
  if (value == null || value === '') return 0;
  const num = Number(value);
  return Number.isFinite(num) ? num : '#ERR';
}

export function applyRef(formula: string, label: string, extend: boolean) {
  if (extend) {
    const next = formula.replace(/(\$?[A-Z]+\$?\d+)(?::\$?[A-Z]+\$?\d+)?\s*$/i, `$1:${label}`);
    // `=` + click + Shift+click yields =A7:A8; wrap SUM so the range actually adds.
    if (/^=\s*\$?[A-Z]+\$?\d+:\$?[A-Z]+\$?\d+\s*$/i.test(next)) {
      return `=SUM(${next.slice(1).trim()})`;
    }
    return next;
  }
  if (/[+\-*/(:,]\s*$/.test(formula) || /^=\s*$/.test(formula)) return formula + label;
  if (/\$?[A-Z]+\$?\d+(?::\$?[A-Z]+\$?\d+)?\s*$/i.test(formula)) {
    return formula.replace(/\$?[A-Z]+\$?\d+(?::\$?[A-Z]+\$?\d+)?\s*$/i, label);
  }
  return formula + label;
}
