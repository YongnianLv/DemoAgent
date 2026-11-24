# -*- coding: utf-8 -*-
"""
Agent 工具 · 资讯与导航域
覆盖：财经快讯、每日行情总结、同花顺数据中心、策略统计、页面导航、能力说明。

「导航」类工具不取数，只返回 action，由前端 router 执行 —— 这是"Agent 驱动 UI"的入口：
用户说「打开资金流向」，模型调用 navigate，前端真正跳页，而不是让用户自己找。
"""
from __future__ import annotations

import logging
from typing import Any

from agent.registry import (
    ToolContext,
    ToolResult,
    card_news,
    card_note,
    card_table,
    tool,
)

logger = logging.getLogger(__name__)

_PAGES = {
    "home": "今日（首页）",
    "market": "行情（ETF / 美股 ETF / 指数）",
    "money": "资金流向",
    "monitor": "监控池与信号",
    "chat": "AI 对话",
    "datacenter": "数据中心（同花顺 31 模块）",
    "news": "财经快讯",
    "backtest": "策略回测与统计",
    "settings": "设置",
}


@tool(
    "news_list",
    "查询最新财经快讯（财联社 + 华尔街见闻），可按关键词过滤。用户问『有什么消息』『最新新闻』时使用。",
    title="财经快讯",
    parameters={
        "type": "object",
        "properties": {
            "keyword": {"type": "string", "description": "关键词过滤，如『降准』『英伟达』，留空为全部"},
            "limit": {"type": "integer", "description": "默认 15，最大 30"},
        },
    },
    keywords=["新闻", "快讯", "消息", "资讯", "财经", "电报", "热点", "发生什么"],
)
def news_list(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from data_sources.news import fetch_all_news

    keyword = str(args.get("keyword") or "").strip()
    limit = max(1, min(int(args.get("limit") or 15), 30))
    items = fetch_all_news(max_items_per_source=limit)

    if keyword:
        items = [n for n in items if keyword in str(n.get("title", "")) + str(n.get("content", ""))]

    if not items:
        return ToolResult.fail("暂时没有取到快讯")

    rows = [{
        "title": n.get("title", ""),
        "time": n.get("time") or n.get("publish_time") or "",
        "source": n.get("source", ""),
        "url": n.get("url", ""),
    } for n in items[:limit]]

    lines = [f"[{r['time']}] {r['title']}" for r in rows]
    return ToolResult(
        summary=f"最新财经快讯（{len(rows)} 条）：\n" + "\n".join(lines),
        card=card_news("财经快讯", rows),
        data=items,
    )


@tool(
    "market_review",
    "生成每日行情总结：结合全球指数、A 股技术面、资金面与新闻面，输出一篇完整复盘。"
    "用户问『今天复盘』『写个行情总结』『今天市场怎么看』时使用。",
    title="每日复盘",
    parameters={
        "type": "object",
        "properties": {
            "style": {"type": "string", "enum": ["professional", "vivid", "concise"],
                      "description": "professional=专业，vivid=生动，concise=简洁，默认 professional"},
        },
    },
    keywords=["复盘", "行情总结", "今天怎么看", "市场总结", "每日总结", "总结一下"],
)
def market_review(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from services.market_review import generate_market_review

    style = str(args.get("style") or "professional")
    res = generate_market_review(style=style)
    article = res.get("article") or ""
    return ToolResult(
        summary=f"{res.get('title', '行情总结')}（{res.get('source', '')}）：\n{article}",
        card=card_note(res.get("title") or "每日行情总结", article),
        data=res,
    )


@tool(
    "datacenter_modules",
    "列出同花顺数据中心支持的全部模块（资金流、龙虎榜、大宗交易、融资融券、业绩预告等 31 个），"
    "以及每个模块的 key。用户问『数据中心有什么』时使用。",
    title="数据中心目录",
    parameters={"type": "object", "properties": {}, "required": []},
    keywords=["数据中心", "同花顺数据", "有哪些数据", "模块"],
)
def datacenter_modules(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from data_sources.data_center import GROUPS, MODULES

    lines, rows = [], []
    for key, conf in MODULES.items():
        group = GROUPS.get(conf.get("group"), conf.get("group", "")) if isinstance(GROUPS, dict) else conf.get("group", "")
        if isinstance(group, dict):
            group = group.get("name", "")
        rows.append({"key": key, "name": conf.get("name", key), "group": str(group)})
        lines.append(f"{conf.get('name', key)}（{key}）· {group}")

    return ToolResult(
        summary=f"数据中心共 {len(rows)} 个模块：\n" + "\n".join(lines),
        card=card_table("数据中心模块", [
            {"key": "name", "label": "模块", "align": "left"},
            {"key": "group", "label": "分组", "align": "left"},
            {"key": "key", "label": "标识", "align": "right"},
        ], rows),
        data=rows,
    )


@tool(
    "datacenter_query",
    "查询同花顺数据中心某个模块的明细数据。module 取自 datacenter_modules 的 key，"
    "例如 longhu=龙虎榜、dzjy=大宗交易、rzrq=融资融券、yjyg=业绩预告、ggzjl=个股资金流。",
    title="数据中心查询",
    parameters={
        "type": "object",
        "properties": {
            "module": {"type": "string", "description": "模块 key，如 longhu / dzjy / rzrq / yjyg"},
            "board": {"type": "string", "description": "资金流模块的周期：空=即时，3/5/10/20=日排行"},
            "limit": {"type": "integer", "description": "默认 10，最大 30"},
        },
        "required": ["module"],
    },
    keywords=["龙虎榜", "大宗交易", "融资融券", "业绩预告", "限售解禁", "市盈率", "数据排行"],
)
def datacenter_query(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from data_sources.data_center import MODULES, fetch_module

    module = str(args.get("module") or "").strip()
    if module not in MODULES:
        return ToolResult.fail(f"未知模块 {module}，可用模块请先调用 datacenter_modules")
    limit = max(1, min(int(args.get("limit") or 10), 30))

    res = fetch_module(module, board=str(args.get("board") or ""))
    if not res.get("ok"):
        return ToolResult.fail(res.get("msg") or "该模块数据暂不可用")

    cols = (res.get("columns") or [])[:6]
    raw = (res.get("rows") or [])[:limit]
    table_cols = [{"key": c, "label": c, "align": "right" if i else "left"} for i, c in enumerate(cols)]
    table_rows = [{c: r.get(c, "") for c in cols} for r in raw]

    lines = [" | ".join(cols)]
    lines += [" | ".join(str(r.get(c, "")) for c in cols) for r in raw]

    return ToolResult(
        summary=f"{res.get('name', module)}：\n" + "\n".join(lines),
        card=card_table(res.get("name") or module, table_cols, table_rows),
        data=res,
    )


@tool(
    "strategy_stats",
    "查询已保存的策略回测统计（胜率、盈亏比、最大回撤等）。用户问『策略胜率』『回测结果』时使用。",
    title="策略统计",
    parameters={"type": "object", "properties": {}, "required": []},
    keywords=["策略", "胜率", "回测", "盈亏比", "统计"],
)
def strategy_stats(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from services.stats import list_strategy_stats

    items = list_strategy_stats() or []
    if not items:
        return ToolResult(summary="还没有保存过策略统计。可以在「回测」页跑一次并保存。")

    rows = []
    for s in items[:30]:
        rows.append({
            "code": s.get("code", ""),
            "name": s.get("name", ""),
            "win_rate": s.get("win_rate"),
            "trades": s.get("trades") or s.get("total"),
            "profit": s.get("total_return") or s.get("profit_pct"),
        })

    return ToolResult(
        summary=f"共 {len(items)} 条策略统计：\n" + "\n".join(
            f"{s.get('code')} {s.get('name', '')} 胜率{s.get('win_rate', '-')}% 交易{s.get('trades', '-')}次"
            for s in items[:20]),
        card=card_table("策略统计", [
            {"key": "name", "label": "标的", "align": "left"},
            {"key": "win_rate", "label": "胜率%", "align": "right"},
            {"key": "trades", "label": "次数", "align": "right"},
        ], rows),
        data=items,
    )


@tool(
    "navigate",
    "打开应用内的某个页面。当用户说『打开/去看看/跳到某页』或需要展示更完整信息时调用。"
    "可选 page：home 今日、market 行情、money 资金流向、monitor 监控、chat AI 对话、"
    "datacenter 数据中心、news 快讯、backtest 回测、settings 设置。",
    title="页面跳转",
    parameters={
        "type": "object",
        "properties": {
            "page": {"type": "string", "enum": list(_PAGES.keys()), "description": "目标页面"},
            "code": {"type": "string", "description": "可选，页面要聚焦的标的代码"},
        },
        "required": ["page"],
    },
    keywords=["打开", "跳转", "去资金流", "去监控", "去行情", "看一下页面"],
)
def navigate(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    page = str(args.get("page") or "").strip()
    if page not in _PAGES:
        return ToolResult.fail(f"未知页面 {page}")
    params = {}
    if args.get("code"):
        params["code"] = str(args["code"]).strip()

    return ToolResult(
        summary=f"已为用户打开「{_PAGES[page]}」页。",
        actions=[{"label": f"打开{_PAGES[page]}", "action": {"type": "navigate", "page": page, "params": params}}],
    )


@tool(
    "help",
    "介绍你能做什么。用户问『你能干嘛』『怎么用』『有哪些功能』，或问题明显超出能力范围时使用。",
    title="能力说明",
    parameters={"type": "object", "properties": {}, "required": []},
    keywords=["你能做什么", "怎么用", "帮助", "功能", "help", "你是谁"],
)
def help_tool(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    text = (
        "我是游龙 Agent，直接连着实时的行情与资金数据，可以帮你：\n\n"
        "· **看行情**：大盘指数、ETF 排行、美股 ETF、个股实时报价、K 线走势\n"
        "· **看资金**：单只标的资金流、主力资金榜、行业/概念板块资金、市场情绪复盘\n"
        "· **盯监控**：查看监控池、触发信号、把标的加入监控、扫描一次信号\n"
        "· **读资讯**：财经快讯、每日行情复盘\n"
        "· **查数据**：同花顺数据中心 31 个模块（龙虎榜、大宗交易、融资融券、业绩预告…）\n\n"
        "也可以直接说『打开资金流向页』，我会帮你跳转。"
    )
    return ToolResult(summary=text, card=card_note("我能做什么", text))


@tool(
    "daily_brief",
    "读取系统当前时段的自动研判：盘前早报（隔夜外盘 + 财经快讯 + 昨日资金）、"
    "盘中机会（B买点/K线做多/放量）、盘后复盘（涨跌家数、资金方向、明日关注）。"
    "用户问『今天怎么看』『盘前有什么消息』『帮我复盘』『明天关注什么』时使用；"
    "这是系统已经算好的结论，比自己重新调一堆工具更快。",
    title="时段研判",
    parameters={"type": "object", "properties": {}, "required": []},
    keywords=["今天怎么看", "盘前", "早报", "复盘", "明天关注", "明日", "隔夜", "怎么看"],
)
def daily_brief(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
    from services.daily_agent import get_brief

    data = get_brief()
    status = data.get("status")
    phase = data.get("phase_label") or ""

    if status in ("generating", "idle") or not (data.get("narrative") or data.get("points")):
        return ToolResult(
            summary=f"{phase}研判正在生成中，还没有可用内容。",
            answer=f"{phase}研判正在生成，大约 20-40 秒后就好。你也可以直接问我具体标的的资金或信号。",
        )

    points = data.get("points") or []
    actions = data.get("actions") or []
    narrative = (data.get("narrative") or "").strip()

    lines = [f"{phase}研判（{data.get('date', '')} {data.get('generated_at', '')}）",
             f"结论：{data.get('headline', '')}"]
    lines += [f"- {p}" for p in points]
    lines += [f"· {a}" for a in actions]
    if narrative:
        lines.append("正文：" + narrative[:600])

    return ToolResult(
        summary="\n".join(lines),
        answer=narrative or (data.get("headline") or ""),
        actions=[{"label": "回首页看完整研判", "action": {"type": "navigate", "page": "home"}}],
        data=data,
    )
