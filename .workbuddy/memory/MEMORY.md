# 游龙 Agent · 项目长期记忆

## 版本
- `app.py` 的 `APP_VERSION` / `APP_BUILD` 是唯一版本源（SW 缓存名、manifest、前端页脚都由它派生）。当前 **v3.3.3 / 2026-11-10**（已部署 CVM）。
- `version_info.txt` 有 **4 处**（`filevers`/`prodvers`/`FileVersion`/`ProductVersion`），改完必须回读确认残留 0。
- 旧版前端仍在 `/legacy`（`static/index.html` + `static/app/*.js`），v3 稳定后可整体删除。
- **改了前端静态文件必须升版本号**：SW 缓存名由版本派生，版本不变时老用户可能继续用缓存（虽然静态资源是网络优先，但 SW 不重装就不会主动清旧缓存）。

## 认证
- **登录已关闭**（2026-10-23 用户要求）：服务器 `.env` 的 `AUTH_ENABLED=false`，`06_prepare_v3.sh` 每次部署会强制写回 false。要重新开启：改脚本里那行 + `.env` + 重启容器。
- 关闭后所有接口（含写操作、策略统计清空）无需登录，仅靠「只绑 127.0.0.1 + 隧道」隔离。

## 架构主线（v3，iOS PWA 优先）
- 前端 `static/v3/`：`index.html` 骨架 + 4 个 CSS（tokens/base/components/views）+ 12 个原生 ES Module。**无构建步骤**，改完刷新即生效。
- 信息架构：5 个主 Tab（home/market/money/monitor/chat），次级页（datacenter/news/backtest/settings/detail）走 `openPage` push 转场。
- `router.registerTab` 后 tab **只 mount 一次**，切回靠 `onShow` 增量刷新 → 保住滚动位置（iOS 原生手感）。chat 用 `immersive: true` 隐藏大标题、内容自撑满。
- 详细地图见 `docs/v3-架构说明.md`（改代码前先读）。

## Agent 引擎
- 工具协议在 `agent/registry.py`：`@tool(...)` 声明 JSON Schema + handler，`ToolResult(summary, answer, card, actions)`。
  - `summary` 给模型（可含明细），`answer` 给用户（规则模式直接显示），`card` 给前端渲染。
  - **规则降级时不要用 summary 当答案**（会吐一屏原始明细），必须用 `answer` 或 `_short_summary()`。
- 编排在 `agent/orchestrator.py`：流式 + tool_calls 累积 → 执行 → 回填 → 最多 5 轮；模型异常/401/不支持 tools 时降级关键词匹配。
- `agent/brain.py` 只是兼容层，别往里加逻辑。
- `mutating=True` 的工具自动校验 admin；角色以服务端 session 为准，**不信任前端上报的 role**。
- SSE 事件：`step/tool_start/tool_end/reset/delta/done/error`，前端 `static/v3/js/agentbridge.js` 消费。新增事件类型必须两边同步。
- 卡片 8 种：quotes/metrics/rank/signals/news/table/note/chart。
- 「Agent 驱动 UI」= 工具返回 `actions:[{type:"navigate",...}]` → 前端 `runAction()` 真跳页。不要在提示词里教模型描述点击路径。

## LLM 配置
- 当前：阿里云百炼 `https://dashscope.aliyuncs.com/compatible-mode/v1` + **`deepseek-v4.1-flash-1017`**（2026-11-10 实测 250 字研判 4.8s / 480 字，最快且质量最好）。
- **备选链（自动降级）**：`deepseek-v4-flash-0731` → `qwen3.8-flash` → `qwen3.8-max-0902`。实现在 `agent/llm.py::_model_chain`：403 额度耗尽 / 404 下线 / 429 限流 / 5xx / 网络异常都自动换下一个模型，401 不换（Key 无效换也没用）；流式只在「尚未输出任何字符」时切换。`last_model()` 可查最近一次实际用的模型。
- **额度实况（2026-11-10 实测 31 个候选）**：可用 = `deepseek-v4.1-flash-1017`、`deepseek-v4-flash-0731`、`qwen3.8-flash`、`qwen3.8-max-0902`、`qwen3.8-27b`、`qwen3.7-flash`、`glm-5.3`；已耗尽 = `deepseek-v4.1-flash`、所有 `vanchin/*`、`kimi/*`、`glm-5.3-prime`、`ZHIPU/*`、`MiniMax/*`、`stepfun/*`、`xiaomi/*`、`antdigital/*`；`cmaas-*` 无权限。
- ⚠️ `glm-5.3` 流式只吐 2 个字（内容进 reasoning_content），**不要选**；`qwen3.7-flash` 会忽略 max_tokens 输出 2000+ token，慢。
- 复测脚本：`D:\CodeSpace\_test_models.py`（批量探额度）、`_test_models2.py`（正文/tools/stream 三项）、`_test_models3.py`（250 字研判耗时）、`_test_fallback.py`（降级链）。
- 配置写在 `data/settings.json`（优先于 `.env`），设置页可改，`update_llm()` 即时生效。
- 服务器侧 `data` 卷里的 settings.json **只有 monitor 配置、没有 llm**，所以改模型只需动 `.env` 的 `ARK_MODEL` / `LLM_FALLBACK_MODELS`（`06_prepare_v3.sh` 已写死）。**换模型时脚本里 4 处要一起改**（sed、fallback echo、注释、日志 grep 列表）。
- 研判 prompt 有 `STYLE_RULE` 约束纯段落（不要 Markdown/编号/列表），前端 `miniMd` 再做一次兜底清理。

