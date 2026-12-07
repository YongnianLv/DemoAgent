/* ==========================================================================
 * 游龙 Agent v3 · 轻量图表（纯 SVG，无依赖）
 *
 * 为什么不用 ECharts：
 *   1. 1MB 的库只为画 200px 高的折线，移动端首屏代价太高；
 *   2. 实测 canvas 渲染在部分环境会直接崩掉渲染进程（headless/低内存 WebView）；
 *   3. 我们的图表形态很固定（折线、柱、标记点），SVG 几十行就够，还能直接挂 DOM 事件。
 *
 * 坐标系：固定 viewBox，宽度自适应（preserveAspectRatio="none" 会拉伸文字，
 * 所以用 xMidYMid meet + 让容器高度跟随 viewBox 比例控制）。
 * ========================================================================== */

import { esc } from './dom.js';

const fmt = (v, d = 2) => (Number.isFinite(v) ? v.toFixed(d) : '--');

/**
 * 折线 + 可选面积填充。
 * @param {object} o
 * @param {number[]} o.values   数据点（null 会被跳过）
 * @param {string[]} o.labels   x 轴标签（只显示首/中/尾）
 * @param {number} o.height     像素高度
 * @param {string} o.color      线色（CSS 变量值，如 var(--accent)）
 * @param {boolean} o.fill      是否填充面积
 * @returns {string} SVG 字符串
 */
