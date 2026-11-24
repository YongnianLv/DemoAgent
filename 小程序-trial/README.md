# 游龙 Agent · 微信小程序（纯前端版）

股票行情小程序。**没有自建后端**：所有数据由小程序直接请求东财 / 腾讯的公开接口，
自选池、信号、对话记录只存在手机本地。换设备不丢功能，但历史记录不会同步。

---

## 一、为什么不用自己的后端

原来那版走 `云函数 proxy → Flask 后端`，后端是 `cloudflared 隧道 + 本机 8777`。
线上必然失败：隧道地址会变，手机上的 127.0.0.1 也不指向你的电脑。

现在改成：

```
小程序  --wx.request-->  东方财富 / 腾讯公开接口
                      （已备案 https 域名，过微信白名单即可）
```

代价是部分「需要服务器算力」的能力去掉了，取舍写在第七节。

---

## 二、必须先做的一件事：配域名白名单

**不做这一步，小程序里所有页面都是「域名未加入白名单」。**

微信公众平台 → 开发管理 → 开发设置 → 服务器域名 → **request 合法域名**，
逐条加入（共 6 条）：

```
https://push2.eastmoney.com
https://push2delay.eastmoney.com
https://emdatah5.eastmoney.com
https://searchapi.eastmoney.com
https://np-listapi.eastmoney.com
https://qt.gtimg.cn
```

> 这 6 条也是 `miniprogram/config/index.js` 里 `REQUEST_HOSTS` 的值，
> 设置页可以一键复制。

改完白名单要**重新上传一版**才生效（微信后台配置对已发布版本不回溯）。

---

## 三、目录结构

```
小程序-trial/
├── project.config.json           appid 仍是 touristappid，绑定真实 AppID 后才能上传
├── tools/
│   ├── validate.js               发布前静态校验（语法 / 页面 / WXML / 引用）
│   ├── smoke.js                  数据层冒烟测试（打真实接口，验证解析）
│   └── gen_tabbar_icons.py       生成底部图标（已生成，一般不用跑）
├── archive/                      改造前的废弃代码，留档不参与编译
│   ├── login/                    原登录页（本地版不需要账号）
│   └── request.js                原双通道请求层（cloud / direct）
├── cloudfunctions/proxy/         原云函数中转，当前版本不用，留作将来接云端 LLM
└── miniprogram/
    ├── app.js                    入口：几乎没有启动逻辑
    ├── config/index.js           域名、字段、清单、存储键、信号名
    ├── services/                 ← 数据层，所有外部请求都在这里
    │   ├── http.js               wx.request 封装 + 多域名容错
    │   ├── eastmoney.js          东财：榜单 / ETF / 资金流 / 搜索 / 快讯 / 机会
    │   ├── tencent.js            腾讯：全球指数 / 美股 ETF
    │   ├── agent.js              本地规则引擎：研判 / 复盘 / 问答
    │   └── store.js              本地仓储：自选池 / 信号日志
    ├── utils/
    │   ├── format.js             数字格式化 + 视图模型（VM）
    │   └── chart.js              Canvas 2D 极简图表
    ├── components/agent-card/    AI 回答的结构化卡片
    └── pages/                    home / market / money / monitor / chat
                                  detail / news / review / settings
```

**分层约定**：页面只调 `services/`，不直接写 `wx.request`；
`services/` 只产出数据，不碰 `setData`；
格式化统一用 `utils/format.js` 的 VM（模板里不能调函数）。

---

## 四、数据从哪来

