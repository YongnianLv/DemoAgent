/* ==========================================================================
 * 游龙 Agent v3 · 图标
 * 统一 24×24 viewBox / stroke 线宽 1.8 / currentColor，
 * 页面里只用 icon('name') 取字符串，避免 SVG 到处复制。
 * ========================================================================== */

const P = (d, extra = '') => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" ${extra}>${d}</svg>`;

export const ICONS = {
  home: P('<path d="M3 10.2 12 3l9 7.2"/><path d="M5 9.5V20a1 1 0 0 0 1 1h4v-6h4v6h4a1 1 0 0 0 1-1V9.5"/>'),
  market: P('<path d="M3 17.5 9 11l4 4 8-8"/><path d="M15 7h6v6"/>'),
  money: P('<path d="M12 3s6 6.2 6 10a6 6 0 1 1-12 0c0-3.8 6-10 6-10Z"/><path d="M9.5 13.5a2.5 2.5 0 0 0 2.5 2.5"/>'),
  monitor: P('<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/><circle cx="12" cy="12" r="8" opacity=".45"/>'),
  sparkles: P('<path d="M12 3.5 13.6 8.4 18.5 10 13.6 11.6 12 16.5 10.4 11.6 5.5 10 10.4 8.4Z"/><path d="M18.5 15.5 19.2 17.3 21 18l-1.8.7-.7 1.8-.7-1.8L16 18l1.8-.7Z"/>'),
  search: P('<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>'),
  chevronRight: P('<path d="m9 5 7 7-7 7"/>'),
  chevronLeft: P('<path d="m15 5-7 7 7 7"/>'),
  arrowLeft: P('<path d="M19 12H5"/><path d="m11 6-6 6 6 6"/>'),
  arrowUpRight: P('<path d="M7 17 17 7"/><path d="M9 7h8v8"/>'),
  send: P('<path d="M4.5 12h15"/><path d="m13 5.5 6.5 6.5-6.5 6.5"/>'),
  refresh: P('<path d="M20 11a8 8 0 1 0-.7 4.5"/><path d="M20 4v7h-7"/>'),
  settings: P('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3H9a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8V9a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1Z"/>'),
  news: P('<path d="M4 5h13a1 1 0 0 1 1 1v12a2 2 0 0 0 2 2H6a2 2 0 0 1-2-2Z"/><path d="M18 9h1a1 1 0 0 1 1 1v9"/><path d="M7.5 8.5h6M7.5 12h6M7.5 15.5h4"/>'),
  backtest: P('<path d="M3 12h4l2.5-6 4 12 2.5-6h5"/>'),
  datacenter: P('<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v6c0 1.7 3.1 3 7 3s7-1.3 7-3V6"/><path d="M5 12v6c0 1.7 3.1 3 7 3s7-1.3 7-3v-6"/>'),
  close: P('<path d="m6 6 12 12M18 6 6 18"/>'),
  check: P('<path d="m4.5 12.5 5 5 10-11"/>'),
  plus: P('<path d="M12 5v14M5 12h14"/>'),
  sliders: P('<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>'),
  sun: P('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5 19 19M19 5l-1.5 1.5M6.5 17.5 5 19"/>'),
  moon: P('<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z"/>'),
  scan: P('<path d="M4 8V5.5A1.5 1.5 0 0 1 5.5 4H8M16 4h2.5A1.5 1.5 0 0 1 20 5.5V8M20 16v2.5a1.5 1.5 0 0 1-1.5 1.5H16M8 20H5.5A1.5 1.5 0 0 1 4 18.5V16"/><path d="M4 12h16"/>'),
  zap: P('<path d="M13 3 5 14h6l-1 7 8-11h-6Z"/>'),
  star: P('<path d="m12 3.5 2.7 5.6 6.1.9-4.4 4.3 1 6.1-5.4-2.9-5.4 2.9 1-6.1L3.2 10l6.1-.9Z"/>'),
  trash: P('<path d="M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13"/><path d="M10 11v6M14 11v6"/>'),
  info: P('<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.8v.2"/>'),
  trendUp: P('<path d="m3 16 6-6 4 4 8-8"/><path d="M15 6h6v6"/>'),
  layers: P('<path d="m12 3 9 5-9 5-9-5Z"/><path d="m3 13 9 5 9-5"/>'),
};

/** 取图标字符串；未知名称返回空串（不抛错，避免一个笔误整页白屏） */
export function icon(name, cls = '') {
  const svg = ICONS[name] || '';
  if (!svg) return '';
  return cls ? svg.replace('<svg ', `<svg class="${cls}" `) : svg;
}