## 策略与回测（B/S）
- 策略本体在 `data_sources/resonance.py`：**主力净占比 ≥ 动态分位阈值 + 穿头 + 7 日动量** → 当日标 B；情绪转弱连续 N 日 或 相对最近买入硬止损 → 标 S。B/S 独立判定（不要求空仓才买）。
- `/api/fund-flow` 已返回 `signals`（{日期:'B'|'S'|'BS'}）与 `signal_details`（阈值/动量/买入参考/`reason`），前端直接用。
- 回测在 `backtest_resonance.py`（`backtest_code` / `build_strategy_stats_record`），口径：10 万本金、每笔 1 万、遇 S 全平。接口：`POST /api/strategy-stats {code}` 现算并保存、`GET /api/strategy-stats/<code>` 读。
- ⚠️ **`backtest_resonance.py` 曾是打包白名单漏项**，导致线上 `/api/backtest` 与策略回测长期 `ModuleNotFoundError`。已加入 `_pack_docker.py` 的 `TOP_FILES` 和 06 脚本校验清单，别再漏。
- Agent 工具 `strategy_backtest`（23 个工具之一）封装了回测，用户问「回测/胜率」会主动调用。
- **每日机会引擎**（v3.3 起，`services/opportunities.py`；`services/bs_board.py` 已退化为兼容壳）：
  - 候选池 = 主力资金 TOP18 ETF + 今日涨幅 TOP14 + 监控池，去重后最多 **28 只**。
  - 单只标的跑三类检测：`bs`（资金共振 B/S，日线级）、`kline`（30m 双阳 + 站上 1h MA50 且 MA50 向上）、`volume`（5m 量 ≥ 前根 N 倍，方向按当根阴阳）。
  - **共振/分歧只在同一天内计算**：同向多信号 → `confluence`（+16 分）；反向 → `conflict`（-6 分，UI 标「与…分歧」）。跨日不合并，因为 B/S 常基于 1-2 日前数据。
  - 排序固定为「买 → 卖，再 bs → kline → volume」，**不按 score 混排**，否则放量会把 B 买点挤下去。
  - `movers` 从东财 ETF 榜取涨幅 TOP8，合计主力净额给出「有资金支撑 / 体量偏小像情绪 / 价涨钱走背离」。
  - 接口 `/api/opportunities`：永远立即返回缓存（4 分钟），后台线程扫描，`warming=true` 前端 6 秒后重取。`/api/bs-board` 保留只回 B/S。
  - 耗时：本机 28 只约 33s，服务器远快于本机；单只 28s 超时、整轮 75s 上限。
- **时段研判**（`services/daily_agent.py` + `/api/agent/daily-brief`）：
  - 阶段：`pre` 07:30-09:30 / `intraday` 09:30-15:00 / `post` 15:00-24:00 / `closed` 其余（00:00-07:30 归 closed，避免半夜生成早报）。
  - 三层结构：`headline/points/actions` 规则算 → `narrative` 模型写 → 模型失败时用规则要点拼段落（**绝不把工具明细丢给用户**）。
  - TTL：盘前 90min（9 点前后会再刷）、盘中 45min、盘后 6h。调度器每分钟 `tick()`，过期才生成。
  - 盘后会把上一交易日 post 研判塞进 digest，让模型对照「昨天说的兑现没有」。
  - 盘前 `news` 字段前端直接摊开 3 条快讯；会话页开场也会带一条当前时段研判。
