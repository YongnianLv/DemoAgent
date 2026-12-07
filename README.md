# 游龙 Agent · 股票 AI 助手网站

整合原 **ETF 项目**（行情统计）与 **YL 项目**（A 股监控 + 财经简报）能力，重构为
一个高质量的股票 AI Agent：**AI 自然语言投研 + 全球行情 + 监控信号 + 财经简报**。

## 🚀 发布形态（多端可用）

| 形态 | 入口 | 说明 |
|------|------|------|
| 🖥️ **Windows 桌面软件** | `release/YouLongAgent.exe` | 双击即用，自动开浏览器，独立产品 |
| 📱 **PWA（可安装 App）** | 网站 + 浏览器"添加到主屏幕" | HTTPS 部署后手机/桌面可安装 |
| 🌐 **云网站（Docker）** | `docker compose up -d` | 一键部署公网访问，详见 `deploy/DEPLOY.md` |
| 📲 **小程序/原生 App** | 基于 `/api/*` 二次开发 | 详见部署指南 |

> 分发包：`游龙Agent-桌面版.exe.zip`（免安装软件）/ `游龙Agent-股票AI助手-源码包.zip`（全部源码+部署文件）

## 核心能力

| 模块 | 说明 |
|------|------|
| 🤖 AI 投研助手 | 自然语言提问 → 意图识别 → 工具取数 → LLM 生成回答（无 Key 时规则模式直出数据） |
| 📊 市场概览 | **全球指数**：A股（上证/深成/创业板/沪深300）+ 港股（恒生/恒生科技）+ 韩股（KOSPI）+ 美股（纳斯达克/道琼斯/标普500），按市场分组卡片展示 |
| 📈 ETF 行情 | 东财 ETF 主力净流入榜 + 腾讯实时行情（最新/涨幅/换手/量比/振幅/**委比**/市值/**主力净流入**/**净占比**），支持排序、筛选、搜索、导出 CSV、资金条可视化 |
| 💰 资金流向 | 个股/ETF 主力资金明细（全历史表 + 图表），**明细表末列自动标注共振策略 B/S 信号**，支持 CSV 导出、分页、范围筛选、点击联动图表 |
| 🗄️ 数据中心 | **同花顺数据中心全模块**（data.10jqka.com.cn）31 个模块：资金流向（个股/行业/概念/大单）、市场数据（龙虎榜/大宗/两融/解禁/市盈率/领涨/公告/AB·AH比价/机构专用）、财务数据（业绩预告/公告/披露/高管/险资/送股）、数据排行（新高/新低/突破/放量/缩量/连涨跌/量价） |
| 🛰️ 监控信号 | 多来源加权评分监控池（**股票 + ETF 分组**，可手动增删）+ **K线做多 + 5分钟放量 + 日线情绪-形态-趋势共振** 三信号扫描；今日信号汇总、桌面提醒、信号详情弹窗 |
| 🔄 动量轮动 | **三策略 ETF 轮动**（走天涯夏普动量 / 三层动量 / WLS 全天候）：每日自动同步日线 → 生成调仓信号 → **钉钉推送**；页内回测验证（信号与回测共用引擎），2016 年以来年化 19.0%/15.6%/13.5%，回撤 -12.1%/-10.2%/-11.8% |
| 📈 策略回测 | 页内回测：交易明细、胜率/年化/回撤、资金曲线、复制明细 |
| 📰 财经简报 | 财联社 7x24 电报 + 华尔街见闻快讯实时聚合；AI 一键生成财经简报 + **📝 每日行情总结**（专业简练/自媒体生动/极简要点三种风格，一键复制） |
| 🔐 登录与权限 | 登录/登出 + 角色权限（admin 全功能 / viewer 只读），未登录访问返回 401；`AUTH_ENABLED` 可一键关闭 |

## 技术亮点（相比原项目的优化）

1. **去掉硬编码依赖**：原 ETF 项目依赖 WorkBuddy 内置 westock 脚本路径；
   现改为腾讯行情 + 东财资金接口直连（免费、无 Token），**可部署到任何环境**。
