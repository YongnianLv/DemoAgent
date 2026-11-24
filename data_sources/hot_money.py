# -*- coding: utf-8 -*-
"""
热门资金榜 — 东方财富 push2 接口。
- 个股主力净流入榜（可选全市场/沪深主板）
- ETF 主力净流入榜
参考自 YL 项目 a_stock_signal.py 的 get_hot_stocks / get_hot_etfs，优化：
合并请求、补充行情字段、统一异常处理。
"""
from __future__ import annotations

import logging
import time
from typing import Any

from config import HOT_TOP_N
from data_sources.http import get_json
from services.symbols import is_etf_code, is_main_board_stock

logger = logging.getLogger(__name__)

EM_CLIST = "https://push2.eastmoney.com/api/qt/clist/get"
EM_REFERER = "https://quote.eastmoney.com/"
EM_UT = "bd1d9ddb04089700cf9c27f6f7426281"

_cache: dict[str, Any] = {}
_cache_expires = 0.0

# 磁盘持久化缓存：东财偶发断连时回退最近一次成功数据
_HM_CACHE_FILE = None


def _hm_cache_path() -> Any:
    global _HM_CACHE_FILE
    if _HM_CACHE_FILE is None:
        from pathlib import Path
        _HM_CACHE_FILE = Path(__file__).resolve().parent.parent / "data" / "hot_money_cache.json"
    return _HM_CACHE_FILE


def _save_hot_money_cache(summary: dict[str, Any]) -> None:
    try:
        import json
        path = _hm_cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"saved_at": time.strftime("%Y-%m-%d %H:%M:%S"), "summary": summary}, f, ensure_ascii=False)
    except Exception as e:
        logger.warning("资金榜磁盘缓存写入失败: %s", e)


def _load_hot_money_cache() -> dict[str, Any] | None:
    try:
        import json
        path = _hm_cache_path()
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d.get("summary")
    except Exception as e:
        logger.warning("资金榜磁盘缓存读取失败: %s", e)
        return None


def _em_get(params: dict, source: str) -> list[dict[str, Any]]:
    data = get_json(
        EM_CLIST,
        params={"pn": 1, "pz": params.get("pz", 20), "po": 1, "np": 1,
                "ut": EM_UT, "fltt": 2, "invt": 2,
                "fid": "f62", "fs": params["fs"], "fields": "f12,f14,f2,f3,f62,f184"},
        headers={"Referer": EM_REFERER},
        default=None,
        source=source,
        retries=1,
        timeout=(3, 8),
    )
    if not data or not data.get("data"):
        return []
    return (data["data"].get("diff") or [])


def get_hot_stocks(top_n: int | None = None, all_boards: bool = True) -> list[dict[str, Any]]:
    """
    个股主力净流入榜。
    返回 [{code, name, price, change_percent, main_net_flow, main_flow_ratio}]
    """
    top_n = top_n or HOT_TOP_N
    fs = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23" if all_boards else "m:0+t:6,m:1+t:2"
    items = _em_get({"pz": top_n, "fs": fs}, "hot_stocks")
    result = []
    for it in items:
        code = str(it.get("f12", ""))
        name = str(it.get("f14", ""))
        if not code or "ST" in name.upper():
            continue
        if not all_boards and not is_main_board_stock(code):
            continue
        result.append({
            "code": code,
            "name": name,
            "price": it.get("f2"),
            "change_percent": it.get("f3"),
            "main_net_flow": it.get("f62"),
            "main_flow_ratio": it.get("f184"),
        })
        if len(result) >= top_n:
            break
    return result


def get_hot_etfs(top_n: int | None = None) -> list[dict[str, Any]]:
    """ETF 主力净流入榜。"""
    top_n = top_n or HOT_TOP_N
    items = _em_get({"pz": top_n * 3, "fs": "b:MK0021,b:MK0022,b:MK0023,b:MK0024"}, "hot_etfs")
    result = []
    for it in items:
        code = str(it.get("f12", ""))
        name = str(it.get("f14", ""))
        if not code or not is_etf_code(code):
            continue
        result.append({
            "code": code,
            "name": name,
            "price": it.get("f2"),
            "change_percent": it.get("f3"),
            "main_net_flow": it.get("f62"),
            "main_flow_ratio": it.get("f184"),
        })
        if len(result) >= top_n:
            break
    return result


def get_hot_money_summary(top_stocks: int | None = None, top_etfs: int | None = None) -> dict[str, Any]:
    """热门资金汇总（带内存 + 磁盘缓存），供 Agent/前端使用。东财断连时回退磁盘缓存。"""
    global _cache_expires
    now = time.time()
    if _cache and _cache_expires > now:
        return _cache

    stocks = get_hot_stocks(top_stocks or 10)
    etfs = get_hot_etfs(top_etfs or 10)
    if stocks or etfs:
        summary = {
            "stocks": stocks,
            "etfs": etfs,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        _cache.clear()
        _cache.update(summary)
        _cache_expires = now + 60
        _save_hot_money_cache(summary)  # 成功时落盘
        return summary

    # 全部失败 → 回退磁盘缓存（标注数据时间）
    cached = _load_hot_money_cache()
    if cached:
        logger.warning("东财资金接口全部失败，回退磁盘缓存（%s）", cached.get("updated_at", "?"))
        return cached
    return {"stocks": [], "etfs": [], "updated_at": time.strftime("%Y-%m-%d %H:%M:%S")}