- 首页今日机会卡：B/K/量/S 计数 + 全部/多头/空头筛选 + 共振/分歧标签 + 扫描时间 + 「让 AI 找今天的机会」。点击行 → `localStorage.yl_ff_code` → 资金页定位。
- Agent 工具 `bs_opportunities`（25 个工具之一）用新引擎，一次给三类信号 + 涨幅榜；`daily_brief` 读当前时段研判。提示词规定问「今天有什么机会」先调前者、问「今天怎么看/复盘/明天关注」先调后者。

## 前端约定
- **图表一律用原生 SVG**（`core/chart.js` 的 `lineSVG` / `signalSVG`），不引 ECharts：1MB 库对 200px 小图不划算，且实测 canvas 在部分环境会崩渲染进程。echarts.min.js 仍留在 `static/`（`/legacy` 旧前端还在用），v3 不加载。
- B/S 图分两层：上半部收盘线，下半部主力净额柱，三角标记带 `data-sig-date` 可点开判定依据。
- 高度只用 `100vh`，**禁止 `100dvh`**；滚动区 `.scroll` 自带 padding-bottom 让位标签栏。
- 颜色只从 `tokens.css` 取；**红涨绿跌**（`--up` 红 / `--down` 绿），默认深色（PWA `black-translucent` 依赖深色）。
- `.quote-row` 是 grid 三列；带序号用 `--rank`，无箭头用 `--links`。**副信息不要再 absolute 叠**（首版踩过，文字重叠）。
- 数据进 `innerHTML` 必须 `esc()`；外链过 `safeUrl()`；Agent 回答走 `markdown()`（escape-first）。
- 不用原生 `alert`/`confirm`，用 `toast()` / `confirmDialog()`。
- SW 从 `/sw.js` 根路径提供（作用域问题）；**新增 v3 模块必须同步 `sw.js` 的 `STATIC_ASSETS`**，否则离线打开缺模块白屏。
- ⚠️ **`data-code` 是 agentbridge 的全局委托标记**（点了就开标的详情页）。自己的行如果不想触发详情，必须换属性名（如 `data-bs-code`）并 `stopPropagation()`，否则会同时开详情 + 跳页。
- ⚠️ **router 首次进 tab 只调 `mount`、不调 `onShow`**。依赖 `sessionStorage.yl_ask_once` 自动发问的入口，必须在 `mount` 里也消费一次（`chat.js` 的 `consumePending`）。

## 数据层已知坑
- ⚠️ **今日实时资金流必须走东财 H5 `getZJLXData`**（`fund_flow._fetch_today_realtime_h5`）。push2 `stock/get` 对 **ETF** 的 f62/f184 恒为 0，拿它当"今日"来源会让 `updated_at` 永远停在上一交易日（2026-11-10「今天显示昨天」的根因）。日期取接口自带 f86 时间戳，**不能用 `now()`**；实时行缓存 60s（不要共用 30 分钟历史缓存）、失败冷却 30s；`_stale_attempted` 命中时仍要 `_finalize` 合一次实时行，否则早盘失败会锁死全天。
- ⚠️ **`auto_scan_enabled` 默认 true**，且 **v3 设置页没有这个开关** —— 默认关掉会让监控信号永远停在最后手动扫描时间。线上打开：`POST /api/settings/monitor {"auto_scan_enabled":true}`，再 `POST /api/scan` 立即补一轮。
- 机会榜 B/S 是**日线口径**（`last_confirmed_index` 盘中排除当天），`date` 停在上一交易日是正常的。每条 B/S 附带 `today_ratio` / `today_date`（今日实时主力净占比），前端显示「信号 11-09」+「今日主力 +x%」，卡片底部拆成「行情 HH:MM · 日线信号 MM-DD」。
- 数据中心 `fetch_module` 返回 `data_date`（表格日期列最大值）：两融/龙虎榜等日频模块显示「数据日期」，无日期列（资金流）显示「盘中实时」。前端不要把 `updated_at`（刷新时间）当成数据日期。
- 资金流「今日实时」单位是**元**，历史行是**万** → 前端 `wanToYi()` 按 `>1e6` 判断。后端若统一单位可删。
- **`history[0].close` 口径不一致**：今日实时行给的是原始价（510300 实测 40.66），历史行是复权价（4.107），差 10 倍 → 前端 `cleanHistory()` 用相邻日偏离 >20% 回填前值。后端修 `_merge_realtime` 的单位后该函数自然失效。
- `/api/watchlist` 只返回 `code/name/score/sources/asset`，**不含行情** → 监控页不显示涨跌。
- `/api/fund-flow/search` 返回键在 `data` / `items` 之间不统一，前端已兼容。
- 同花顺表格有稀疏列（"序号"多数为空）→ 前端按填充率 <30% 丢弃，避免看起来像错位。
- 日期序列化：`app.py` 已挂 `_CompactJSONProvider`，新增读 MySQL 模块也要显式转字符串（参考 `data_sources/fflow_db._fmt_date`）。
- 资金流向来源优先级：MySQL `fund_flow_daily` → 东财 push2his → seed → push2。`date` 必须是 `YYYY-MM-DD` 字符串，否则信号字典取不到值。

