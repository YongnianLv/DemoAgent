/* ==========================================================================
 * 游龙 Agent v3 · DOM 小工具
 * 只用两件事：转义（安全）+ 模板拼装（可读）。不引入任何框架。
 * ========================================================================== */

/** HTML 转义：任何把服务端/第三方数据拼进 innerHTML 的地方必须先过它 */
export const esc = (v) => String(v == null ? '' : v)
  .replace(/&/g, '&amp;')
  .replace(/</g, '&lt;')
  .replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;')
  .replace(/'/g, '&#39;');

/** 属性值（URL 场景）：拒绝 javascript: 等危险协议 */
export const safeUrl = (u) => {
  const s = String(u || '').trim();
  return /^https?:\/\//i.test(s) ? s : '';
};

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

/** 创建元素并挂载 */
export function el(tag, attrs = {}, html = '') {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k === 'dataset') Object.assign(node.dataset, v);
    else if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2).toLowerCase(), v);
    else node.setAttribute(k, v);
  }
  if (html) node.innerHTML = html;
  return node;
}

/** 事件委托：容器上挂一个监听，按 selector 分发 */
export function delegate(root, type, selector, handler) {
  root.addEventListener(type, (e) => {
    const target = e.target.closest(selector);
    if (target && root.contains(target)) handler(e, target);
  });
}

/** 触觉反馈（Android 有效；iOS 无 API，静默忽略） */
export function haptic(ms = 8) {
  try { navigator.vibrate && navigator.vibrate(ms); } catch (e) { /* noop */ }
}

/** 下一帧 */
export const nextFrame = () => new Promise((r) => requestAnimationFrame(() => r()));

/** 延迟 */
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** 数字变化滚动动画（轻量，避免引入库） */
export function animateNumber(node, from, to, { duration = 420, format = (v) => String(v) } = {}) {
  if (!node) return;
  if (!Number.isFinite(from) || !Number.isFinite(to) || from === to) {
    node.textContent = format(to);
    return;
  }
  const start = performance.now();
  const tick = (now) => {
    const p = Math.min((now - start) / duration, 1);
    const eased = 1 - Math.pow(1 - p, 3);
    node.textContent = format(from + (to - from) * eased);
    if (p < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}
