# -*- coding: utf-8 -*-
"""
Agent 工具集 — 每个工具：名称、描述、参数解析、执行、结果格式化。
供 Agent 大脑调度，也可被 API 直接调用。
"""
from __future__ import annotations

import logging
import re
from typing import Any, Callable

from config import ETF_TOP_N
from data_sources.etf import get_etf_by_keyword, merge_etf_data
from data_sources.hot_money import get_hot_money_summary
from data_sources.kline import is_trading_session, scan_long_signals
from data_sources.resonance import scan_resonance_signals
from data_sources.news import fetch_all_news, news_to_text
from data_sources.quotes import fetch_quotes
from services.journal import list_signals
from services.symbols import extract_codes, is_etf_code
from services.watchlist import build_watchlist, load_watchlist

logger = logging.getLogger(__name__)


# ---------- 工具实现 ----------

def tool_etf_quotes(args: dict[str, Any]) -> dict[str, Any]:
    """ETF 行情查询：keyword 可选（代码/名称），limit 数量。"""
    keyword = str(args.get("keyword") or "").strip()
    limit = min(int(args.get("limit") or 10), 50)
    if keyword:
        data = get_etf_by_keyword(keyword, top_n=limit)
    else:
        data = merge_etf_data(limit=min(ETF_TOP_N, 100))[:limit]
    return {"ok": True, "type": "etf_quotes", "data": data, "keyword": keyword}


def tool_stock_quotes(args: dict[str, Any]) -> dict[str, Any]:
    """个股行情：codes 逗号分隔。"""
    codes = [c.strip() for c in str(args.get("codes") or "").replace("，", ",").split(",") if c.strip()]
    if not codes:
        return {"ok": False, "type": "stock_quotes", "data": [], "msg": "缺少股票代码"}
    quotes = fetch_quotes(codes)
    data = []
    for c in codes:
        q = quotes.get(c.lower())
        if q:
            data.append(q)
    return {"ok": True, "type": "stock_quotes", "data": data}


def tool_hot_money(args: dict[str, Any]) -> dict[str, Any]:
    """热门资金榜：个股+ETF 主力净流入。"""
    top = min(int(args.get("limit") or 10), 20)
    summary = get_hot_money_summary(top_stocks=top, top_etfs=top)
    return {"ok": True, "type": "hot_money", "data": summary}


def tool_market_news(args: dict[str, Any]) -> dict[str, Any]:
    """财经新闻：财联社+华尔街见闻快讯。"""
    limit = min(int(args.get("limit") or 15), 40)
    items = fetch_all_news(max_items_per_source=limit)
    return {"ok": True, "type": "market_news", "data": items[:limit]}


def tool_watchlist(args: dict[str, Any]) -> dict[str, Any]:
    """监控池：多来源加权评分标的池。"""
    refresh = str(args.get("refresh") or "").lower() in ("1", "true", "yes")
    pool = build_watchlist() if refresh else (load_watchlist() or build_watchlist())
    return {"ok": True, "type": "watchlist", "data": pool}


def tool_signals(args: dict[str, Any]) -> dict[str, Any]:
    """监控信号日志（K线做多/放量/情绪共振）。"""
    sig_type = str(args.get("type") or "").strip() or None
    limit = min(int(args.get("limit") or 30), 100)
    return {"ok": True, "type": "signals", "data": list_signals(sig_type, limit)}


def tool_scan_signals(args: dict[str, Any]) -> dict[str, Any]:
    """执行一次信号扫描：盘中扫 K 线做多，收盘后/盘前扫日线情绪共振。"""
    pool = load_watchlist() or {}
    codes = [s["code"] for s in (pool.get("stocks") or [])]
    if not codes:
        return {"ok": False, "type": "scan_signals", "data": [], "msg": "监控池为空，请先构建"}
    if not is_trading_session():
        hits = scan_resonance_signals(codes)
        return {
            "ok": True, "type": "scan_signals", "data": hits,
            "msg": "当前非交易时段：已扫描日线情绪-形态-趋势共振，监控池共 %d 只。" % len(codes),
            "scanned": len(codes),
        }
    hits = scan_long_signals(codes)
    return {"ok": True, "type": "scan_signals", "data": hits, "scanned": len(codes)}


