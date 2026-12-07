# 游龙 Agent · 微信小程序端

基于原项目（Flask + PWA）**新增**的小程序客户端：不修改原有任何代码，纯前端调用现有 `/api/*` 接口。

- 目录：`小程序/`（原项目其他目录一行未动）
- 技术栈：微信原生小程序（无框架、无构建、无 npm 依赖）
- 视觉：沿用原项目 `static/v3/styles/tokens.css` 的设计令牌（深色底 + 涨红跌绿）

---

## 一、快速开始

### 1. 启动后端

在项目根目录（`demo-agent/`）：

```bash
python app.py
# 默认 http://127.0.0.1:8777
```

> 小程序只是前端壳子，行情、资金、信号、AI 全部由这个后端提供。

### 2. 用微信开发者工具导入

1. 打开微信开发者工具 → 导入项目
2. 目录选择 **`demo-agent/小程序`**（不是 `miniprogram/`，根目录有 `project.config.json`）
3. AppID：选「测试号」即可（`project.config.json` 里是 `touristappid`）
4. 右上角 **详情 → 本地设置**，勾选：
   - ✅ 不校验合法域名、web-view（业务域名）、TLS 版本以及 HTTPS 证书

### 3. 配置服务器地址

两种方式，任选其一：

| 方式 | 位置 | 说明 |
|------|------|------|
| 改代码 | `miniprogram/config/index.js` 的 `API_BASE` | 改完重新编译 |
| 运行时改 | 小程序内 **今日 → 右上「设置」** | 存本地 storage，优先级更高，改完点「测试连接」验证 |

地址填法：

- 开发者工具：`http://127.0.0.1:8777`
- 手机真机预览：`http://<电脑局域网IP>:8777`（后端需 `APP_HOST=0.0.0.0` 启动）
- 正式发布：`https://你的域名`（见第四节）

---

## 二、目录结构

```
小程序/
├── project.config.json          # 开发者工具项目配置（miniprogramRoot=miniprogram/）
├── project.private.config.json  # 本机私有配置
├── tools/
│   └── gen_tabbar_icons.py      # 生成底部导航图标（已生成好，一般无需再跑）
├── README.md
└── miniprogram/
    ├── app.js / app.json / app.wxss
    ├── sitemap.json
    ├── config/index.js          # API 地址、storage key、快捷问题
    ├── utils/
    │   ├── request.js           # wx.request 封装：baseURL、错误、Cookie、401 跳登录
    │   ├── format.js            # 数字/涨跌格式化 + API→视图模型转换
    │   └── chart.js             # Canvas 2D 极简图表（价格折线 + 资金柱）
    ├── components/
    │   └── agent-card/          # AI 回答里的结构化卡片（quotes/rank/table/metrics…）
    ├── assets/tabbar/           # 底部导航图标（10 张 PNG）
    └── pages/
        ├── home/                # 今日：AI 研判 + 指数 + 机会 + 涨幅榜 + 资金榜
        ├── market/              # 行情：A 股 ETF / 美股 ETF 列表（排序、搜索、分页）
        ├── money/               # 资金：主力净流入榜 + 标的搜索
        ├── monitor/             # 监控：监控池 / 信号日志 / 一键扫描
        ├── chat/                # AI 助手：多轮对话 + 卡片 + 动作按钮
        ├── detail/              # 标的详情：今日资金、累计、四档、走势图、明细+BS
        ├── news/                # 财经快讯（财联社 + 华尔街见闻）
        ├── review/              # 每日行情总结（三种风格）
        ├── login/               # 登录（后端开启 AUTH 时才会出现）
        └── settings/            # 设置：服务器地址、连接自检、账号
```

---

## 三、页面 ↔ 接口对照