export function lineSVG({ values = [], labels = [], height = 180, color = 'var(--accent)', fill = true, padding = { t: 12, r: 8, b: 18, l: 8 } } = {}) {
  const pts = values.map((v) => (Number.isFinite(Number(v)) ? Number(v) : null));
  const valid = pts.filter((v) => v !== null);
  if (valid.length < 2) return `<div class="empty"><div class="empty-desc">数据不足</div></div>`;

  const W = 360;
  const H = height;
  const innerW = W - padding.l - padding.r;
  const innerH = H - padding.t - padding.b;

  const min = Math.min(...valid);
  const max = Math.max(...valid);
  const span = max - min || 1;

  const xOf = (i) => padding.l + (pts.length === 1 ? innerW / 2 : (i / (pts.length - 1)) * innerW);
  const yOf = (v) => padding.t + innerH - ((v - min) / span) * innerH;

  const segs = [];
  let cur = [];
  pts.forEach((v, i) => {
    if (v === null) { if (cur.length) segs.push(cur); cur = []; return; }
    cur.push([xOf(i), yOf(v)]);
  });
  if (cur.length) segs.push(cur);

  const paths = segs.map((s) => s.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' '));

  const area = fill && paths.length
    ? `<path d="${paths[0]} L${segs[0][segs[0].length - 1][0].toFixed(1)},${(padding.t + innerH).toFixed(1)} L${segs[0][0][0].toFixed(1)},${(padding.t + innerH).toFixed(1)} Z" fill="${color}" opacity=".12"/>`
    : '';

  const xLabels = [0, Math.floor(pts.length / 2), pts.length - 1]
    .filter((i, idx, arr) => arr.indexOf(i) === idx && labels[i])
    .map((i) => `<text x="${xOf(i).toFixed(1)}" y="${H - 4}" fill="var(--text-3)" font-size="9" text-anchor="${i === 0 ? 'start' : i === pts.length - 1 ? 'end' : 'middle'}">${esc(labels[i])}</text>`)
    .join('');

  return `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" preserveAspectRatio="xMidYMid meet" role="img">
      <line x1="${padding.l}" y1="${padding.t + innerH}" x2="${W - padding.r}" y2="${padding.t + innerH}" stroke="var(--separator)" stroke-width="1"/>
      ${area}
      ${paths.map((d) => `<path d="${d}" fill="none" stroke="${color}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/>`).join('')}
      <text x="${padding.l}" y="${padding.t + 8}" fill="var(--text-3)" font-size="9">${fmt(max)}</text>
      <text x="${padding.l}" y="${padding.t + innerH - 2}" fill="var(--text-3)" font-size="9">${fmt(min)}</text>
      ${xLabels}
    </svg>
  `;
}

/**
 * 资金流 B/S 组合图：上半部收盘线，下半部主力净额柱，B/S 三角标记带点击。
 * @param {object} o
 * @param {Array<{date:string,close:number,main_net_yi:number}>} o.rows 旧 → 新
 * @param {Record<string,string>} o.signals {日期: 'B'|'S'|'BS'}
 * @param {number} o.height
 * @returns {string}
 */
export function signalSVG({ rows = [], signals = {}, height = 210 } = {}) {
  const data = rows.filter((r) => Number.isFinite(Number(r.close)));
  if (data.length < 3) return `<div class="empty"><div class="empty-desc">数据不足，无法绘制</div></div>`;

  const W = 360;
  const H = height;
  const padT = 14, padB = 18, padX = 8;
  const innerW = W - padX * 2;
  const splitY = padT + (H - padT - padB) * 0.56;   // 收盘线区间与柱状区间的分界

  const closes = data.map((r) => Number(r.close));
  const flows = data.map((r) => Number(r.main_net_yi || 0));

  const cMin = Math.min(...closes);
  const cMax = Math.max(...closes);
  const cSpan = cMax - cMin || 1;

  const fMax = Math.max(...flows.map(Math.abs), 0.01);

  const xOf = (i) => padX + (i / (data.length - 1)) * innerW;
  const yClose = (v) => padT + ((cMax - v) / cSpan) * (splitY - padT - 6);

  const barTop = splitY + 10;
  const barBottom = H - padB;
  const barMid = (barTop + barBottom) / 2;
  const barHalf = (barBottom - barTop) / 2;
  const barW = Math.max(innerW / data.length * 0.55, 1.2);

  const line = closes.map((v, i) => `${i ? 'L' : 'M'}${xOf(i).toFixed(1)},${yClose(v).toFixed(1)}`).join(' ');

  const bars = data.map((r, i) => {
    const v = Number(r.main_net_yi || 0);
    const h = Math.max((Math.abs(v) / fMax) * barHalf, 0.6);
    const y = v >= 0 ? barMid - h : barMid;
    const color = v >= 0 ? 'var(--up)' : 'var(--down)';
    return `<rect x="${(xOf(i) - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" fill="${color}" opacity=".5" rx="1"/>`;
  }).join('');

  // B/S 标记：三角形 + 字母，挂 data-sig 供点击
  const marks = data.map((r, i) => {
    const m = String(signals[r.date] || '');
    if (!m) return '';
    const hasB = m.includes('B');
    const hasS = m.includes('S');
    const x = xOf(i);
    const y = yClose(Number(r.close));

    const tri = (dir, color, label) => {
      const dy = dir === 'up' ? -9 : 9;
      const ty = y + dy;
      const points = dir === 'up'
        ? `${x},${ty - 4} ${x - 4},${ty + 2} ${x + 4},${ty + 2}`
        : `${x},${ty + 4} ${x - 4},${ty - 2} ${x + 4},${ty - 2}`;
      const textY = dir === 'up' ? ty - 6 : ty + 11;
      return `<polygon points="${points}" fill="${color}"/>` +
        `<text x="${x}" y="${textY}" fill="${color}" font-size="8" font-weight="bold" text-anchor="middle">${label}</text>`;
    };

    return `<g class="sig-hit" data-sig-date="${esc(r.date)}" style="cursor:pointer">
      ${hasB ? tri('down', 'var(--up)', 'B') : ''}
      ${hasS ? tri('up', 'var(--down)', 'S') : ''}
    </g>`;
  }).join('');

  const labelIdx = [0, Math.floor(data.length / 2), data.length - 1]
    .filter((i, idx, arr) => arr.indexOf(i) === idx)
    .map((i) => `<text x="${xOf(i).toFixed(1)}" y="${H - 3}" fill="var(--text-3)" font-size="9"
      text-anchor="${i === 0 ? 'start' : i === data.length - 1 ? 'end' : 'middle'}">${esc(String(data[i].date || '').slice(5))}</text>`)
    .join('');

  return `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" preserveAspectRatio="xMidYMid meet" role="img">
      <line x1="${padX}" y1="${splitY}" x2="${W - padX}" y2="${splitY}" stroke="var(--separator)" stroke-width="1" stroke-dasharray="3 3"/>
      <line x1="${padX}" y1="${barMid.toFixed(1)}" x2="${W - padX}" y2="${barMid.toFixed(1)}" stroke="var(--separator)" stroke-width="1"/>
      ${bars}
      <path d="${line}" fill="none" stroke="var(--accent)" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/>
      ${marks}
      <text x="${padX}" y="${padT - 3}" fill="var(--text-3)" font-size="8">收盘 ${fmt(cMax)}</text>
      <text x="${padX}" y="${splitY - 4}" fill="var(--text-3)" font-size="8">收盘 ${fmt(cMin)}</text>
      ${labelIdx}
    </svg>
  `;
}
