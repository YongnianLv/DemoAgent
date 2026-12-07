/* ==========================================================================
 * 游龙 Agent v3 · 请求层
 * 所有网络请求的唯一出口：统一超时、统一 401 处理、统一错误文案。
 * 页面不允许直接 fetch —— 否则登录过期、超时、错误提示会各写一套。
 * ========================================================================== */

export class ApiError extends Error {
  constructor(message, { status = 0, code = '', payload = null } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.payload = payload;
  }
}

/** 认证过期时广播，由 main.js 统一弹登录页 */
export const AUTH_EVENT = 'yl:auth-expired';

/* ==========================================================================
 * 后端地址
 *
 * 通过 Flask 访问时前端与接口同源，base 为空即可（保持原来的相对路径）。
 * 前端被托管到独立域名（静态托管 / 网页版）时，接口在另一台机器上，
 * 就必须用绝对地址 —— 由 index.html 注入 window.__YL_API_BASE__ 提供默认值，
 * 用户在设置页改过则优先用 localStorage。
 * ========================================================================== */

export function apiBase() {
  let v = '';
  try {
    v = localStorage.getItem('yl_api_base') || window.__YL_API_BASE__ || '';
  } catch (e) {
    v = window.__YL_API_BASE__ || '';
  }
  return String(v).replace(/\/+$/, '');
}

export function setApiBase(url) {
  const v = String(url || '').trim().replace(/\/+$/, '');
  try {
    if (v) localStorage.setItem('yl_api_base', v);
    else localStorage.removeItem('yl_api_base');
  } catch (e) {}
  return v;
}

function buildUrl(path, params) {
  if (!params) return path;
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === null || v === undefined || v === '') continue;
    qs.append(k, v);
  }
  const s = qs.toString();
  return s ? `${path}${path.includes('?') ? '&' : '?'}${s}` : path;
}

async function request(path, { method = 'GET', body, params, timeout = 20000, signal } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);

  // 外部 signal 与超时 signal 合并：任一触发都中断
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener('abort', () => controller.abort(), { once: true });
  }

  try {
    const res = await fetch(apiBase() + buildUrl(path, params), {
      method,
      credentials: 'include',
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });

    if (res.status === 401) {
      window.dispatchEvent(new CustomEvent(AUTH_EVENT));
      throw new ApiError('登录已过期，请重新登录', { status: 401, code: 'unauthorized' });
    }

    let json = null;
    const text = await res.text();
    try { json = text ? JSON.parse(text) : {}; } catch (e) {
      throw new ApiError('服务返回了非 JSON 内容', { status: res.status });
    }

    if (!res.ok) {
      throw new ApiError(json?.msg || `请求失败（${res.status}）`, {
        status: res.status, code: json?.code || '', payload: json,
      });
    }
    return json;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    if (e.name === 'AbortError') throw new ApiError('请求超时，请检查网络', { code: 'timeout' });
    throw new ApiError(e.message || '网络异常', { code: 'network' });
  } finally {
    clearTimeout(timer);
  }
}

export const api = {
  get: (path, params, opts) => request(path, { params, ...opts }),
  post: (path, body, opts) => request(path, { method: 'POST', body, ...opts }),
  del: (path, params, opts) => request(path, { method: 'DELETE', params, ...opts }),
};

/**
 * 带缓存的 GET：同一 key 在 TTL 内复用结果，避免来回切 tab 重复打接口。
 * 返回 { data, stale }；force=true 强制刷新。
 */
const _cache = new Map();

export async function cachedGet(key, path, params, { ttl = 15000, force = false } = {}) {
  const hit = _cache.get(key);
  const now = Date.now();
  if (!force && hit && now - hit.at < ttl) return hit.data;

  const data = await api.get(path, params);
  _cache.set(key, { at: now, data });
  return data;
}

export function invalidate(prefix = '') {
  for (const k of _cache.keys()) {
    if (!prefix || k.startsWith(prefix)) _cache.delete(k);
  }
}