| 页面 | 用到的接口 |
|------|-----------|
| 今日 | `GET /api/config`、`GET /api/agent/daily-brief`、`GET /api/market-overview`、`GET /api/opportunities`、`GET /api/hot-money` |
| 行情 | `GET /api/etf-data`、`GET /api/us-etf-data` |
| 资金 | `GET /api/hot-money`、`GET /api/fund-flow/search` |
| 监控 | `GET /api/watchlist`、`GET /api/signals`、`POST /api/scan`、`POST/DELETE /api/watchlist/manual` |
| AI 助手 | `POST /api/agent/chat` |
| 标的详情 | `GET /api/fund-flow`、`GET /api/etf-data?search=` |
| 财经快讯 | `GET /api/news` |
| 行情总结 | `POST /api/agent/market-review?style=` |
| 登录 | `GET /api/config`、`POST /api/auth/login` |
| 设置 | `GET /api/config`、`POST /api/auth/logout` |

> 全部为现有接口，未新增、未改动后端。

---

## 四、发布上线（重要）

微信小程序对网络请求有硬性要求，本地能跑不代表能上线：

1. **必须是 HTTPS**：小程序正式环境不允许 http 明文请求。
   - 后端已有 `deploy/DEPLOY.md` 的 Docker + 反代方案，前面套一层 Nginx/Caddy 申请证书即可。
2. **配置合法域名**：小程序后台 → 开发 → 开发设置 → 服务器域名 → request 合法域名，加入你的 https 域名。
3. **域名需备案**（中国大陆服务器）。
4. 上线前把 `config/index.js` 的 `API_BASE` 改成正式域名，或在设置页改（注意设置页是本地存储，用户清缓存会丢，建议以代码默认值为准）。

### 登录说明

- 后端 `AUTH_ENABLED=false`（默认）：小程序直接进入首页，无需登录。
- 后端 `AUTH_ENABLED=true`：启动时会跳登录页，账号密码即 `.env` 里的 `AUTH_USERNAME` / `AUTH_PASSWORD`（或 `settings.json` 里的多用户）。
- 登录态用 Flask session（Cookie）。`utils/request.js` 会从响应头抓 `Set-Cookie` 存到 storage，之后每个请求手动带 `Cookie`，避免不同基础库对 Cookie 处理不一致。

---

## 五、实现要点

**1. 不引入图表库**
详情页的「价格折线 + 主力资金柱」用原生 `Canvas 2D` 画的（`utils/chart.js`，约 150 行）。小程序包体宝贵，一张图没必要背上 ECharts。

**2. 视图模型在 JS 里算好**
WXML 不能调用函数，所以 `utils/format.js` 把接口原始数据统一转成 `xxxText` / `xxxCls` 字段，模板只负责摆放。涨跌颜色也在这里统一（`cls()`），保证全站「涨红跌绿」。

**3. 分块渲染，首屏不等 LLM**
首页 5 个请求并行发出、谁先回来谁先画；AI 研判若返回 `status=generating`，页面先显示占位，再每 3 秒轮询补齐（最多 3 次）。

**4. AI 对话不走流式**
`wx.request` 不支持 SSE 流式读取，且后端无 LLM Key 时走规则模式通常 1~3 秒就返回，所以用非流式的 `/api/agent/chat` 一次拿全。返回的 `cards` 由 `agent-card` 组件渲染成统一列表/表格/KPI 卡片。

**5. 失败要能自证**
网络层把后端 `{success:false,msg}` 的 `msg` 直接抛成错误文案，页面按「骨架 → 错误 + 重试」处理；设置页有「测试连接」可以区分是网络问题还是后端问题。

---

## 六、已知限制

- **不支持流式打字机效果**（见上）。
- AI 卡片里的 `chart` 类型暂不渲染（只显示标题），需要图表时点进标的详情看。
- 数据中心（同花顺 31 个模块）、策略回测、设置中心的用户管理等 Web 端重功能未做进小程序——手机屏幕不适合，也超出「看盘助手」的核心场景。
- 底部导航图标由 `tools/gen_tabbar_icons.py` 用 Pillow 生成，若要换风格改脚本重跑即可。