2. **补齐缺失模块**：YL 项目缺失 `ylbillion/` 包无法运行；新项目自建完整分层：
   `data_sources`（数据采集）/ `services`（业务）/ `agent`（AI 大脑）。
3. **全球指数覆盖**：新浪外盘指数（恒生/恒生科技/美股）+ 东财（KOSPI），A股指数走腾讯行情。
4. **ETF 资金字段修复**：委比从腾讯买卖盘计算；主力净流入/净占比来自东财，
   **磁盘持久化缓存**——东财接口偶发断连时自动回退最近一次成功数据，不再显示 0。
5. **稳定性加固**：统一 HTTP 客户端（超时/指数退避重试/绕过系统代理/线程局部 Session）；
   问财请求硬超时保护（15s），监控池构建 ≤12s 不被卡死。
6. **去掉 pandas 重依赖**：MA 计算改用纯 Python，requirements 从 8 个降到 4 个。
7. **AI Agent 化**：不只是"监控+推送"，而是可对话的投研助手；无 LLM Key 也能以规则模式运行。

## 快速启动

```bash
# 1. 安装依赖（Python 3.10+）
pip install -r requirements.txt

# 2. 配置（可选）— 不配置也能跑，配置后获得 AI 增强
cp .env.example .env
#    编辑 .env：ARK_API_KEY 填写大模型 Key（火山方舟/OpenAI 兼容）
#    AUTH_ENABLED=true 开启登录；默认账号 admin / AUTH_PASSWORD 指定

# 3. 启动
python app.py
# 浏览器打开 http://127.0.0.1:8777/，登录后使用
# 手机扫码：APP_HOST=0.0.0.0 后访问 http://<电脑IP>:8777/static/qr-access.html
```

Windows 一键启动（可选）：

```bat
@echo off
chcp 65001 >nul
cd /d %~dp0
.venv\Scripts\python.exe -B app.py
pause
```

