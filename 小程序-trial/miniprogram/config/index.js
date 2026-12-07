/**
 * 全局配置
 *
 * 这里的地址全部是「公开行情接口」，小程序前端直接请求，不再经过自建后端：
 *
 *   东方财富 push2 / emdatah5 —— A 股 ETF 榜单、主力资金流、搜索、7x24 快讯
 *   腾讯行情 qt.gtimg.cn     —— 全球指数、美股 ETF（GBK 文本，只取数字，名称用本地表）
 *
 * 为什么这么改：微信只允许请求「已备案 https 域名」，自建后端是
 * cloudflared 隧道 + 本机 8777，过不了白名单；换成公开接口后，
 * 只要在微信后台把 REQUEST_HOSTS 里的域名加进「服务器域名 → request 合法域名」即可。
 *
 * 注意：push2.eastmoney.com 对同一 IP 有间歇限速，所以每个接口都配了备用域名，
 * 见 services/http.js 的 tryHosts()。
 */

/** 请求合法域名清单（微信后台需逐条添加，不带协议头） */
const REQUEST_HOSTS = [
  'push2.eastmoney.com',
  'push2delay.eastmoney.com',
  'emdatah5.eastmoney.com',
  'searchapi.eastmoney.com',
  'np-listapi.eastmoney.com',
  'qt.gtimg.cn'
];

const EM_UT = 'bd1d9ddb04089700cf9c27f6f7426281';

/** 东财 clist / ulist 主域名 + 备用（同 IP 限速时轮换） */
const EM_PUSH_HOSTS = [
  'https://push2.eastmoney.com',
  'https://push2delay.eastmoney.com',
  'https://82.push2.eastmoney.com'
];

/** 资金流历史：emdatah5 优先，push2his 兜底 */
const EM_FLOW_HOSTS = [
  'https://emdatah5.eastmoney.com',
  'https://push2his.eastmoney.com'
];

const EM_SEARCH = 'https://searchapi.eastmoney.com';
const EM_NEWS = 'https://np-listapi.eastmoney.com';
const TENCENT_QUOTE = 'https://qt.gtimg.cn';

/** 东财 clist 的板块过滤串 */
const EM_FS = {
  /** 沪深 A 股：主板 + 创业板 + 科创板 */
  stocks: 'm:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23',
  /** 场内基金：ETF + LOF + 封闭式 + 分级 */
  funds: 'b:MK0021,b:MK0022,b:MK0023,b:MK0024'
};

/** 指数清单（腾讯行情代码 → 展示名），顺序即展示顺序 */
const INDEXES = [
  { code: 'sh000001', name: '上证指数' },
  { code: 'sz399001', name: '深证成指' },
  { code: 'sz399006', name: '创业板指' },
  { code: 'sh000300', name: '沪深300' },
  { code: 'hkHSI', name: '恒生指数' },
  { code: 'hkHSTECH', name: '恒生科技' },
  { code: 'krKOSPI', name: '韩国KOSPI' },
  { code: 'usDJI', name: '道琼斯' },
  { code: 'usIXIC', name: '纳斯达克' },
  { code: 'usINX', name: '标普500' }
];

/**
 * 美股 ETF 清单
 *
 * 腾讯接口返回 GBK，中文名会乱码，所以名称一律用这张本地表，
 * 只从接口取价格 / 涨跌（纯 ASCII，不受编码影响）。
 */
const US_ETFS = [
  { code: 'SPY', name: '标普500 ETF', category: '宽基' },
  { code: 'QQQ', name: '纳指100 ETF', category: '宽基' },
  { code: 'DIA', name: '道琼斯 ETF', category: '宽基' },
  { code: 'IWM', name: '罗素2000 ETF', category: '宽基' },
  { code: 'VTI', name: '全市场 ETF', category: '宽基' },
  { code: 'VOO', name: '标普500 ETF-Vanguard', category: '宽基' },
  { code: 'EEM', name: '新兴市场ETF', category: '宽基' },
  { code: 'XLK', name: '科技精选行业ETF', category: '行业' },
  { code: 'XLE', name: '能源精选行业ETF', category: '行业' },
  { code: 'XLF', name: '金融精选行业ETF', category: '行业' },
  { code: 'XLV', name: '医疗精选行业ETF', category: '行业' },
  { code: 'SMH', name: '半导体ETF', category: '科技' },
  { code: 'SOXX', name: '半导体ETF-iShares', category: '科技' },
  { code: 'TQQQ', name: '纳指3倍做多ETF', category: '杠杆' },
  { code: 'SQQQ', name: '纳指3倍做空ETF', category: '杠杆' },
  { code: 'ARKK', name: '创新ETF', category: '主题' },
  { code: 'KWEB', name: '中概互联网ETF', category: '主题' },
  { code: 'FXI', name: '中国大盘股ETF', category: '主题' },
  { code: 'GLD', name: '黄金ETF', category: '商品' },
  { code: 'SLV', name: '白银ETF', category: '商品' },
  { code: 'USO', name: '原油ETF', category: '商品' },
  { code: 'TLT', name: '20年+国债ETF', category: '债券' },
  { code: 'HYG', name: '高收益债ETF', category: '债券' }
];

/** 本地存储键。所有数据只留在手机本地，不上传任何服务器 */
const STORAGE = {
  /** 自选监控池：[{code,name,asset,added_at}] */
  WATCHLIST: 'yl_watchlist_v2',
  /** 信号日志（本地规则生成）：[{code,name,signal_type,...}] */
  SIGNALS: 'yl_signals_v2',
  /** AI 会话记录 */
  CHAT_LOG: 'yl_chat_log',
  SESSION_ID: 'yl_chat_session'
};

/** 快速问题（AI 页） */
const QUICK_QUESTIONS = [
  '今天大盘怎么样',
  '哪些ETF资金在流入',
  '今天谁最强',
  '帮我复盘今天',
  '我的自选怎么样'
];

/** 信号类型 → 中文名（本地规则引擎产出，见 services/agent.js） */
const SIGNAL_NAMES = {
  flow_in: '资金流入',
  surge: '放量上攻',
  breakdown: '破位下跌',
  weak: '资金流出'
};

module.exports = {
  REQUEST_HOSTS,
  EM_UT,
  EM_PUSH_HOSTS,
  EM_FLOW_HOSTS,
  EM_SEARCH,
  EM_NEWS,
  TENCENT_QUOTE,
  EM_FS,
  INDEXES,
  US_ETFS,
  STORAGE,
  QUICK_QUESTIONS,
  SIGNAL_NAMES,
  APP_NAME: '游龙 Agent',
  VERSION: '2.0.0'
};