| 页面 | 接口 | 来源 |
|------|------|------|
| 今日 | 指数概览 | 腾讯 `qt.gtimg.cn` |
| 今日 | 主力资金榜 | 东财 `clist`（`fid=f62`） |
| 今日 | 今日机会 | 涨幅榜 ∩ 主力净流入，前端算 |
| 今日 | AI 研判 | `services/agent.dailyBrief()` 本地规则 |
| 行情 | A 股 ETF 列表 | 东财 `clist`（`fs=b:MK0021…`） |
| 行情 | 美股 ETF | 腾讯行情 + 本地清单（`config.US_ETFS`） |
| 资金 | 个股 / ETF 资金榜 | 东财 `clist` |
| 资金 | 标的搜索 | 东财 `suggest` |
| 标的详情 | 历史资金流（四档） | 东财 `emdatah5`，`push2his` 兜底 |
| 监控 | 自选行情 | 腾讯行情（一次批量取全部） |
| 监控 | 信号 | 本地规则，见 `pages/monitor.js` 的 `judge()` |
| 快讯 | 7×24 | 东财 `np-listapi` |
| 行情总结 | 每日复盘 | `agent.marketReview()` 本地规则 |

### 两个必须知道的接口脾气

1. **东财对同一 IP 有间歇限速**：`push2.eastmoney.com` 会直接断连（不是 4xx）。
   所以 `http.js` 的 `tryHosts()` 会依次换域名，并把「返回空」也当失败继续换。
2. **盘前所有行情字段都是 `-`**：9:30 前东财的 `f2`（现价）`f62`（主力净额）都为空。
   代码里对价格退回 `f18`（昨收），对资金返回 `null` 让页面显示 `--`，
   而不是显示成 `0`。开盘后自然恢复。

---

## 五、本地规则引擎（为什么没有大模型）

WorkBuddy 云服务能提供免密钥 LLM，但需要单独开通（会弹确认框）。
本版**没有开通**，所以 AI 页走规则模式：

- 意图识别 → 取对应数据 → 模板化组织成「结论 + 要点 + 动作」
- `agent.chat()` 覆盖：大盘 / 资金 / 强势 / 自选 / 复盘 / 具体代码
- 输出结构（`answer / cards / actions / llm_used`）与大模型版一致

**要接大模型时**：只需把 `agent.chat()` 里的 `answer` 换成一次云服务调用，
`pages/chat/chat.js` 一行都不用改。

---

## 六、开发与校验

```bash
# 改完代码先跑这两条
node tools/validate.js     # 静态：语法 / 页面四件套 / WXML 表达式 / require
node tools/smoke.js        # 动态：打真实接口，验证每个数据函数返回结构
```

`validate.js` 抓的是开发者工具/发布服务会报的编译类错误，其中一条值得记住：

> **WXML 表达式不支持在括号后取属性**。
> `{{!(a ? b : c).length}}` 会报 `unexpected token .`。
> 这类派生值一律在 JS 里算好（参见 `pages/money/money.js` 的 `view()`）。

开发者工具调试时记得勾「不校验合法域名」，否则本地也会被白名单拦住。

---

## 七、和上一版的差异（诚实的取舍）

| 能力 | 上一版 | 现版本 |
|------|--------|--------|
| 行情 / 资金 / 快讯 | 后端代理 | ✅ 前端直连，等价 |
| AI 问答 | 后端 LLM 或规则 | ⚠️ 仅本地规则 |
| B/S 策略信号 | 后端状态机（双阳+MA50+放量） | ❌ 不再计算，详情页标记列留空 |
| 今日机会 | 全市场 K 线扫描 | ⚠️ 改为「涨幅 + 主力净流入」共振 |
| 监控扫描 | 后端全市场扫描 | ⚠️ 改为自选池 + 当日快照规则 |
| 登录 / 账号 | 有 | ❌ 去掉，无账号体系 |
| 数据存储 | 后端 MySQL | ✅ 本地 storage |

被去掉的都是「需要服务器持续算」的部分，不是省钱省出来的：
全市场分钟级 K 线扫描在小程序端做不了（请求量、执行时长、包体积都不允许）。

---

## 八、排错顺序

1. **设置页 → 数据源诊断**：5 条接口逐条显示通 / 不通 + 耗时 + 错误原文
2. 看到「域名未加入小程序白名单」→ 回到第二节，补域名后重新上传
3. 看到「所有数据源都不可用」→ 多半是东财限速，过一会儿再试（代码会自动换域名）
4. 盘前数据大片 `--` → 正常，9:30 后恢复
5. 自选 / 信号不见了 → 清了微信缓存或换了设备，本地数据只在本机