## API 一览

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/etf-data?limit=&offset=&sort=&asc=&search=` | GET | ETF 行情表 |
| `/api/market-overview` | GET | 大盘指数 |
| `/api/hot-money?top=` | GET | 个股/ETF 主力净流入榜 |
| `/api/news?limit=` | GET | 财经快讯聚合 |
| `/api/watchlist?refresh=` | GET | 监控池（可重建） |
| `/api/signals` / `/api/scan` | GET/POST | 信号日志 / 执行扫描 |
| `/api/agent/chat` | POST | AI 对话 `{question, session_id}` |
| `/api/agent/brief` | POST | AI 财经简报 `{news, hot_money}` |
| `/api/config` | GET | 前端配置（LLM 状态、交易时段、认证状态） |
| `/api/auth/login` / `/api/auth/logout` | POST | 登录 / 登出 `{username, password}` |
| `/api/auth/me` | GET | 当前登录状态 |
| `/api/momentum/strategies` | GET | 动量轮动三策略元信息 + 标的池 |
| `/api/momentum/status` | GET | 轮动数据状态（日线行数/最新日期/钉钉配置） |
| `/api/momentum/sync` | POST | 同步日线 `{full}`（首次自动全量，约 2 分钟） |
| `/api/momentum/signal/run` | POST | 立即生成信号并推送 `{push}` |
| `/api/momentum/signals/<sid>` | GET | 历史信号（s1/s2/s3） |
| `/api/momentum/backtest/<sid>` | GET | 组合回测 `?start=&end=&fee_bp=` |
| `/api/momentum/dingtalk/test` | POST | 钉钉通道自检 |

## 数据源

| 数据 | 来源 | 说明 |
|------|------|------|
| ETF 榜单/主力资金 | 东方财富 push2 | 免费接口 + 磁盘持久化兜底 |
| A股实时行情 | 腾讯 qt.gtimg.cn | 含换手/量比/振幅/市值，委比由买卖盘计算 |
| 全球指数 | 新浪外盘 / 东财 KOSPI | 恒生、恒生科技、纳指、道指、标普、KOSPI |
| K 线/MA/放量 | 新浪财经 |
| 主力资金/情绪共振 | 东方财富 push2his fflow（含 MySQL 本地缓存） |
| 数据中心（龙虎榜/资金流/两融/大宗） | 同花顺 data.10jqka.com.cn | 服务端渲染 HTML 表格解析，GBK 编码 | 30m/60m/5m K 线 |
| 新闻快讯 | 财联社 / 华尔街见闻 | 7x24 电报 |
| 问财选股（可选） | 同花顺问财 | 需浏览器 Cookie，带 15s 硬超时保护 |
| 动量轮动日线 | 腾讯 ifzq fqkline | 前复权，MySQL 持久化（momentum_daily） |
| 钉钉推送 | 钉钉自建机器人 Webhook | 加签安全模式，全项目统一出口 |
| 大模型 | 火山方舟 / OpenAI 兼容 | 用于 AI 回答与简报 |

## 目录结构

```
stock-agent/
├── app.py                  # Flask 主应用（API 路由）
├── config.py               # 统一配置（.env 加载 + 内置 ETF 清单 + 全球指数配置）
├── data_sources/
│   ├── http.py             # 统一 HTTP 客户端（重试/超时/代理策略/线程局部 Session）
│   ├── global_indexes.py   # 全球指数（新浪外盘 + 东财 KOSPI）
│   ├── etf.py              # ETF 榜单 + 行情合并（磁盘缓存兜底）
│   ├── quotes.py           # 腾讯实时行情（含委比计算）
│   ├── hot_money.py        # 东财主力资金榜
│   ├── kline.py            # 新浪 K 线 + MA 做多 + 5分钟放量信号
│   ├── resonance.py        # 日线情绪-形态-趋势共振信号（净占比+穿头破脚+量能+20日线）
│   ├── news.py             # 财联社/华尔街见闻
│   ├── data_center.py      # 同花顺数据中心（HTML 表格聚合）
│   ├── wencai.py           # 问财选股（可选，带硬超时）
│   └── momentum.py         # 动量轮动标的池 + 腾讯日线（前复权）
├── services/
│   ├── symbols.py          # 股票代码工具
│   ├── watchlist.py        # 监控池评分（并行采集）
│   ├── journal.py          # 信号日志（JSON 持久化）
│   ├── auth.py             # 登录鉴权与角色权限（session）
│   ├── market_review.py    # 每日行情总结（专业简练风格生成）
│   ├── momentum_engine.py  # 轮动策略引擎（三策略打分/门槛/权重，信号回测共用）
│   ├── momentum_backtest.py# 轮动回测撮合（信号日收盘→次日开盘，单边 1.2bp）
│   ├── momentum_service.py # 轮动数据同步 + 信号生成 + 钉钉推送（调度器钩子）
│   ├── momentum_db.py      # 轮动 MySQL 持久化（日线/信号/回测）
│   └── notify_dingtalk.py  # 钉钉机器人推送（加签，全项目统一消息出口）
├── agent/
│   ├── llm.py              # LLM 客户端（OpenAI 兼容）
│   ├── tools.py            # Agent 工具集（意图→工具注册表）
│   └── brain.py            # Agent 大脑（意图识别+调度+回答）
├── backtest_resonance.py   # 共振策略回测脚本（10万本金复利，含止损/情绪转弱卖出）
├── static/index.html       # 前端 SPA（深色/亮色主题 + 登录页）
├── static/qr-access.html   # 手机扫码访问引导页
└── data/                   # 运行时数据（信号日志、监控池、ETF榜缓存）
```

## 风险提示

- 本项目数据来自公开接口，仅供研究学习，不构成投资建议。
- 行情接口可能随源站调整而失效；已内置 ETF 兜底清单与错误降级。
- 请勿将 `.env`（含密钥）提交到版本库。
