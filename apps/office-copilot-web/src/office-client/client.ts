import { remoteToken } from '../remote/client';

const TOKEN_KEY = 'office-token';

function errorMessage(data: any, status: number) {
  if (typeof data?.error === 'string') return data.error;
  if (typeof data?.detail === 'string') return data.detail;
  if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
    const first = data.detail[0];
    const field = Array.isArray(first.loc) ? first.loc[first.loc.length - 1] : '';
    if (field === 'password' && first.type === 'string_too_short') return '密码至少 6 位。';
    if (field === 'email' && (first.type === 'missing' || first.type === 'string_too_short')) return '请填写邮箱。';
    if (field === 'boxes') return '选区过大（高亮块过多），请缩小选区后重试。';
    if (field === 'content' && String(first.type || '').includes('too_long')) return '批注内容过长，请缩短后再保存。';
    if (first.type === 'missing') return '请填写完整信息。';
    return first.msg;
  }
  return `HTTP ${status}`;
}

export class AuthError extends Error {
  constructor(message = '请先登录。') { super(message); this.name = 'AuthError'; }
}

export type PdfFileProgress = {
  loaded: number;
  total: number | null;
  source: 'network' | 'cache';
};

export type PdfFileOptions = {
  revision?: number;
  /** 列表里的 size，Content-Length 缺失时用作进度总量。 */
  expectedSize?: number | null;
  onProgress?: (progress: PdfFileProgress) => void;
};

function token() {
  return localStorage.getItem(TOKEN_KEY);
}

async function readBody(
  response: Response,
  expectedSize: number | null | undefined,
  onChunk: (loaded: number, total: number | null) => void,
): Promise<ArrayBuffer> {
  const lengthHeader = Number(response.headers.get('Content-Length'));
  const total = Number.isFinite(lengthHeader) && lengthHeader > 0
    ? lengthHeader
    : (expectedSize && expectedSize > 0 ? expectedSize : null);
  if (!response.body) {
    const bytes = await response.arrayBuffer();
    onChunk(bytes.byteLength, total ?? bytes.byteLength);
    return bytes;
  }
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let loaded = 0;
  onChunk(0, total);
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value) {
      chunks.push(value);
      loaded += value.byteLength;
      onChunk(loaded, total);
    }
  }
  const bytes = new Uint8Array(loaded);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  if (total === null) onChunk(loaded, loaded);
  return bytes.buffer;
}

type PdfInflight = {
  promise: Promise<ArrayBuffer | null>;
  waiters: Set<PdfFileOptions>;
};

const pdfInflight = new Map<string, PdfInflight>();
/** 已下载的 PDF 字节，按 id:revision 复用，切换回来时直接打开。 */
const pdfBytesCache = new Map<string, ArrayBuffer>();
const PDF_CACHE_LIMIT = 8;

function pdfCacheKey(id: string, revision?: number) {
  return `${id}:${revision ?? 0}`;
}

function clonePdfBuffer(data: ArrayBuffer) {
  return data.slice(0);
}

function rememberPdfBytes(id: string, revision: number | undefined, data: ArrayBuffer) {
  const key = pdfCacheKey(id, revision);
  if (!pdfBytesCache.has(key) && pdfBytesCache.size >= PDF_CACHE_LIMIT) {
    const oldest = pdfBytesCache.keys().next().value;
    if (oldest) pdfBytesCache.delete(oldest);
  }
  pdfBytesCache.set(key, clonePdfBuffer(data));
}

function cachedPdfBytes(id: string, revision?: number) {
  const hit = pdfBytesCache.get(pdfCacheKey(id, revision));
  return hit ? clonePdfBuffer(hit) : null;
}

export function clearPdfFileCache(id?: string) {
  if (!id) {
    pdfBytesCache.clear();
    return;
  }
  for (const key of [...pdfBytesCache.keys()]) {
    if (key.startsWith(`${id}:`)) pdfBytesCache.delete(key);
  }
}

async function fetchPdfFile(id: string, waiters: Set<PdfFileOptions>): Promise<ArrayBuffer | null> {
  const expectedSize = [...waiters].map(item => item.expectedSize).find(item => item != null && item > 0);
  const revision = [...waiters].map(item => item.revision).find(item => item != null);
  const cached = cachedPdfBytes(id, revision);
  if (cached) {
    for (const waiter of waiters) {
      waiter.onProgress?.({ loaded: cached.byteLength, total: cached.byteLength, source: 'cache' });
    }
    return cached;
  }
  let response: Response;
  try {
    response = await office.request(`/assets/${id}/file`, { cache: 'no-store' });
  } catch (e) {
    if (e instanceof AuthError) throw e;
    throw new Error('无法连接工作区服务，请检查 office-backend 是否启动。');
  }
  if (response.status === 404) return null;
  if (!response.ok) {
    let data: any = {};
    try { data = await response.json(); } catch { /* ignore */ }
    throw new Error(data.error || `HTTP ${response.status}`);
  }
  const bytes = await readBody(response, expectedSize, (loaded, total) => {
    for (const waiter of waiters) waiter.onProgress?.({ loaded, total, source: 'network' });
  });
  rememberPdfBytes(id, revision, bytes);
  return clonePdfBuffer(bytes);
}

function officeApiBase() {
  const desktop = typeof window !== 'undefined' ? window.youju?.officeApiBase : '';
  if (desktop) return desktop.replace(/\/$/, '');
  return '/office';
}

/** 大 PDF 用这个地址按页拉取，请求头与普通接口一致。 */
export function pdfFileRequest(id: string, revision?: number) {
  const headers: Record<string, string> = {};
  const current = token();
  if (current) headers.Authorization = `Bearer ${current}`;
  const remote = remoteToken();
  if (remote) headers['X-Remote-Token'] = remote;
  const query = revision == null ? '' : `?revision=${revision}`;
  return { url: `${officeApiBase()}/assets/${id}/file${query}`, headers };
}

