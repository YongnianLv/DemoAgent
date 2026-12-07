/* ==========================================================================
 * 游龙 Agent v3 · 全局状态
 * 只放「跨页面共享」的东西：当前 tab、用户、配置、当前聚焦标的。
 * 页面私有数据一律留在页面模块内部，不进这里。
 * ========================================================================== */

const listeners = new Map();

export const store = {
  state: {
    tab: 'home',
    /** 二级页栈：[{ name, title, params }] */
    stack: [],
    user: null,
    authEnabled: false,
    config: {},
    /** Agent 对话的页面上下文 */
    context: { page: 'home', symbol: '' },
  },

  get(key) {
    return this.state[key];
  },

  /** 合并写入并通知订阅者 */
  set(patch) {
    const changed = [];
    for (const [k, v] of Object.entries(patch)) {
      if (this.state[k] !== v) {
        this.state[k] = v;
        changed.push(k);
      }
    }
    if (changed.length) this.emit('change', { keys: changed, state: this.state });
  },

  on(event, fn) {
    if (!listeners.has(event)) listeners.set(event, new Set());
    listeners.get(event).add(fn);
    return () => listeners.get(event)?.delete(fn);
  },

  emit(event, payload) {
    listeners.get(event)?.forEach((fn) => {
      try { fn(payload); } catch (e) { console.error('[store]', e); }
    });
  },
};

/** 页面上下文：Agent 需要知道「用户正在看什么」 */
export function setContext(page, symbol = undefined) {
  store.state.context = {
    page,
    symbol: symbol === undefined ? store.state.context.symbol : symbol,
  };
}

export function getContext() {
  return { ...store.state.context };
}
