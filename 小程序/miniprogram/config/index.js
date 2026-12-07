/**
 * 全局配置
 *
 * API_BASE：后端地址。
 *   · 开发者工具调试：填 http://127.0.0.1:8777（需勾选「不校验合法域名」）
 *   · 手机真机预览：改成电脑局域网 IP，如 http://192.168.1.10:8777
 *   · 正式发布：必须是 https 域名，并在小程序后台「开发设置 → 服务器域名」
 *     把该域名加入 request 合法域名
 *
 * 运行期也可以在「设置」页里改，改完存在本地 storage，优先级高于这里的默认值。
 */
const API_BASE = 'http://127.0.0.1:8777';

const STORAGE = {
  API_BASE: 'yl_api_base',
  COOKIE: 'yl_session_cookie',
  SESSION_ID: 'yl_chat_session',
  CHAT_LOG: 'yl_chat_log'
};

/** 快速问题（AI 页） */
const QUICK_QUESTIONS = [
  '今天有什么机会',
  '哪些ETF出现买点',
  '今天谁最强，资金跟上了吗',
  '帮我复盘今天',
  '明天关注什么'
];

module.exports = {
  API_BASE,
  STORAGE,
  QUICK_QUESTIONS,
  APP_NAME: '游龙 Agent',
  VERSION: '1.0.0'
};
