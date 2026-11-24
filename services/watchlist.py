# -*- coding: utf-8 -*-
"""
监控池构建 — 多来源加权评分（参考 YL 项目 watchlist 评分机制）：
- 问财选股命中（权重 2）
- 慧博/热门研报（权重 2，预留）
- 热门资金个股（权重 1）
- 热门资金 ETF（权重 1）
- 用户自定义（权重 1）
按分数降序截取 WATCHLIST_MAX_STOCKS 只。
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from config import MONITOR_POOL_FILE
from data_sources.hot_money import get_hot_etfs, get_hot_stocks
from data_sources.wencai import search_wencai
from services.settings import get_monitor
from services.symbols import is_etf_code, normalize_code

logger = logging.getLogger(__name__)

SOURCE_WEIGHTS = {"wencai": 2, "hibor": 2, "hot_stock": 1, "hot_etf": 1, "custom": 1}


def build_watchlist(
    use_wencai: bool = True,
    custom_codes: list[str] | None = None,
    max_stocks: int | None = None,
) -> dict[str, Any]:
    """构建评分监控池（问财/热门资金并行采集）。返回 {updated_at, stocks, meta}"""
    from concurrent.futures import ThreadPoolExecutor
    mon = get_monitor()
    max_stocks = max_stocks or mon.get("watchlist_max") or WATCHLIST_MAX_STOCKS
    wencai_top_n = int(mon.get("wencai_top_n") or 15)
    scores: dict[str, dict[str, Any]] = {}

    def add(code: str, name: str, source: str):
        c = normalize_code(code)
        if not c:
            return
        entry = scores.setdefault(c, {"code": c, "name": name or c, "score": 0, "sources": [],
                                      "asset": "etf" if is_etf_code(c) else "stock"})
        if source not in entry["sources"]:
            entry["sources"].append(source)
            entry["score"] += SOURCE_WEIGHTS.get(source, 1)
        if name and entry["name"] in (c, ""):
            entry["name"] = name

    def collect_wencai():
        """问财选股：苛刻问句 + 宽松问句并行（问句与 TopN 可在设置页配置）。"""
        from concurrent.futures import ThreadPoolExecutor
        questions = [mon.get("wencai_question"), mon.get("wencai_question_loose")]

        def run(q: str) -> None:
            try:
                for item in search_wencai(q, top_n=wencai_top_n):
                    add(item.get("code", ""), item.get("name", ""), "wencai")
            except Exception as e:
                logger.warning("问财问句失败 [%s]: %s", (q or "")[:20], e)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run, q) for q in questions]
            for f in futures:
                try:
                    f.result(timeout=16)  # 单问句最多 16s（内部另有 15s 硬超时）
                except Exception:
                    pass

    def collect_hot_stocks():
        try:
            for it in get_hot_stocks(top_n=15):
                add(it["code"], it["name"], "hot_stock")
        except Exception as e:
            logger.warning("热门个股获取失败: %s", e)
        # 股票兜底：东财热门榜失败时用内置热门股票清单，保证监控池有股票
        if not any("hot_stock" in s.get("sources", []) for s in scores.values()):
            try:
                from config import BUILTIN_HOT_STOCKS
                for c, n in BUILTIN_HOT_STOCKS[:20]:
                    add(c, n, "hot_stock")
            except Exception as e:
                logger.warning("内置热门股票兜底失败: %s", e)

    def collect_hot_etfs():
        try:
            for it in get_hot_etfs(top_n=15):
                add(it["code"], it["name"], "hot_etf")
        except Exception as e:
            logger.warning("热门ETF获取失败: %s", e)
        # ETF 兜底：内置清单（保证监控池有 ETF 标的）
        if not any("hot_etf" in s.get("sources", []) for s in scores.values()):
            try:
                from config import BUILTIN_ETFS
                for c, n, _cat in BUILTIN_ETFS[:20]:
                    add(c, n, "hot_etf")
            except Exception as e:
                logger.warning("内置ETF兜底失败: %s", e)

    tasks = []
    if use_wencai:
        tasks.append(collect_wencai)
    tasks.extend([collect_hot_stocks, collect_hot_etfs])

    from concurrent.futures import ThreadPoolExecutor, TimeoutError as _TimeoutError
    if tasks:
        pool = ThreadPoolExecutor(max_workers=min(len(tasks), 3))
        futures = [pool.submit(t) for t in tasks]
        for f in futures:
            try:
                f.result(timeout=20)  # 硬超时，防止 DNS/接口卡死拖垮整个构建
            except _TimeoutError:
                logger.warning("监控池采集任务超时，已跳过该来源")
            except Exception as e:
                logger.warning("监控池采集任务异常: %s", e)
        pool.shutdown(wait=False)  # 不等待卡住的线程，后台自然结束

    # 自定义
    for c in (custom_codes or []):
        add(c, "", "custom")

    # 股票 / ETF 均衡截取：各占一半配额，保证两类都有
    all_sorted = sorted(scores.values(), key=lambda x: (x["score"], x["code"]), reverse=True)
    stocks_s = [s for s in all_sorted if s.get("asset") == "stock"]
    stocks_e = [s for s in all_sorted if s.get("asset") == "etf"]
    half = max_stocks // 2
    stocks = stocks_s[:half] + stocks_e[:half]
    if len(stocks) < max_stocks:
        remain = stocks_s[half:] + stocks_e[half:]
        stocks += remain[:max_stocks - len(stocks)]
    stocks.sort(key=lambda x: (x["score"], x["code"]), reverse=True)

    pool = {
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(stocks),
        "stocks": stocks,
    }
    try:
        MONITOR_POOL_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(MONITOR_POOL_FILE, "w", encoding="utf-8") as f:
            json.dump(pool, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error("监控池写入失败: %s", e)
    from services.db import save_pool_db
    save_pool_db(pool)
    return pool


def load_watchlist() -> dict[str, Any] | None:
    """读取最近一次构建的监控池。"""
    from services.db import load_pool_db
    db_pool = load_pool_db()
    if db_pool is not None:
        return db_pool
    try:
        if MONITOR_POOL_FILE.exists():
            with open(MONITOR_POOL_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.warning("监控池读取失败: %s", e)
    return None


def _save_pool(pool: dict[str, Any]) -> None:
    """把监控池写回磁盘（保留手动增删的标的）。"""
    try:
        MONITOR_POOL_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(MONITOR_POOL_FILE, "w", encoding="utf-8") as f:
            json.dump(pool, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error("监控池写入失败: %s", e)
    from services.db import save_pool_db
    save_pool_db(pool)


def add_manual_stock(code: str, name: str = "") -> dict[str, Any] | None:
    """手动向监控池添加一个标的（评分1，来源 custom）。"""
    c = normalize_code(code)
    if not c:
        return None
    pool = load_watchlist() or {"updated_at": "", "count": 0, "stocks": []}
    stocks = pool.setdefault("stocks", [])
    if any(s.get("code") == c for s in stocks):
        return pool
    stocks.append({
        "code": c,
        "name": (name or "").strip() or c,
        "score": 1,
        "sources": ["custom"],
        "asset": "etf" if is_etf_code(c) else "stock",
    })
    pool["count"] = len(stocks)
    pool["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _save_pool(pool)
    return pool


def remove_manual_stock(code: str) -> dict[str, Any] | None:
    """从监控池移除一个标的（手动添加的优先；也允许移除自动构建项）。"""
    c = normalize_code(code)
    if not c:
        return None
    pool = load_watchlist()
    if not pool:
        return pool
    stocks = pool.get("stocks") or []
    new_stocks = [s for s in stocks if s.get("code") != c]
    if len(new_stocks) == len(stocks):
        return pool
    pool["stocks"] = new_stocks
    pool["count"] = len(new_stocks)
    pool["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _save_pool(pool)
    return pool