export const office = {
  token,
  signedIn: () => Boolean(token()),
  setToken(value: string | null) {
    if (value) localStorage.setItem(TOKEN_KEY, value);
    else localStorage.removeItem(TOKEN_KEY);
  },
  async request(path: string, init: RequestInit = {}) {
    const headers = new Headers(init.headers);
    const current = token();
    if (current) headers.set('Authorization', `Bearer ${current}`);
    const remote = remoteToken();
    if (remote) headers.set('X-Remote-Token', remote);
    const response = await fetch(`${officeApiBase()}${path}`, { ...init, headers });
    if (response.status === 401) {
      this.setToken(null);
      throw new AuthError();
    }
    return response;
  },
  async json<T = any>(path: string, init: RequestInit = {}): Promise<T> {
    const headers = new Headers(init.headers);
    if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }
    let response: Response;
    try {
      response = await this.request(path, { ...init, headers });
    } catch (e) {
      if (e instanceof AuthError) throw e;
      throw new Error('无法连接工作区服务，请检查 office-backend 是否启动。');
    }
    let data: any = {};
    const text = await response.text();
    if (text) {
      try { data = JSON.parse(text); } catch { throw new Error('工作区服务返回了无法解析的响应。'); }
    }
    if (!response.ok) throw Object.assign(new Error(errorMessage(data, response.status)), { status: response.status });
    return data as T;
  },
  async download(path: string, fallbackName: string) {
    let response: Response;
    try { response = await this.request(path); }
    catch (e) {
      if (e instanceof AuthError) throw e;
      throw new Error('无法连接工作区服务，请检查 office-backend 是否启动。');
    }
    if (!response.ok) {
      let data: any = {};
      try { data = JSON.parse(await response.text()); } catch { /* ignore */ }
      throw new Error(errorMessage(data, response.status));
    }
    const blob = await response.blob();
    const header = response.headers.get('Content-Disposition') || '';
    const match = /filename="([^"]+)"/.exec(header);
    const name = match?.[1] || fallbackName;
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = name;
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  },
  async file(id: string, revisionOrOpts?: number | PdfFileOptions, maybeOpts?: PdfFileOptions) {
    const opts: PdfFileOptions = typeof revisionOrOpts === 'number'
      ? { ...(maybeOpts || {}), revision: revisionOrOpts }
      : (revisionOrOpts || {});
    const key = pdfCacheKey(id, opts.revision);
    let entry = pdfInflight.get(key);
    if (!entry) {
      const waiters = new Set<PdfFileOptions>([opts]);
      const promise = fetchPdfFile(id, waiters).finally(() => {
        if (pdfInflight.get(key)?.promise === promise) pdfInflight.delete(key);
      });
      entry = { promise, waiters };
      pdfInflight.set(key, entry);
      return promise;
    }
    entry.waiters.add(opts);
    try {
      return await entry.promise;
    } finally {
      entry.waiters.delete(opts);
    }
  },
  upload<T extends { id?: string; revision?: number } = { id: string; revision: number }>(
    id: string,
    file: File,
    onProgress?: (progress: PdfFileProgress) => void,
  ) {
    clearPdfFileCache(id);
    const body = new FormData();
    body.append('file', file);
    return new Promise<T>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('PUT', `${officeApiBase()}/assets/${id}/file`);
      const current = token();
      if (current) xhr.setRequestHeader('Authorization', `Bearer ${current}`);
      const remote = remoteToken();
      if (remote) xhr.setRequestHeader('X-Remote-Token', remote);
      xhr.upload.onprogress = (event) => {
        if (!onProgress) return;
        const total = event.lengthComputable && event.total > 0 ? event.total : file.size;
        onProgress({ loaded: event.loaded, total, source: 'network' });
      };
      xhr.onerror = () => reject(new Error('无法连接工作区服务，请检查 office-backend 是否启动。'));
      xhr.onload = () => {
        if (xhr.status === 401) {
          this.setToken(null);
          reject(new AuthError());
          return;
        }
        let data: any = {};
        if (xhr.responseText) {
          try { data = JSON.parse(xhr.responseText); }
          catch { reject(new Error('工作区服务返回了无法解析的响应。')); return; }
        }
        if (xhr.status < 200 || xhr.status >= 300) {
          reject(new Error(errorMessage(data, xhr.status)));
          return;
        }
        resolve(data as T);
      };
      onProgress?.({ loaded: 0, total: file.size, source: 'network' });
      xhr.send(body);
    });
  },
  async stream(path: string, body: unknown, onEvent: (event: Record<string, any>) => void) {
    const headers = new Headers({ 'Content-Type': 'application/json' });
    let response: Response;
    try {
      response = await this.request(path, { method: 'POST', headers, body: JSON.stringify(body) });
    } catch (e) {
      if (e instanceof AuthError) throw e;
      throw new Error('无法连接工作区服务，请检查 office-backend 是否启动。');
    }
    if (!response.ok) {
      let data: any = {};
      const text = await response.text();
      if (text) {
        try { data = JSON.parse(text); } catch { /* ignore */ }
      }
      throw new Error(errorMessage(data, response.status));
    }
    if (!response.body) throw new Error('模型没有返回内容。');
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const chunks = buffer.split('\n\n');
      buffer = chunks.pop() || '';
      for (const chunk of chunks) {
        const line = chunk.split('\n').find(item => item.startsWith('data: '));
        if (!line) continue;
        const event = JSON.parse(line.slice(6));
        if (event.type === 'error') throw new Error(event.error || '模型请求失败。');
        onEvent(event);
      }
    }
  },
};
