/**
 * 极简 Canvas 2D 绘图（标的详情页用）
 *
 * 只画一种图：上半部分收盘价折线 + 渐变面积，下半部分主力净流入柱状。
 * 不引第三方图表库 —— 小程序包体宝贵，且这里的需求就一条曲线一组柱。
 */

const COLORS = {
  line: '#4c8dff',
  areaTop: 'rgba(76, 141, 255, 0.28)',
  areaBottom: 'rgba(76, 141, 255, 0.02)',
  up: '#ff453a',
  down: '#30d158',
  grid: 'rgba(255,255,255,0.06)',
  axis: '#5f6b7f'
};

function queryCanvas(page, selector) {
  return new Promise(function (resolve) {
    wx.createSelectorQuery()
      .in(page)
      .select(selector)
      .fields({ node: true, size: true })
      .exec(function (res) {
        resolve(res && res[0] ? res[0] : null);
      });
  });
}

function pixelRatio() {
  try {
    if (wx.getWindowInfo) return wx.getWindowInfo().pixelRatio || 2;
  } catch (e) {}
  try {
    return wx.getSystemInfoSync().pixelRatio || 2;
  } catch (e) {
    return 2;
  }
}

/**
 * 绘制「价格折线 + 资金柱状」组合图
 * @param {object} page 页面实例（用于选择器作用域）
 * @param {string} selector 如 '#detailChart'
 * @param {object} opts { rows: [{date, close, main_net_yi}], upColor, downColor }
 */
async function drawFlowChart(page, selector, opts) {
  const box = await queryCanvas(page, selector);
  if (!box || !box.node) return;
  const canvas = box.node;
  const ctx = canvas.getContext('2d');
  const dpr = pixelRatio();
  const w = box.width;
  const h = box.height;
  if (!w || !h) return;

  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);

  const rows = (opts && opts.rows) || [];
  if (rows.length < 2) return;

  const padL = 6;
  const padR = 6;
  const padT = 8;
  const gap = 14;
  const priceH = Math.round((h - padT - gap) * 0.62);
  const flowTop = padT + priceH + gap;
  const flowH = h - flowTop - 4;
  const innerW = w - padL - padR;

  const closes = rows.map(function (r) {
    return Number(r.close) || 0;
  });
  let maxP = Math.max.apply(null, closes);
  let minP = Math.min.apply(null, closes);
  if (maxP === minP) {
    maxP += 0.01;
    minP -= 0.01;
  }
  const padP = (maxP - minP) * 0.12;
  maxP += padP;
  minP -= padP;

  const xAt = function (i) {
    return padL + (innerW * i) / (rows.length - 1);
  };
  const yAt = function (v) {
    return padT + priceH - ((v - minP) / (maxP - minP)) * priceH;
  };

  // 网格
  ctx.strokeStyle = COLORS.grid;
  ctx.lineWidth = 1;
  for (let g = 0; g < 3; g++) {
    const y = padT + (priceH * g) / 2;
    ctx.beginPath();
    ctx.moveTo(padL, y);
    ctx.lineTo(w - padR, y);
    ctx.stroke();
  }

  // 面积
  const grad = ctx.createLinearGradient(0, padT, 0, padT + priceH);
  grad.addColorStop(0, COLORS.areaTop);
  grad.addColorStop(1, COLORS.areaBottom);
  ctx.beginPath();
  ctx.moveTo(xAt(0), yAt(closes[0]));
  for (let i = 1; i < closes.length; i++) ctx.lineTo(xAt(i), yAt(closes[i]));
  ctx.lineTo(xAt(closes.length - 1), padT + priceH);
  ctx.lineTo(xAt(0), padT + priceH);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();

  // 折线
  ctx.beginPath();
  ctx.moveTo(xAt(0), yAt(closes[0]));
  for (let j = 1; j < closes.length; j++) ctx.lineTo(xAt(j), yAt(closes[j]));
  ctx.strokeStyle = COLORS.line;
  ctx.lineWidth = 1.6;
  ctx.lineJoin = 'round';
  ctx.stroke();

  // 末点
  ctx.beginPath();
  ctx.arc(xAt(closes.length - 1), yAt(closes[closes.length - 1]), 2.6, 0, Math.PI * 2);
  ctx.fillStyle = COLORS.line;
  ctx.fill();

  // 资金柱
  const flows = rows.map(function (r) {
    return Number(r.main_net_yi) || 0;
  });
  let maxAbs = 0;
  flows.forEach(function (v) {
    maxAbs = Math.max(maxAbs, Math.abs(v));
  });
  if (maxAbs > 0) {
    const zeroY = flowTop + flowH / 2;
    ctx.strokeStyle = COLORS.grid;
    ctx.beginPath();
    ctx.moveTo(padL, zeroY);
    ctx.lineTo(w - padR, zeroY);
    ctx.stroke();

    const barW = Math.max(1.5, innerW / rows.length - 2);
    for (let k = 0; k < flows.length; k++) {
      const v = flows[k];
      const bh = (Math.abs(v) / maxAbs) * (flowH / 2 - 2);
      const x = xAt(k) - barW / 2;
      ctx.fillStyle = v >= 0 ? COLORS.up : COLORS.down;
      if (v >= 0) ctx.fillRect(x, zeroY - bh, barW, bh);
      else ctx.fillRect(x, zeroY, barW, bh);
    }
  }

  // 首尾日期
  ctx.fillStyle = COLORS.axis;
  ctx.font = '10px sans-serif';
  ctx.textBaseline = 'bottom';
  ctx.textAlign = 'left';
  ctx.fillText(String(rows[0].date || '').slice(5), padL, h - 0.5);
  ctx.textAlign = 'right';
  ctx.fillText(String(rows[rows.length - 1].date || '').slice(5), w - padR, h - 0.5);
}

module.exports = { drawFlowChart: drawFlowChart };
