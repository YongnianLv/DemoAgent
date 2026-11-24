/* 通用工具：数值清洗、交易时段、缓存、日期格式化 */

export const UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 ' +
  '(KHTML, like Gecko) Chrome/120.0 Safari/537.36';

/** 宽松数字解析：支持 "1,234"、"3.2%"、"1.2亿"、"--" */
export function num(v, fallback = 0) {
  if (v === null || v === undefined) return fallback;
  if (typeof v === 'number') return Number.isFinite(v) ? v : fallback;
  const s = String(v).replace(/[,%]/g, '').trim();
  if (!s || s === '-' || s === '--') return fallback;
  const n = Number(s);
  return Number.isFinite(n) ? n : fallback;
}

export function round(v, digits = 2) {
  const n = Number(v);
  if (!Number.isFinite(n)) return 0;
  const p = 10 ** digits;
  return Math.round(n * p) / p;
}

/** 沪深时间（UTC+8） */
export function cnNow(now = Date.now()) {
  return new Date(now + 8 * 3600 * 1000);
}

export function pad2(n) {
  return String(n).padStart(2, '0');
}

export function cnDate(now = Date.now()) {
  const d = cnNow(now);
  return `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())}`;
}

export function cnTime(now = Date.now()) {
  const d = cnNow(now);
  return `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}`;
}

/** 交易时段：pre 盘前 / live 盘中 / post 盘后 */
export function sessionInfo(now = Date.now()) {
  const d = cnNow(now);
  const day = d.getUTCDay();
  const mins = d.getUTCHours() * 60 + d.getUTCMinutes();
  const weekday = day >= 1 && day <= 5;
  let phase = 'post';
  let label = '盘后';
  if (weekday) {
    if (mins >= 555 && mins < 570) {
      phase = 'pre';
      label = '集合竞价';
    } else if (mins < 555) {
      phase = 'pre';
      label = '盘前';
    } else if (mins >= 570 && mins <= 690) {
      phase = 'live';
      label = '盘中';
    } else if (mins > 690 && mins < 780) {
      phase = 'live';
      label = '午间休市';
    } else if (mins >= 780 && mins <= 900) {
      phase = 'live';
      label = '盘中';
    } else {
      phase = 'post';
      label = '盘后';
    }
  } else {
    phase = 'post';
    label = '休市';
  }
  return { phase, label, date: cnDate(now), time: cnTime(now) };
}

/* ---------------- TTL 缓存（进程内，单实例足够） ---------------- */

const cacheStore = new Map();

/**
 * @param {string} key
 * @param {number} ttlMs
 * @param {() => Promise<any>} loader
 * @param {boolean} force
 */
export async function cached(key, ttlMs, loader, force = false) {
  const now = Date.now();
  const hit = cacheStore.get(key);
  if (!force && hit?.value !== undefined && now - hit.at < ttlMs) {
    return hit.value;
  }
  if (hit?.pending) return hit.pending;
  const pending = Promise.resolve()
    .then(loader)
    .then((value) => {
      cacheStore.set(key, { at: Date.now(), value });
      return value;
    })
    .catch((err) => {
      if (hit?.value !== undefined) {
        cacheStore.set(key, { at: hit.at, value: hit.value });
      } else {
        cacheStore.delete(key);
      }
      throw err;
    });
  cacheStore.set(key, { ...(hit || {}), pending });
  return pending;
}

export function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** 限制并发执行 */
export async function mapLimit(items, limit, worker) {
  const list = [...items];
  const results = new Array(list.length);
  let cursor = 0;
  const runners = Array.from({ length: Math.min(limit, list.length) }, async () => {
    while (cursor < list.length) {
      const index = cursor;
      cursor += 1;
      try {
        results[index] = { status: 'fulfilled', value: await worker(list[index], index) };
      } catch (error) {
        results[index] = { status: 'rejected', reason: error };
      }
    }
  });
  await Promise.all(runners);
  return results;
}