def tool_market_overview(args: dict[str, Any]) -> dict[str, Any]:
    """市场概览：全球大盘指数（A股/港股/韩股/美股）。"""
    from config import MARKET_INDEXES
    from data_sources.global_indexes import fetch_global_indexes
    quotes = fetch_quotes([c for c, _n in MARKET_INDEXES])
    data = []
    for c, default_name in MARKET_INDEXES:
        q = quotes.get(c.lower())
        if q:
            q["name"] = q.get("name") or default_name
            q["market"] = "A股"
            data.append(q)
    data.extend(fetch_global_indexes())
    return {"ok": True, "type": "market_overview", "data": data}


# ---------- 工具注册表 ----------

class AgentTool:
    def __init__(self, name: str, description: str, handler: Callable, keywords: list[str] | None = None):
        self.name = name
        self.description = description
        self.handler = handler
        self.keywords = keywords or []

    def run(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            return self.handler(args)
        except Exception as e:
            logger.exception("工具 %s 执行失败", self.name)
            return {"ok": False, "type": self.name, "data": [], "msg": f"执行失败: {e}"}


TOOLS: list[AgentTool] = [
    AgentTool("market_overview", "查询大盘指数（A股/港股/韩股/美股全球指数）",
              tool_market_overview, ["大盘", "指数", "上证", "深成", "创业板指", "沪深300", "市场概览",
                                     "今天行情", "股市怎么样", "恒生", "纳斯达克", "道琼斯", "标普", "KOSPI", "韩国", "美股", "港股"]),
    AgentTool("etf_quotes", "查询 ETF 行情（支持按代码/名称搜索，默认按主力净流入榜）",
              tool_etf_quotes, ["ETF", "etf", "基金行情", "基金涨幅"]),
    AgentTool("stock_quotes", "查询个股行情（需要股票代码）",
              tool_stock_quotes, ["股价", "个股", "股票行情", "查一下", "报价"]),
    AgentTool("hot_money", "查询热门资金榜（个股/ETF 主力净流入排行）",
              tool_hot_money, ["资金", "主力", "净流入", "热门", "异动", "排行"]),
    AgentTool("market_news", "查询财经新闻快讯（财联社/华尔街见闻）",
              tool_market_news, ["新闻", "快讯", "消息", "资讯", "财经", "电报", "热点"]),
    AgentTool("watchlist", "查询/刷新监控池（多来源加权评分标的）",
              tool_watchlist, ["监控池", "自选", "监控列表", "关注标的", "watchlist"]),
    AgentTool("signals", "查询监控信号日志（K线做多/放量/情绪共振信号）",
              tool_signals, ["信号", "监控信号", "K线信号", "做多", "共振", "穿头破脚", "情绪"]),
    AgentTool("scan_signals", "对监控池执行一次信号扫描（盘中K线做多，盘后日线情绪共振）",
              tool_scan_signals, ["扫描", "检测信号", "触发扫描", "共振扫描"]),
]


def match_tool(text: str) -> AgentTool | None:
    """意图匹配：关键词打分。"""
    text_l = text.lower()
    best: AgentTool | None = None
    best_score = 0
    for tool in TOOLS:
        score = 0
        for kw in tool.keywords:
            if kw.lower() in text_l:
                score += 1
        if score > best_score:
            best_score = score
            best = tool
    # 文本中含 6 位代码 → 优先个股/ETF 行情
    codes = extract_codes(text)
    if codes:
        if all(is_etf_code(c) for c in codes):
            return next(t for t in TOOLS if t.name == "etf_quotes")
        return next(t for t in TOOLS if t.name == "stock_quotes")
    return best if best_score > 0 else None


def parse_args(text: str, tool: AgentTool) -> dict[str, Any]:
    """从自然语言中提取工具参数。"""
    args: dict[str, Any] = {}
    codes = extract_codes(text)
    if codes:
        args["codes"] = ",".join(codes)
        args["keyword"] = codes[0] if tool.name in ("etf_quotes",) else None
    if tool.name == "etf_quotes":
        args.setdefault("keyword", "")
        args.setdefault("limit", 10)
    if tool.name in ("hot_money", "market_news"):
        m = re.search(r"(\d+)\s*(?:条|只|个)", text)
        if m:
            args["limit"] = int(m.group(1))
        else:
            args.setdefault("limit", 10)
    if tool.name == "watchlist" and any(k in text for k in ("刷新", "重建", "更新")):
        args["refresh"] = "true"
    return args
