# -*- coding: utf-8 -*-
"""
Agent 工具 · 监控域
覆盖：监控池读写、信号日志、信号扫描。

写操作（mutating=True）在 registry 层会先校验 admin 角色，
handler 内无需重复判断；但涉及"标的必须存在"这类业务校验仍要在 handler 内做。
"""
from __future__ import annotations

import logging
from typing import Any

from agent.registry import (
    ToolContext,
    ToolResult,
    card_quotes,
    card_signals,
    tool,
)

logger = logging.getLogger(__name__)


@tool(
    "watchlist_list",
    "查看当前监控池：多来源（问财选股 / 热门资金 / 热门 ETF）加权评分后的标的列表。"
    "用户问『我的监控池』『自选股』『关注了哪些』时使用。",
    title="监控池",
    parameters={
        "type": "object",
        "properties": {"refresh": {"type": "boolean", "description": "是否重新构建监控池，默认 false"}},
    },
    keywords=["监控池", "自选", "自选股", "监控列表", "关注标的", "watchlist"],
)
def watchlist_list(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from services.watchlist import build_watchlist, load_watchlist

    pool = build_watchlist() if args.get("refresh") else (load_watchlist() or build_watchlist())
    stocks = pool.get("stocks") or []
    if not stocks:
        return ToolResult(
            summary="监控池为空。可以让我用『刷新监控池』重新构建，或直接说『把 510300 加入监控』。",
            card=None,
        )

    rows = [{
        "code": s.get("code", ""),
        "name": s.get("name", ""),
        "price": s.get("price"),
        "change_pct": s.get("change_percent"),
        "sub": "评分 {} · {}".format(s.get("score", 0), "、".join(s.get("sources") or [])),
    } for s in stocks[:40]]

    lines = [f"{s.get('code')} {s.get('name')} 评分{s.get('score', 0)} 来源:{','.join(s.get('sources') or [])}"
             for s in stocks[:30]]

    return ToolResult(
        summary=f"监控池共 {pool.get('count', len(stocks))} 只，更新于 {pool.get('updated_at', '')}：\n"
                + "\n".join(lines),
        card=card_quotes("监控池", rows),
        data=pool,
    )


@tool(
    "watchlist_add",
    "把指定标的加入监控池。用户说『把 xxx 加入监控』『关注 510300』时使用。这是写操作，需要管理员权限。",
    title="加入监控",
    parameters={
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "标的代码"},
            "name": {"type": "string", "description": "标的名称，可留空"},
        },
        "required": ["code"],
    },
    keywords=["加入监控", "加入自选", "关注一下", "添加监控"],
    mutating=True,
)
def watchlist_add(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from services.watchlist import add_manual_stock

    code = str(args.get("code") or "").strip()
    if not code:
        return ToolResult.fail("未提供标的代码")
    name = str(args.get("name") or "").strip() or code
    ok = add_manual_stock(code, name)
    if not ok:
        return ToolResult.fail("加入监控池失败")
    return ToolResult(
        summary=f"已把 {name}({code}) 加入监控池。",
        actions=[{"label": "去看监控池", "action": {"type": "navigate", "page": "monitor"}}],
    )


@tool(
    "watchlist_remove",
    "把指定标的移出监控池。这是写操作，需要管理员权限。",
    title="移出监控",
    parameters={
        "type": "object",
        "properties": {"code": {"type": "string", "description": "标的代码"}},
        "required": ["code"],
    },
    keywords=["移出监控", "取消关注", "删掉自选", "移除监控"],
    mutating=True,
)
def watchlist_remove(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from services.watchlist import remove_manual_stock

    code = str(args.get("code") or "").strip()
    if not code:
        return ToolResult.fail("未提供标的代码")
    ok = remove_manual_stock(code)
    return ToolResult(ok=ok, summary=f"已把 {code} 移出监控池。" if ok else "移出失败（标的不在监测池中）")


@tool(
    "signals_list",
    "查询监控信号日志：K 线做多、5 分钟放量、日线情绪共振等历史触发记录。"
    "用户问『最近有什么信号』『有没有买点』时使用。",
    title="信号日志",
    parameters={
        "type": "object",
        "properties": {
            "type": {"type": "string", "description": "信号类型过滤，如 long / volume / resonance，留空为全部"},
            "limit": {"type": "integer", "description": "默认 20，最大 50"},
        },
    },
    keywords=["信号", "监控信号", "买点", "触发", "做多信号", "共振"],
)
def signals_list(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from services.journal import list_signals

    sig_type = str(args.get("type") or "").strip() or None
    limit = max(1, min(int(args.get("limit") or 20), 50))
    items = list_signals(sig_type, limit)
    if not items:
        return ToolResult(summary="暂无信号记录。可以让我『扫描一次监控池』。")

    rows = [{
        "time": s.get("created_at", ""),
        "code": s.get("code", ""),
        "name": s.get("name", ""),
        "type": s.get("signal_type", ""),
        "price": s.get("price"),
        "note": s.get("note") or s.get("msg") or "",
    } for s in items]

    lines = [f"[{s.get('created_at', '')}] {s.get('code', '')} {s.get('name', '')} "
             f"{s.get('signal_type', '')} 价格{s.get('price', '')}" for s in items[:20]]

    return ToolResult(
        summary=f"最近 {len(items)} 条信号：\n" + "\n".join(lines),
        card=card_signals("监控信号", rows),
        data=items,
    )


@tool(
    "signals_scan",
    "对监控池执行一次信号扫描（盘中扫 K 线做多 + 放量，非交易时段扫日线情绪共振）。"
    "用户说『扫一下』『有没有新信号』时使用。写操作，需要管理员权限。",
    title="执行扫描",
    parameters={"type": "object", "properties": {}, "required": []},
    keywords=["扫描", "扫一下", "检测信号", "跑一遍", "刷新信号"],
    mutating=True,
)
def signals_scan(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from data_sources.kline import is_trading_session, scan_long_signals
    from data_sources.resonance import scan_resonance_signals
    from services.watchlist import load_watchlist

    pool = load_watchlist() or {}
    codes = [s["code"] for s in (pool.get("stocks") or []) if s.get("code")]
    if not codes:
        return ToolResult.fail("监控池为空，请先构建监控池")

    if is_trading_session():
        hits = scan_long_signals(codes)
        period = "盘中 K 线做多"
    else:
        hits = scan_resonance_signals(codes)
        period = "非交易时段 · 日线情绪共振"

    if not hits:
        return ToolResult(summary=f"已扫描 {len(codes)} 只（{period}），本轮没有触发信号。")

    rows = [{
        "time": h.get("created_at") or h.get("date") or "",
        "code": h.get("code", ""), "name": h.get("name", ""),
        "type": h.get("signal_type") or period,
        "price": h.get("price"),
        "note": h.get("note") or "",
    } for h in hits]

    return ToolResult(
        summary=f"扫描 {len(codes)} 只（{period}），触发 {len(hits)} 条：\n" + "\n".join(
            f"{h.get('code')} {h.get('name', '')} {h.get('signal_type', '')} 价格{h.get('price', '')}"
            for h in hits[:15]),
        card=card_signals("扫描结果", rows),
        data=hits,
    )
