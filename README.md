# 游龙 Agent · 股票 AI 助手网站

整合原 **ETF 项目**（行情统计）与 **YL 项目**（A 股监控 + 财经简报）能力，重构为
一个高质量的股票 AI Agent：**AI 自然语言投研 + 全球行情 + 监控信号 + 财经简报**。

## 🚀 发布形态（多端可用）

| 形态 | 入口 | 说明 |
|------|------|------|
| 🖥️ **Windows 桌面软件** | `release/YouLongAgent.exe` | 双击即用，自动开浏览器，独立产品 |
| 📱 **PWA（可安装 App）** | 网站 + 浏览器"添加到主屏幕" | HTTPS 部署后手机/桌面可安装 |
| 🌐 **云网站（Docker）** | `docker compose up -d` | 一键部署公网访问，详见 `deploy/DEPLOY.md` |
| 📲 **小程序/原生 App** | 基于 `/api/*` 自行二次开发 | 仓库内不再内置小程序代码 |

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
| `/api/quality` | GET | 数据质量门禁报告（K线缺口/异常值/滞后 + 数据源健康度） |
| `/api/attribution/signals` | GET/POST | 信号归因报告（前向收益/胜率/基准超额/条件贡献）/ 手动重算 |
| `/api/portfolio/target` | GET/POST | 组合目标持仓（波动率目标/相关性约束/回撤熔断）预览 / 确认 |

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
| 大模型 | 火山方舟 / OpenAI 兼容 | 用于 AI 回答与简报 |

## 目录结构

```
stock-agent/
├── app.py                  # Flask 主应用（应用外壳 + 中间件 + 静态页）
├── worker.py               # 独立扫描 Worker 进程（SCHEDULER_IN_WEB=false 时使用）
├── config.py               # 统一配置（.env 加载 + ETF 清单 + 全球指数配置）
├── routes/                 # API 路由（按域拆 Blueprint）
├── data_sources/           # 数据采集（东财/腾讯/新浪/同花顺/财联社等）
├── services/               # 业务（监控池/信号/回测/动量/质量门禁/归因/组合/验证）
├── agent/                  # AI 大脑（LLM + 工具注册表 + 多轮编排）
├── static/v3/              # 唯一前端（iOS PWA 优先，ES Modules，无构建步骤）
├── static/                 # PWA 外壳（sw.js / manifest / 图标 / splash / 离线页）
├── assets/                 # 同花顺 hexin-v 签名 bundle（Node 运行）
├── tests_agent.py          # Agent 编排自测（mock LLM）
├── tests_imports.py        # 全模块导入冒烟测试
├── tests_research.py       # 研究闭环自测（质量门禁/归因/组合层）
├── tests_walkforward.py    # Walk-Forward/敏感性自测（合成数据离线）
└── data/                   # 运行时数据（信号日志、监控池、缓存）
```

## 部署形态：单进程 vs Web+Worker 分离

```bash
# 单进程（默认，个人/本机）：web 自带扫描调度
SCHEDULER_IN_WEB=true python app.py

# Web + Worker 分离（多用户/公网）：web 专注 HTTP，扫描/同步独立进程
SCHEDULER_IN_WEB=false gunicorn --workers 1 --threads 32 --bind 0.0.0.0:8777 app:app
python worker.py                        # 另一终端；docker compose 已内置 zhitou-worker 服务
```

两进程可并存（调度器跨进程文件锁保证只有一个真正扫描）；worker 不监听端口、不加载路由。

## 研究闭环（数据 → 因子 → 组合 → 归因 → 验证）

| 能力 | 入口 | 说明 |
|------|------|------|
| 数据质量门禁 | 首页 → 研究闭环 → 数据质量 | K线缺口/异常值/滞后检测 + 数据源健康度；缺口数据回测拒绝、断连源调度跳过 |
| 信号归因 | 同上 → 信号归因 | B 信号 1/5/20 日前向收益（次日开盘入场）、胜率、基准超额、共振条件贡献 |
| 组合目标 | 同上 → 组合目标 | 波动率目标缩仓、相关性降权、单票上限、回撤熔断 → 目标持仓 |
| Walk-Forward | 同上 → 过拟合检验 | 滚动训练窗网格选参 → 样本外验证；拼接 OOS 净值 = 可信期望 |
| 参数敏感性 | 同上 → 过拟合检验 | 双参数网格热力图 + 邻域衰减率（衰减高 = 过拟合实锤） |

## 风险提示

- 本项目数据来自公开接口，仅供研究学习，不构成投资建议。
- 行情接口可能随源站调整而失效；已内置 ETF 兜底清单与错误降级。
- 请勿将 `.env`（含密钥）提交到版本库。