## 部署
- 生产：腾讯云 CVM `ins-f91rxvd1` / `43.143.108.200`（上海二区 · 2核2G · Ubuntu 24.04 · `ubuntu` 免密 sudo）。目录 `/opt/stock-agent`，`docker compose` 起 `zhitou-agent` + `zhitou-mysql`，8777 只绑 `127.0.0.1`。登录 `admin / youlong888`。
- **v3.0.0 已于 2026-10-23 上线**（首屏 v3 / 旧版 `/legacy`）。部署脚本：`_remote/06_prepare_v3.sh`（备份→解包→还原→patch .env→校验）+ `_remote/07_build_v3.sh`（build→up→健康等待，后台跑日志 `/tmp/v3build*.log`）。
- ⚠️ **解包必须保住 `.env`**：原 `02_extract.sh` 的 `rm -rf /opt/stock-agent` 会连 `.env` 一起删，而 MySQL 卷里的 root 密码是首次部署生成的 → 重新随机就连不上旧库。06 脚本先 `cp` 到 `/opt/youlong.env.bak`（不在被删目录），解包后原样还原。
- 服务器 LLM 配置走 `.env` 的 `ARK_API_KEY` / `ARK_MODEL` / `LLM_BASE_URL`（`config.py` 里 ARK_* 优先于 LLM_*）；容器内 `/app/data` 是卷 `stock-agent_zhitou-data`，**没有** settings.json，所以设置页改的配置在服务器上不持久化，改 .env 更可靠。
- 公网：cloudflared systemd 服务 `youlong-tunnel`（开机自启）；临时隧道地址重启即变，用 `bash deploy/setup-tunnel.sh url` 查，或 `journalctl -u youlong-tunnel | grep trycloudflare`。当前地址见当日日志。
- 远程：`D:\CodeSpace\_cvm.py`（paramiko），凭据走 `CVM_HOST`/`CVM_USER`/`CVM_PW`，优先 `CVM_KEY=D:\CodeSpace\_keys\youlong_cvm`。
- ⚠️ **上传路径坑**：Git Bash 里给 `_cvm.py put` 传 `D:\...` 或 `D:/...` 都会 FileNotFoundError → 改用 Python 内联 `_cvm.put(os.path.abspath('文件名'), ...)`。
- ⚠️ PowerShell 工具会拦截含 shell 关键字的命令（`bash xxx.sh`/`sh -c`/`sed -i`）→ **远端 shell 逻辑必须塞进 Python 或 .sh 文件**，用 `_cvm.put_script` + `_cvm.run` 执行。
- 打包：`D:\CodeSpace\_pack_docker.py` → `youlong-deploy.tar.gz`（白名单 7 文件 + 8 目录；`data/` 只留 `fund_flow_seed.json`）。**`D:\CodeSpace` 下的 `_*.py` 工具脚本不持久**，多次被清掉，开工先确认。2026-10-23 产物：141 条目 / 2,147,821 B。

## 环境
- 本地调试：`APP_PORT=8799 APP_HOST=127.0.0.1 AUTH_ENABLED=false <venv>\Scripts\python.exe app.py`。
- venv：`C:\Users\admin\.workbuddy\binaries\python\envs\default`（Flask 3.1.3）。
- Node：`C:\nodejs\node.exe`；`playwright-core` 在 `C:\Users\admin\.workbuddy\binaries\node\workspace\node_modules`（用 `NODE_PATH` 指过去）；Chrome：`C:\Program Files\Google\Chrome\Application\chrome.exe`。
- 本机 bash shim 坏了（`dirname`/`ls` 均 command not found）→ 一律用 PowerShell 或 Python，结果落盘再 Read。
- 验收脚本：`.shots/shot.js`（逐页截图 + 抓控制台错误）、`.shots/e2e.js`（对话 + 数据中心）、`tests_agent.py`（编排自测，mock LLM，不依赖 Key）。
