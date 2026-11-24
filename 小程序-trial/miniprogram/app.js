/**
 * 游龙 Agent 小程序 · 应用入口
 *
 * 改造后这里几乎没有启动逻辑了：
 *   - 不再 wx.cloud.init（没有云开发中转）
 *   - 不再拉 /api/config（没有自建后端）
 *   - 不再判断登录态（没有账号体系，数据全在本地）
 *
 * 保留 ready() / reload() 是因为页面里都在 `await app.ready()`，
 * 现在它立即返回本地配置对象，页面代码不用改。
 */
const { APP_NAME, VERSION } = require('./config/index');
const em = require('./services/eastmoney');

App({
  globalData: {
    /** 最近一次进入的标的（供 AI 追问时带上下文） */
    focusSymbol: '',
    /** 首页快捷提问交给 chat 页（switchTab 不能带参） */
    pendingQuestion: ''
  },

  onLaunch() {
    // 配置是本地常量，直接给；ready() 保持 Promise 形状以免页面改动
    this._config = {
      app_name: APP_NAME,
      version: VERSION,
      /** 本地版没有账号体系 */
      auth_enabled: false,
      user: null,
      /** 本地规则引擎，不调用大模型 */
      llm_enabled: false,
      data_source: '东方财富 / 腾讯行情'
    };
    this.bootPromise = Promise.resolve(this._config);
  },

  /** 页面里 `await app.ready()` 拿配置 */
  ready() {
    if (!this.bootPromise) this.bootPromise = Promise.resolve(this._config);
    return this.bootPromise;
  },

  /** 兼容旧调用：重新取一次交易时段状态 */
  reload() {
    this.bootPromise = Promise.resolve(this._config);
    return this.bootPromise;
  },

  /** 交易时段（本地按 A 股时间判断，只用于文案与刷新频率） */
  isTrading() {
    return em.isTrading();
  },

  /** 当前时段中文名：盘前 / 盘中 / 午间 / 盘后 / 休市 */
  sessionLabel() {
    return em.sessionLabel();
  }
});
