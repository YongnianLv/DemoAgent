# -*- coding: utf-8 -*-
"""
Agent 工具 · 资金域
覆盖：单标的资金流、主力资金榜、资金流排行、行业/概念板块资金、市场情绪复盘。
"""
from __future__ import annotations

import logging
from typing import Any

from agent.registry import (
    ToolContext,
    ToolResult,
    card_metrics,
    card_rank,
    card_quotes,
    card_signals,
    card_table,
    tool,
)

logger = logging.getLogger(__name__)


def _f(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------
# 单标的资金流
# --------------------------------------------------------------------------

@tool(
    "fund_flow",
    "查询某只股票/ETF 的资金流向明细：最新交易日主力净流入、超大单/大单/中单/小单、"
    "3/5/20/60 日累计，以及近期每日主力净额。用户问『资金流向』『主力在买还是卖』时使用。",
    title="资金流向",
    parameters={
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "标的代码，如 510300 / 600519"},
            "days": {"type": "integer", "description": "返回近几日历史，默认 10，最大 30"},
        },
        "required": ["code"],
    },
    keywords=["资金流向", "主力", "净流入", "净流出", "超大单", "大单", "资金"],
)
def fund_flow(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from data_sources.fund_flow import get_fund_flow

    code = str(args.get("code") or ctx.symbol or "").strip()
    if not code:
        return ToolResult.fail("未提供标的代码")
    days = max(3, min(int(args.get("days") or 10), 30))

    data = get_fund_flow(code)
    if not data:
        return ToolResult.fail(f"{code} 暂无资金流向数据")

    today = data.get("today") or {}
    accum = data.get("accum") or {}
    name = data.get("name") or code

    metrics = [
        {"label": "主力净流入", "value": round(_f(today.get("main_net_yi")), 2), "unit": "亿",
         "trend": "up" if _f(today.get("main_net_yi")) > 0 else "down"},
        {"label": "主力净占比", "value": round(_f(today.get("main_ratio")), 2), "unit": "%",
         "trend": "up" if _f(today.get("main_ratio")) > 0 else "down"},
        {"label": "超大单", "value": round(_f(today.get("super_net_wan")) / 1e4, 2), "unit": "亿",
         "trend": "up" if _f(today.get("super_net_wan")) > 0 else "down"},
        {"label": "大单", "value": round(_f(today.get("big_net_yi")), 2), "unit": "亿",
         "trend": "up" if _f(today.get("big_net_yi")) > 0 else "down"},
        {"label": "3日累计", "value": round(_f(accum.get("3d")), 2), "unit": "亿",
         "trend": "up" if _f(accum.get("3d")) > 0 else "down"},
        {"label": "20日累计", "value": round(_f(accum.get("20d")), 2), "unit": "亿",
         "trend": "up" if _f(accum.get("20d")) > 0 else "down"},
    ]

    rows = []
    for h in (data.get("history") or [])[:days]:
        rows.append({
            "date": h.get("date", ""),
            "close": h.get("close"),
            "change_pct": h.get("change_pct"),
            "main_net_yi": h.get("main_net_yi"),
            "main_ratio": h.get("main_ratio"),
        })

    summary = (
        f"{name}({code}) 资金流向（{data.get('updated_at') or today.get('date') or ''}）：\n"
        f"主力净流入 {_f(today.get('main_net_yi')):+.2f}亿，净占比 {_f(today.get('main_ratio')):+.2f}%；"
        f"超大单 {_f(today.get('super_net_wan'))/1e4:+.2f}亿，大单 {_f(today.get('big_net_yi')):+.2f}亿。\n"
        f"累计：3日 {_f(accum.get('3d')):+.2f}亿，5日 {_f(accum.get('5d')):+.2f}亿，"
        f"20日 {_f(accum.get('20d')):+.2f}亿，60日 {_f(accum.get('60d')):+.2f}亿。\n"
        f"近{len(rows)}日明细：\n" + "\n".join(
            f"  {r['date']} 收盘{r['close']} 涨跌{_f(r['change_pct']):+.2f}% 主力{_f(r['main_net_yi']):+.2f}亿"
            for r in rows)
    )

    main_txt = (
        "今日资金数据尚未更新（分时口径为空）"
        if abs(_f(today.get("main_net_yi"))) < 1e-9
        else f"今日主力净流入 {_f(today.get('main_net_yi')):+.2f} 亿，净占比 {_f(today.get('main_ratio')):+.2f}%"
    )
    a5 = _f(accum.get("5d"))
    answer = (
        f"{name}（{code}）：{main_txt}。"
        f"近 3 日 {_f(accum.get('3d')):+.2f} 亿、5 日 {a5:+.2f} 亿、"
        f"20 日 {_f(accum.get('20d')):+.2f} 亿，"
        + ("中期资金呈净流入。" if a5 > 0 else "中期资金呈净流出。")
    )

    return ToolResult(
        summary=summary,
        answer=answer,
        card=card_metrics(f"{name} · 资金流向", metrics),
        actions=[{"label": "打开资金流向页", "action": {"type": "navigate", "page": "money", "params": {"code": code}}}],
        data=data,
    )


# --------------------------------------------------------------------------
# 主力资金榜
# --------------------------------------------------------------------------

@tool(
    "hot_money",
    "查询今日主力资金榜：个股与 ETF 的主力净流入排行。用户问『资金在买什么』『主力流入榜』时使用。",
    title="主力资金榜",
    parameters={
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["stock", "etf", "both"], "description": "默认 both"},
            "limit": {"type": "integer", "description": "默认 10，最大 20"},
        },
    },
    keywords=["主力资金", "资金榜", "净流入排行", "买入榜", "热门资金", "在买什么"],
)
def hot_money(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from data_sources.hot_money import get_hot_money_summary

    kind = str(args.get("kind") or "both")
    limit = max(1, min(int(args.get("limit") or 10), 20))
    summary_data = get_hot_money_summary(top_stocks=limit, top_etfs=limit)

    stocks = summary_data.get("stocks") or []
    etfs = summary_data.get("etfs") or []
    rows: list[dict[str, Any]] = []

    for s in (stocks if kind in ("stock", "both") else []):
        flow = _f(s.get("main_net_flow")) / 1e8
        rows.append({
            "code": s.get("code", ""), "name": s.get("name", ""),
            "value": flow, "value_text": f"{flow:+.2f}亿",
            "change_pct": s.get("change_percent"), "kind": "个股",
        })
    for s in (etfs if kind in ("etf", "both") else []):
        flow = _f(s.get("main_net_flow")) / 1e8
        rows.append({
            "code": s.get("code", ""), "name": s.get("name", ""),
            "value": flow, "value_text": f"{flow:+.2f}亿",
            "change_pct": s.get("change_percent"), "kind": "ETF",
        })

    if not rows:
        return ToolResult.fail("资金榜数据源暂不可用")

    rows.sort(key=lambda r: abs(r["value"]), reverse=True)
    lines = [f"{r['kind']} {r['name']}({r['code']}) 主力{r['value_text']} 涨跌{_f(r['change_pct']):+.2f}%"
             for r in rows[:limit * 2]]

    top = rows[0]
    answer = (
        f"主力资金净流入最多的是 {top['name']}（{top['code']}），{top['value_text']}，"
        f"涨跌 {_f(top['change_pct']):+.2f}%。榜单共 {len(rows)} 只标的。"
    )
    return ToolResult(
        summary=f"主力资金榜（{summary_data.get('updated_at', '')}）：\n" + "\n".join(lines),
        answer=answer,
        card=card_rank("主力资金净流入 TOP", rows[:limit * 2], value_label="主力净流入"),
        data=summary_data,
    )


# --------------------------------------------------------------------------
# 板块资金
# --------------------------------------------------------------------------

@tool(
    "sector_flow",
    "查询行业板块或概念板块的资金流向排行（同花顺数据中心），支持即时/3日/5日/10日/20日周期。"
    "用户问『哪个板块资金流入多』『行业资金』『概念资金』时使用。",
    title="板块资金",
    parameters={
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["industry", "concept"], "description": "industry=行业，concept=概念，默认 industry"},
            "board": {"type": "string", "enum": ["", "3", "5", "10", "20"], "description": "周期：空=即时，3/5/10/20=对应日排行"},
            "limit": {"type": "integer", "description": "默认 10，最大 20"},
        },
    },
    keywords=["板块", "行业资金", "概念资金", "板块资金", "行业板块", "概念板块"],
)
def sector_flow(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from data_sources.data_center import fetch_module

    module = "gnzjl" if str(args.get("kind")) == "concept" else "hyzjl"
    board = str(args.get("board") or "")
    limit = max(1, min(int(args.get("limit") or 10), 20))

    res = fetch_module(module, board=board)
    if not res.get("ok"):
        return ToolResult.fail(res.get("msg") or "板块资金数据暂不可用")

    cols = res.get("columns") or []
    raw_rows = (res.get("rows") or [])[:limit]
    title = res.get("name") or ("概念资金" if module == "gnzjl" else "行业资金")

    # 同花顺表头是中文，直接透传给前端表格卡片
    table_cols = [{"key": c, "label": c, "align": "right" if i else "left"}
                  for i, c in enumerate(cols[:6])]
    table_rows = [{c: r.get(c, "") for c in cols[:6]} for r in raw_rows]

    lines = [" | ".join(cols[:5])]
    for r in raw_rows:
        lines.append(" | ".join(str(r.get(c, "")) for c in cols[:5]))

    return ToolResult(
        summary=f"{title}（周期：{board or '即时'}）：\n" + "\n".join(lines),
        card=card_table(title, table_cols, table_rows),
        data=res,
    )


# --------------------------------------------------------------------------
# 市场情绪
# --------------------------------------------------------------------------

@tool(
    "market_emotion",
    "查询 A 股市场情绪复盘：涨跌家数、涨停/跌停/炸板、情绪温度评分、连板梯队、主线板块、风险预警。"
    "用户问『今天市场情绪』『赚钱效应』『涨停多少家』时使用。",
    title="市场情绪",
    parameters={"type": "object", "properties": {}, "required": []},
    keywords=["情绪", "市场情绪", "赚钱效应", "涨停", "跌停", "连板", "梯队", "人气"],
)
def market_emotion(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from services.market_emotion import get_emotion

    data = get_emotion()
    stats = data.get("stats") or {}
    emo = data.get("emotion") or {}

    metrics = [
        {"label": "情绪温度", "value": emo.get("score", "-"), "unit": "分", "hint": emo.get("level", "")},
        {"label": "上涨", "value": stats.get("up", "-"), "unit": "家", "trend": "up"},
        {"label": "下跌", "value": stats.get("down", "-"), "unit": "家", "trend": "down"},
        {"label": "涨停", "value": len(data.get("zt") or []), "unit": "家", "trend": "up"},
        {"label": "跌停", "value": data.get("dt_count", 0), "unit": "家", "trend": "down"},
        {"label": "成交额", "value": data.get("total_amt_wy", "-"), "unit": "万亿"},
    ]

    mainlines = data.get("mainlines") or []
    warns = data.get("warnings") or []
    lines = [
        f"情绪温度 {emo.get('score')} 分（{emo.get('level')}）",
        f"涨跌家数：{stats.get('up', '-')} / {stats.get('down', '-')}，涨停 {len(data.get('zt') or [])} 家，"
        f"跌停 {data.get('dt_count', 0)} 家，炸板 {data.get('zb_count', 0)} 家",
        f"两市成交额 {data.get('total_amt_wy', '-')} 万亿",
    ]
    if mainlines:
        lines.append("主线：" + "；".join(
            f"{m.get('name', '')}({m.get('score', '')}分)" if isinstance(m, dict) else str(m)
            for m in mainlines[:3]))
    if warns:
        lines.append("预警：" + "；".join(str(w)[:60] for w in warns[:3]))

    return ToolResult(
        summary="\n".join(lines),
        card=card_metrics("市场情绪", metrics),
        data=data,
    )


@tool(
    "bs_opportunities",
    "扫描全市场每日机会，一次拿三类信号：①资金共振 B 买点 / S 卖点（日线级，可回看近 N 日）"
    "②K线做多（30 分钟双阳 + 站上 1 小时 MA50 + MA50 向上）③5 分钟放量（量能 ≥ 前一根 N 倍，"
    "区分放量上攻 / 放量下杀）。同时返回 ETF 今日涨幅榜与主力资金方向（涨得好的有没有资金跟进）。"
    "用户问『今天有什么机会』『哪些标的出现买点』『该关注什么』『有没有 B 点』『今天谁最强』时**优先**使用。",
    title="每日机会扫描",
    parameters={
        "type": "object",
        "properties": {
            "days": {"type": "integer", "description": "B/S 回看自然日数，默认 3，最大 7"},
            "limit": {"type": "integer", "description": "每类返回条数，默认 8，最大 30"},
        },
    },
    keywords=["买点", "卖点", "机会", "今天买什么", "关注什么", "买卖点", "B点", "S点",
              "B/S", "扫描机会", "K线做多", "放量", "涨幅榜", "哪个强"],
)
def bs_opportunities(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from services.opportunities import get_opportunities

    days = max(1, min(int(args.get("days") or 3), 7))
    limit = max(1, min(int(args.get("limit") or 8), 30))
    board = get_opportunities(days=days, limit=limit)

    # 进程刚起（或缓存刚过期）时首扫要十几秒。这里等一小会儿再放弃，
    # 否则用户第一次提问只会得到「正在扫描」，体验很差。
    if board.get("warming") and not (board.get("items") or []):
        import time as _time
        deadline = _time.time() + 16
        while _time.time() < deadline and board.get("warming"):
            _time.sleep(1.5)
            board = get_opportunities(days=days, limit=limit)

    groups = board.get("groups") or {}
    counts = board.get("counts") or {}
    movers = board.get("movers") or {}
    items = board.get("items") or []

    if board.get("warming") and not items:
        return ToolResult(
            summary="机会引擎正在首次扫描（约 20-40 秒），暂时没有数据。",
            answer="我正在首次扫描全市场的资金共振、K线做多和放量信号，大约需要 30 秒，稍后再问我一次就能看到结果。",
        )

    bs_buy = groups.get("bs_buy") or []
    bs_sell = groups.get("bs_sell") or []
    kline = groups.get("kline") or []
    volume = groups.get("volume") or []

    if not items:
        return ToolResult(
            summary=f"今日扫描 {board.get('scanned', 0)} 只标的，没有触发任何机会信号。",
            answer=f"今天扫描了 {board.get('scanned', 0)} 只 ETF 与监控标的，三类信号都没有触发。"
                   "没有信号本身也是信息：说明资金与趋势都没形成合力，不必强行找机会。",
        )

    def row(r: dict[str, Any]) -> dict[str, Any]:
        kind = r.get("kind")
        type_label = {"bs": r.get("mark") or "B/S", "kline": "K线", "volume": "放量"}.get(kind, "")
        note = r.get("detail") or ""
        extra = (r.get("confluence") or []) + (r.get("strategies") or [])
        if extra:
            note += " · 共振 " + "、".join(dict.fromkeys(extra))
        if r.get("conflict"):
            note += " · 与" + "、".join(r["conflict"]) + "分歧"
        return {
            "time": (r.get("date") or "")[5:] + ((" " + r["time"]) if r.get("time") else ""),
            "code": r.get("code", ""),
            "name": r.get("name", ""),
            "type": type_label,
            "price": r.get("price"),
            "note": note,
        }

    card_rows = [row(r) for r in items[:limit]]

    lines = [
        f"今日机会（覆盖 {board.get('scanned', 0)} 只）：B买点 {counts.get('bs_buy', 0)}、"
        f"K线做多 {counts.get('kline', 0)}、5分钟放量 {counts.get('volume', 0)}、S卖点 {counts.get('bs_sell', 0)}"
    ]
    for r in items[:limit]:
        extra = ""
        if r.get("confluence"):
            extra = "，共振：" + "、".join(r["confluence"])
        if r.get("conflict"):
            extra += "，与" + "、".join(r["conflict"]) + "分歧"
        lines.append(
            f"[{r.get('label')}] {r.get('name')}({r.get('code')}) {r.get('date', '')} "
            f"{r.get('detail', '')}{extra}"
        )

    gainers = movers.get("gainers") or []
    if gainers:
        lines.append("涨幅榜：" + "；".join(
            f"{g.get('name')} {_f(g.get('change_pct')):+.2f}%（主力 {g.get('main_net_yi')} 亿）"
            for g in gainers[:3]
        ))
    if movers.get("flow_text"):
        lines.append("资金方向：" + str(movers["flow_text"]))

    # 结论：优先买点 → K线 → 放量；没有买点时明确说明
    top = (bs_buy or kline or volume or items)[0]
    if bs_buy:
        head = (f"今天有 {counts.get('bs_buy')} 个资金共振 B 买点，最强的是 "
                f"{top.get('name')}({top.get('code')})，{top.get('detail')}")
    elif kline:
        head = (f"今天没有 B 买点，但有 {counts.get('kline')} 只出现 K线做多，"
                f"领先的是 {top.get('name')}({top.get('code')})")
    elif volume:
        head = f"今天没有 B 买点，但有 {counts.get('volume')} 个放量信号，先看 {top.get('name')}"
    else:
        head = "今天只有卖点信号，没有多头机会"

    if movers.get("flow_text"):
        head += "。" + str(movers["flow_text"])

    return ToolResult(
        summary=f"每日机会榜（近 {days} 日）：\n" + "\n".join(lines),
        answer=head,
        card=card_signals("今日机会", card_rows),
        actions=[{"label": "去资金页看明细",
                  "action": {"type": "navigate", "page": "money", "params": {"code": top.get("code")}}}],
        data=board,
    )


@tool(
    "strategy_backtest",
    "对某只 ETF / 股票跑一次「资金流共振策略」回测：按每日主力净占比+形态+动量给出 B（买）/"
    "S（卖）信号，并统计胜率、总收益、年化、最大回撤、逐笔交易。"
    "用户问『这只 ETF 策略收益怎么样』『回测一下』『B/S 信号准不准』时使用。",
    title="策略回测",
    parameters={
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "标的代码，如 510300"},
            "start": {"type": "string", "description": "可选，起始日 YYYY-MM-DD，留空为全部历史"},
        },
        "required": ["code"],
    },
    keywords=["回测", "策略", "胜率", "收益", "B/S", "买卖点", "买卖信号", "共振策略"],
    timeout=45.0,
)
def strategy_backtest(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from backtest_resonance import backtest_code

    code = str(args.get("code") or ctx.symbol or "").strip()
    if not code:
        return ToolResult.fail("未提供标的代码")
    start = str(args.get("start") or "").strip()

    res = backtest_code(code, start_date=start)
    if res.get("error"):
        return ToolResult.fail(res["error"])

    s = res.get("summary") or {}
    trades = res.get("trades") or []
    if not s:
        return ToolResult(
            summary=f"{code} 在回测区间内没有触发任何完整买卖信号（0 笔交易）。",
            answer=f"{code} 在回测区间内没有出现完整的 B→S 信号组合，策略未产生交易。",
        )

    metrics = [
        {"label": "胜率", "value": s.get("win_rate"), "unit": "%",
         "trend": "up" if _f(s.get("win_rate")) >= 50 else "down"},
        {"label": "总收益", "value": s.get("total_return_pct"), "unit": "%",
         "trend": "up" if _f(s.get("total_return_pct")) > 0 else "down"},
        {"label": "年化", "value": s.get("annual_return_pct"), "unit": "%",
         "trend": "up" if _f(s.get("annual_return_pct")) > 0 else "down"},
        {"label": "最大回撤", "value": s.get("max_drawdown_pct"), "unit": "%", "trend": "down"},
        {"label": "交易", "value": s.get("trades"), "unit": "笔"},
        {"label": "期末资金", "value": s.get("final_capital"), "unit": "元"},
    ]

    rows = []
    for t in trades[-8:][::-1]:
        rows.append({
            "buy": t.get("buy_date", ""),
            "sell": t.get("sell_date", "") or "持仓中",
            "ret": f"{_f(t.get('return_pct')):+.2f}%",
            "reason": t.get("reason_label") or t.get("reason") or "",
        })

    answer = (
        f"{code} 共振策略回测（{s.get('trades')} 笔，"
        f"胜率 {s.get('win_rate')}%，总收益 {s.get('total_return_pct'):+.2f}%，"
        f"年化 {s.get('annual_return_pct'):+.2f}%，最大回撤 {s.get('max_drawdown_pct')}%）。"
        f"期末资金 {s.get('final_capital'):,.0f} 元（初始 {s.get('initial_capital'):,.0f}）。"
    )

    return ToolResult(
        summary=answer + "\n逐笔：" + "\n".join(
            f"  {r['buy']} 买 → {r['sell']} 卖 {r['ret']} [{r['reason']}]" for r in rows),
        answer=answer,
        card=card_metrics(f"{code} · 共振策略回测", metrics),
        actions=[{"label": "看资金流与 B/S", "action": {"type": "navigate", "page": "money", "params": {"code": code}}}],
        data=res,
    )


# --------------------------------------------------------------------------
# 资金流排行（ETF / 个股，按内置榜单）
# --------------------------------------------------------------------------

@tool(
    "fund_flow_rank",
    "查询资金流向热门标的排行（内置 ETF 清单 + 东财实时资金），用于快速看『今天资金都去哪了』。",
    title="资金流排行",
    parameters={
        "type": "object",
        "properties": {"limit": {"type": "integer", "description": "默认 10，最大 30"}},
    },
    keywords=["资金排行", "资金排名", "资金都去哪", "流入排行"],
)
def fund_flow_rank(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from data_sources.fund_flow import popular_fund_flow_symbols

    limit = max(1, min(int(args.get("limit") or 10), 30))
    items = popular_fund_flow_symbols(limit) or []
    if not items:
        return ToolResult.fail("资金流排行数据暂不可用")

    rows = []
    for s in items[:limit]:
        flow = _f(s.get("main_net_flow") or s.get("main_net_yi") or 0)
        if abs(flow) > 1e6:          # 元 → 亿
            flow = flow / 1e8
        rows.append({
            "code": s.get("code", ""), "name": s.get("name", ""),
            "value": flow, "value_text": f"{flow:+.2f}亿",
            "change_pct": s.get("change_percent"),
        })

    return ToolResult(
        summary="资金流排行：\n" + "\n".join(
            f"{r['name']}({r['code']}) {r['value_text']}" for r in rows),
        card=card_rank("资金流排行", rows),
        data=items,
    )
