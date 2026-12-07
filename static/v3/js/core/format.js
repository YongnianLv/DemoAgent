/* ==========================================================================
 * 游龙 Agent v3 · 格式化工具
 * 所有「数字 → 展示字符串」的逻辑集中在这里，页面不各写一套。
 * A 股规范：正数=涨=红，负数=跌=绿（颜色类名由 cls() 统一给出）。
 * ========================================================================== */

/** 空值安全的数字转换 */
export const n = (v, fallback = 0) => {
  const x = Number(v);
  return Number.isFinite(x) ? x : fallback;
};

/** 是否有效数字（null/undefined/NaN/'' 都算无效） */
export const has = (v) => v !== null && v !== undefined && v !== '' && Number.isFinite(Number(v));

/** 涨跌方向 class：up / down / flat */
export const cls = (v) => {
  if (!has(v)) return 'flat';
  const x = Number(v);
  return x > 0 ? 'up' : x < 0 ? 'down' : 'flat';
};

/** 百分比：23.456 → "23.46%" */
export const pct = (v, { sign = false, digits = 2 } = {}) => {
  if (!has(v)) return '--';
  const x = Number(v);
  return (sign && x > 0 ? '+' : '') + x.toFixed(digits) + '%';
};

/** 价格：保留小数位，整数位用千分位 */
export const price = (v, digits) => {
  if (!has(v)) return '--';
  const x = Number(v);
  const d = digits !== undefined ? digits : (Math.abs(x) < 10 ? 3 : 2);
  return x.toLocaleString('zh-CN', { minimumFractionDigits: d, maximumFractionDigits: d });
};

/** 金额（元）→ 亿/万，用于资金流 */
export const money = (v, { unit = 'auto', digits = 2 } = {}) => {
  if (!has(v)) return '--';
  const x = Number(v);
  if (unit === '亿' || (unit === 'auto' && Math.abs(x) >= 1e8)) return (x / 1e8).toFixed(digits) + '亿';
  if (unit === '万' || (unit === 'auto' && Math.abs(x) >= 1e4)) return (x / 1e4).toFixed(1) + '万';
  return x.toFixed(0);
};

/** 已经是「亿」单位的数字，带正负号 */
export const yi = (v, digits = 2) => {
  if (!has(v)) return '--';
  const x = Number(v);
  return (x > 0 ? '+' : '') + x.toFixed(digits);
};

/** 大整数缩写：12345 → 1.2万 */
export const compact = (v) => {
  if (!has(v)) return '--';
  const x = Number(v);
  if (Math.abs(x) >= 1e8) return (x / 1e8).toFixed(1) + '亿';
  if (Math.abs(x) >= 1e4) return (x / 1e4).toFixed(1) + '万';
  return String(Math.round(x));
};

/** 时间：只取 HH:MM */
export const hhmm = (v) => {
  if (!v) return '--';
  const s = String(v);
  const m = s.match(/(\d{2}):(\d{2})/);
  return m ? `${m[1]}:${m[2]}` : s.slice(0, 5);
};

/** 日期：2026-10-23 09:31:00 → 10-23 09:31 */
export const dateTime = (v) => {
  if (!v) return '--';
  const s = String(v).replace('T', ' ');
  return s.length >= 16 ? s.slice(5, 16) : s;
};

/** 相对时间：刚刚 / 3分钟前 / 2小时前 */
export const ago = (v) => {
  if (!v) return '';
  const t = new Date(String(v).replace(' ', 'T')).getTime();
  if (!Number.isFinite(t)) return '';
  const diff = (Date.now() - t) / 1000;
  if (diff < 0) return '';
  if (diff < 60) return '刚刚';
  if (diff < 3600) return Math.floor(diff / 60) + '分钟前';
  if (diff < 86400) return Math.floor(diff / 3600) + '小时前';
  return Math.floor(diff / 86400) + '天前';
};

/** 代码 → 市场标签 */
export const marketOf = (code) => {
  const c = String(code || '').toLowerCase();
  if (c.startsWith('us')) return '美股';
  if (c.startsWith('hk')) return '港股';
  if (/^(sh|sz)\d/.test(c)) return 'A股';
  if (/^\d{6}$/.test(c)) return c.startsWith('6') ? '沪' : c.startsWith('0') || c.startsWith('3') ? '深' : 'A股';
  return '';
};

/** 今日是否交易日（仅用于展示「休市」提示，精确判断交给后端） */
export const weekdayCN = () => '日一二三四五六'[new Date().getDay()];

/* ---------- 业务枚举 → 中文 ----------
   后端信号类型是英文常量（kline.py / resonance.py），直接显示对用户不友好。
   新增信号类型时在这里加一行，前端三处（首页/监控/Agent 卡片）自动生效。 */
export const SIG_NAMES = {
  '1h_ma_long': 'K线做多',
  'volume_5m': '5分钟放量',
  'resonance_daily': '日线共振',
  'long': 'K线做多',
  'volume': '放量',
  'resonance': '共振',
};

export const sigName = (t) => SIG_NAMES[t] || t || '信号';

/** 监控池来源 */
export const SRC_NAMES = {
  wencai: '问财',
  hot_stock: '热门资金',
  hot_etf: '热门ETF',
  hibor: '研报',
  custom: '自定义',
};

export const srcName = (s) => SRC_NAMES[s] || s;
