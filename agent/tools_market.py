# -*- coding: utf-8 -*-
"""
Agent 工具 · 行情域
覆盖：全球指数、A股 ETF、美股 ETF、单标的实时报价、K 线。

所有 handler 统一签名 (args, ctx) -> ToolResult；
summary 面向模型（紧凑、带数字），card 面向前端（结构化）。
"""
from __future__ import annotations

import logging
from typing import Any

from agent.registry import (
    ToolContext,
    ToolResult,
    card_chart,
    card_quotes,
    card_table,
    tool,
)

logger = logging.getLogger(__name__)


def _num(v: Any, default: float = 0.0) -> float:
    """容错的数值转换：行情接口盘前会返回 '-' 或 None。"""
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------
# 全球指数
# --------------------------------------------------------------------------

@tool(
    "market_overview",
    "查询全球主要股指行情：A股（上证/深证/创业板/沪深300）、港股、美股、韩股。"
    "用户问『大盘怎么样』『今天行情如何』『美股涨了吗』时使用。",
    title="大盘指数",
    parameters={"type": "object", "properties": {}, "required": []},
    keywords=["大盘", "指数", "上证", "深成", "创业板", "沪深300", "市场", "行情怎么样", "美股", "港股", "纳斯达克", "道琼斯", "标普", "恒生"],
)
def market_overview(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from config import MARKET_INDEXES
    from data_sources.global_indexes import fetch_global_indexes
    from data_sources.quotes import fetch_quotes

    rows: list[dict[str, Any]] = []
    try:
        quotes = fetch_quotes([c for c, _n in MARKET_INDEXES])
    except Exception as e:
        logger.warning("A股指数取数失败: %s", e)
        quotes = {}

    for code, default_name in MARKET_INDEXES:
        q = quotes.get(code.lower())
        if not q:
            continue
        rows.append({
            "code": code,
            "name": q.get("name") or default_name,
            "price": q.get("price"),
            "change_pct": q.get("change_percent"),
            "sub": f"市场 A股",
            "market": "A股",
        })

    try:
        for q in fetch_global_indexes():
            rows.append({
                "code": q.get("code", ""),
                "name": q.get("name", ""),
                "price": q.get("price"),
                "change_pct": q.get("change_percent"),
                "sub": "市场 " + ("港股" if str(q.get("code", "")).startswith("hk") else "海外"),
                "market": "港股" if str(q.get("code", "")).startswith("hk") else "海外",
            })
    except Exception as e:
        logger.warning("全球指数取数失败: %s", e)

    if not rows:
        return ToolResult.fail("指数数据源暂不可用")

    lines = [f"{r['name']} {r['price']} ({r['change_pct']:+.2f}%)" for r in rows if r.get("price")]
    ups = sum(1 for r in rows if _num(r.get("change_pct")) > 0)
    lead = next((r for r in rows if r.get("name", "").startswith("上证")), rows[0])
    answer = (
        f"全球主要指数 {len(rows)} 个，{ups} 个上涨。"
        f"{lead['name']} {lead['price']}（{_num(lead.get('change_pct')):+.2f}%），"
        + ("整体偏强。" if ups > len(rows) / 2 else "整体偏弱。")
    )
    return ToolResult(
        summary="全球主要指数：\n" + "\n".join(lines),
        answer=answer,
        card=card_quotes("大盘指数", rows),
        data=rows,
    )


# --------------------------------------------------------------------------
# A 股 ETF
# --------------------------------------------------------------------------

_ETF_SORTS = {
    "flow": ("main_net_flow", "主力净流入"),
    "change": ("change_percent", "涨跌幅"),
    "turnover": ("turnover_rate", "换手率"),
    "volume_ratio": ("volume_ratio", "量比"),
}


@tool(
    "etf_list",
    "查询 A 股 ETF 行情列表，可按主力净流入/涨跌幅/换手率/量比排序，也可按代码或名称关键词筛选。"
    "用户问『ETF 排行』『哪些 ETF 涨得最好』『新能源 ETF』时使用。",
    title="ETF 行情",
    parameters={
        "type": "object",
        "properties": {
            "keyword": {"type": "string", "description": "代码或名称关键词，如『沪深300』『510300』，留空表示全部"},
            "sort": {"type": "string", "enum": ["flow", "change", "turnover", "volume_ratio"],
                     "description": "排序字段，默认 flow（主力净流入）"},
            "limit": {"type": "integer", "description": "返回条数，默认 10，最大 50"},
        },
    },
    keywords=["ETF", "etf", "基金", "场内基金", "宽基"],
)
def etf_list(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from config import ETF_TOP_N
    from data_sources.etf import get_etf_by_keyword, merge_etf_data

    keyword = str(args.get("keyword") or "").strip()
    limit = max(1, min(int(args.get("limit") or 10), 50))
    sort_key = _ETF_SORTS.get(str(args.get("sort") or "flow"), _ETF_SORTS["flow"])[0]

    if keyword:
        data = get_etf_by_keyword(keyword, top_n=max(limit, 20))
    else:
        data = merge_etf_data(limit=min(max(ETF_TOP_N, limit), 100))

    if not data:
        return ToolResult.fail("ETF 行情数据源暂不可用")

    def _v(row: dict[str, Any]) -> float:
        try:
            return float(row.get(sort_key) or 0)
        except (TypeError, ValueError):
            return 0.0

    data = sorted(data, key=_v, reverse=True)[:limit]
    rows = [{
        "code": r.get("code", ""),
        "name": r.get("name", ""),
        "price": r.get("price"),
        "change_pct": r.get("change_percent"),
        "sub": "主力 {:.0f}万 · 换手 {:.2f}%".format(
            float(r.get("main_net_flow_wan") or 0), float(r.get("turnover_rate") or 0)),
    } for r in data]

    label = _ETF_SORTS.get(str(args.get("sort") or "flow"), _ETF_SORTS["flow"])[1]
    lines = [
        f"{r['code']} {r['name']} {r.get('price')} ({r.get('change_pct'):+.2f}%) 主力净流入{float(x.get('main_net_flow_wan') or 0):.0f}万"
        for r, x in zip(rows, data)
    ]
    top = rows[0] if rows else None
    answer = (
        f"按{label}排序，共 {len(rows)} 只 ETF。"
        + (f"居首的是 {top['name']}（{top['code']}），现价 {top['price']}，涨跌 {_num(top.get('change_pct')):+.2f}%。" if top else "")
    )
    return ToolResult(
        summary=f"ETF 行情（按{label}排序，共{len(rows)}条）：\n" + "\n".join(lines),
        answer=answer,
        card=card_quotes(f"ETF · 按{label}", rows),
        data=data,
    )


# --------------------------------------------------------------------------
# 美股 ETF
# --------------------------------------------------------------------------

@tool(
    "us_etf_list",
    "查询美股 ETF 行情（纳指/标普/半导体/黄金/原油等），可按涨跌幅排序或按代码名称筛选。",
    title="美股 ETF",
    parameters={
        "type": "object",
        "properties": {
            "keyword": {"type": "string", "description": "代码或名称关键词"},
            "sort": {"type": "string", "enum": ["change", "price"], "description": "默认 change"},
            "limit": {"type": "integer", "description": "默认 10，最大 40"},
        },
    },
    keywords=["美股ETF", "美股etf", "纳指ETF", "标普ETF", "QQQ", "SPY", "美股基金"],
)
def us_etf_list(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from config import BUILTIN_US_ETFS
    from data_sources.quotes import fetch_quotes

    keyword = str(args.get("keyword") or "").strip().lower()
    limit = max(1, min(int(args.get("limit") or 10), 40))

    quotes = fetch_quotes([f"us{code}" for code, _n, _t in BUILTIN_US_ETFS])
    rows: list[dict[str, Any]] = []
    raw: list[dict[str, Any]] = []
    for code, name, cat in BUILTIN_US_ETFS:
        if keyword and keyword not in code.lower() and keyword not in name.lower():
            continue
        q = quotes.get(f"us{code.lower()}")
        if not q:
            continue
        raw.append({**q, "code": code, "name": q.get("name") or name, "category": cat})
        rows.append({
            "code": code,
            "name": q.get("name") or name,
            "price": q.get("price"),
            "change_pct": q.get("change_percent"),
            "sub": cat,
        })

    if not rows:
        return ToolResult.fail("美股 ETF 行情暂不可用")

    sort_key = "price" if str(args.get("sort")) == "price" else "change_pct"
    rows.sort(key=lambda r: abs(float(r.get(sort_key) or 0)), reverse=True)
    rows = rows[:limit]
    lines = [f"{r['name']}({r['code']}) {r['price']} ({r['change_pct']:+.2f}%)" for r in rows]
    return ToolResult(
        summary="美股 ETF：\n" + "\n".join(lines),
        card=card_quotes("美股 ETF", rows),
        data=raw,
    )


# --------------------------------------------------------------------------
# 单标的报价
# --------------------------------------------------------------------------

@tool(
    "quote",
    "查询指定股票或 ETF 的实时行情（价格、涨跌幅、开高低、换手、量比、市值）。"
    "用户提到具体代码（如 510300、600519、AAPL）时优先使用。",
    title="实时报价",
    parameters={
        "type": "object",
        "properties": {
            "codes": {"type": "array", "items": {"type": "string"},
                      "description": "标的代码数组，支持 A股/ETF/美股，如 ['600519','510300']"},
        },
        "required": ["codes"],
    },
    keywords=["股价", "报价", "多少钱", "现在多少", "行情"],
)
def quote(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from data_sources.quotes import fetch_quotes

    raw_codes = args.get("codes") or []
    if isinstance(raw_codes, str):
        raw_codes = [c.strip() for c in raw_codes.replace("，", ",").split(",")]
    codes = [str(c).strip() for c in raw_codes if str(c).strip()][:8]
    if not codes:
        codes = [ctx.symbol] if ctx.symbol else []
    if not codes:
        return ToolResult.fail("未提供标的代码")

    quotes = fetch_quotes(codes)
    rows, lines, data = [], [], []
    for c in codes:
        q = quotes.get(c.lower()) or quotes.get(c)
        if not q:
            continue
        data.append(q)
        rows.append({
            "code": q.get("code") or c,
            "name": q.get("name") or c,
            "price": q.get("price"),
            "change_pct": q.get("change_percent"),
            "sub": "开{} 高{} 低{} · 换手{}%".format(
                q.get("open", "-"), q.get("high", "-"), q.get("low", "-"),
                q.get("turnover_rate", "-")),
        })
        lines.append(
            "{name}({code}) 最新{price} 涨跌{cp:+.2f}% 今开{open} 最高{high} 最低{low} "
            "换手{tr}% 量比{vr} 市值{mc}亿".format(
                name=q.get("name", ""), code=q.get("code", c), price=q.get("price", 0),
                cp=float(q.get("change_percent") or 0), open=q.get("open", "-"),
                high=q.get("high", "-"), low=q.get("low", "-"),
                tr=q.get("turnover_rate", "-"), vr=q.get("volume_ratio", "-"),
                mc=q.get("total_market_cap", "-"))
        )

    if not rows:
        return ToolResult.fail("未取到行情，请确认代码是否正确")

    first = rows[0]
    return ToolResult(
        summary="实时行情：\n" + "\n".join(lines),
        card=card_quotes("实时行情", rows),
        actions=[{"label": f"查看 {first['name']} 资金流", "action": {"type": "navigate", "page": "money", "params": {"code": first["code"]}}}],
        data=data,
    )


# --------------------------------------------------------------------------
# K 线
# --------------------------------------------------------------------------

@tool(
    "etf_kline",
    "查询标的日 K 线与均线（MA5/MA10/MA20/MA50），返回走势图。用户问『走势』『K线』『技术面』时使用。",
    title="K 线走势",
    parameters={
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "标的代码，如 510300"},
            "days": {"type": "integer", "description": "天数，默认 60，最大 120"},
        },
        "required": ["code"],
    },
    keywords=["K线", "k线", "走势", "均线", "技术面", "趋势"],
)
def etf_kline(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from data_sources.kline import compute_ma, fetch_klines

    code = str(args.get("code") or ctx.symbol or "").strip()
    if not code:
        return ToolResult.fail("未提供标的代码")
    days = max(20, min(int(args.get("days") or 60), 120))

    rows = fetch_klines(code, scale=240, limit=days + 60)
    if not rows:
        return ToolResult.fail(f"{code} 的 K 线数据暂不可用")

    rows = rows[-days:]
    closes = [float(r.get("close") or 0) for r in rows]
    dates = [str(r.get("date") or r.get("day") or "")[5:] for r in rows]

    series = [
        {"name": "收盘", "data": [round(c, 3) for c in closes]},
        {"name": "MA5", "data": [round(v, 3) if v else None for v in compute_ma(closes, 5)][-days:]},
        {"name": "MA20", "data": [round(v, 3) if v else None for v in compute_ma(closes, 20)][-days:]},
        {"name": "MA50", "data": [round(v, 3) if v else None for v in compute_ma(closes, 50)][-days:]},
    ]
    last, first = closes[-1], closes[0]
    chg = (last / first - 1) * 100 if first else 0
    ma50 = [v for v in compute_ma(closes, 50) if v]
    trend = "站上 MA50" if ma50 and last >= ma50[-1] else "位于 MA50 下方"

    return ToolResult(
        summary=f"{code} 近{days}个交易日：收盘{last}，区间涨跌{chg:+.2f}%，当前{trend}。"
                f"最高{max(closes)}，最低{min(closes)}。",
        card=card_chart(f"{code} 日 K 走势", labels=dates, series=series, kind="line"),
        actions=[{"label": "看资金流", "action": {"type": "navigate", "page": "money", "params": {"code": code}}}],
        data=rows,
    )
