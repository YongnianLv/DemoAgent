# -*- coding: utf-8 -*-
"""情绪-形态-趋势共振信号 —— 数据获取与缓存适配层。

策略逻辑已抽到 `strategy/resonance.py`（纯函数，信号/回测共用，expanding-window），
本文件只负责：
  1. 从新浪日K + 东财资金流取数；
  2. 读设置页参数（`_strategy_params`）；
  3. 结果缓存（`_marks_cache`）；
  4. 对外稳定接口（`check_resonance_signal` / `scan_resonance_signals` /
     `compute_signal_marks_and_details`）。

为兼容既有调用方，这里 re-export 了策略纯函数与常量名。
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any

from config import KLINE_WORKERS
from data_sources.fund_flow import get_fund_flow
from data_sources.kline import fetch_klines
from services.cache import TTLCache
from services.settings import get_monitor
from strategy.resonance import (  # noqa: F401  re-export 供旧调用方使用
    MA_PERIOD,
    MIN_MAIN_RATIO,
    SIGNAL_TYPE,
    STOP_LOSS,
    STRATEGY_NAME,
    STRATEGY_VERSION,
    compute_marks,
    dynamic_ratio_threshold,
    evaluate_exit,
    evaluate_resonance,
    last_confirmed_index,
    ratio_to_decimal,
)

logger = logging.getLogger(__name__)

# B/S 标记缓存：避免每次打开资金流向页都重复拉取日K/资金流。
# 键含策略参数指纹，配置变更后即使不重启也会自动按新参数重算。
MARKS_CACHE_TTL = 1800               # 30 分钟
_marks_cache: TTLCache = TTLCache(ttl=MARKS_CACHE_TTL, maxsize=256)


def _flag(v: Any, default: bool = True) -> bool:
    if v is None or v == "":
        return default
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _num(v: Any, default: float, cast=float) -> float:
    try:
        return cast(v)
    except (TypeError, ValueError):
        return default


def _strategy_params() -> dict[str, Any]:
    """从设置页读取情绪-形态-趋势共振策略参数（可在【设置→监控策略】调整）。

    返回结构与旧实现一致，`strategy_version` 由策略引擎常量决定。
    """
    mon = get_monitor() or {}
    return {
        "strategy_version": STRATEGY_VERSION,
        "percentile": int(_num(mon.get("resonance_p75"), 75, int)),
        "min_ratio_pct": float(_num(mon.get("resonance_min_ratio"), 5)),
        "breakout_mode": str(mon.get("resonance_breakout_mode") or "high").lower(),
        "momentum_days": max(2, int(_num(mon.get("resonance_momentum_days"), 14, int))),
        "momentum_min_pct": float(_num(mon.get("resonance_momentum_min"), 0)),
        "volume_enabled": _flag(mon.get("resonance_volume_enabled"), False),
        "volume_multiple": max(0.0, float(_num(mon.get("resonance_volume_multiple"), 0.8))),
        "ma20_enabled": _flag(mon.get("resonance_ma20_enabled"), False),
        "ma20_mode": str(mon.get("resonance_ma20_mode") or "rising").lower(),
        "weak_days": max(1, int(_num(mon.get("resonance_weak_days"), 2, int))),
        "stop_loss": -abs(float(_num(mon.get("resonance_stop_loss"), 5))) / 100.0,
        "weak_use_p75": _flag(mon.get("resonance_weak_use_p75"), True),
        "weak_pct": abs(float(_num(mon.get("resonance_weak_pct"), 5))),
    }


def check_resonance_signal(code: str, force: bool = False) -> dict[str, Any] | None:
    """检测单只标的的共振买入信号（仅评估最近一个已收盘的交易日）。

    注意：这里用整段历史算分位阈值是安全的 —— 它只评估「最新一天」，而此刻
    全部历史都已知，不存在前视。历史逐日回看才需要 expanding-window（见
    strategy.compute_marks）。
    """
    code = str(code).strip()
    try:
        rows = fetch_klines(code, scale=240, limit=60)
        flow = get_fund_flow(code, force=force)
    except Exception as e:
        logger.debug("共振策略数据获取失败 %s: %s", code, e)
        return None

    if len(rows) < MA_PERIOD + 1:
        return None
    history = (flow or {}).get("history") or []
    flows_by_date = {
        str(h.get("date") or "")[:10]: h
        for h in history
        if h.get("main_ratio") is not None and h.get("main_net_yi") is not None
    }
    if not flows_by_date:
        return None
    params = _strategy_params()
    threshold_pct = dynamic_ratio_threshold(
        [float(h.get("main_ratio")) for h in history if h.get("main_ratio") is not None],
        percentile=params["percentile"],
        fallback=params["min_ratio_pct"],
    )
    min_ratio = threshold_pct / 100.0

    idx = last_confirmed_index(rows)
    if idx < MA_PERIOD:
        return None

    ok, detail = evaluate_resonance(rows, flows_by_date, idx, min_ratio=min_ratio, cfg=params)
    if not ok or detail is None:
        return None

    entry_ref = None
    if idx + 1 < len(rows):
        entry_ref = round(float(rows[idx + 1].get("open") or 0), 2) or None

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return {
        "code": code,
        "name": (flow or {}).get("name") or code,
        "price": round(detail["close"], 2),
        "signal_type": SIGNAL_TYPE,
        "strategy": STRATEGY_NAME,
        "date": detail["date"],
        "entry_ref": entry_ref,
        "main_ratio": round(float(detail["main_ratio"] or 0), 2),
        "main_net_yi": round(float(detail["main_net_yi"] or 0), 4),
        "momentum7": round(float(detail["momentum7"] or 0) * 100, 2),
        "prev_high": round(detail["prev_high"], 2),
        "prev_low": round(detail["prev_low"], 2),
        "strategy_version": params.get("strategy_version"),
        "signal_time": now_str,
        "created_at": now_str,
        "note": "收盘确认 · 次日开盘买入",
    }


def scan_resonance_signals(
    codes: list[str],
    workers: int | None = None,
) -> list[dict[str, Any]]:
    """并发扫描监控池，返回共振买入信号列表。"""
    if not codes:
        return []
    workers = min(workers or KLINE_WORKERS, len(codes))
    signals = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(check_resonance_signal, c): c for c in codes}
        for future in as_completed(futures):
            try:
                sig = future.result()
                if sig:
                    signals.append(sig)
            except Exception as e:
                logger.debug("共振扫描失败 %s: %s", futures[future], e)
    return signals


def compute_signal_marks_and_details(code: str) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """把「日K + 主力资金流」完整跑一遍共振策略状态机（带缓存）。

    返回 (marks, details)，口径与旧实现一致；分位阈值改为 expanding-window，
    策略版本由 `strategy/resonance.py` 的 STRATEGY_VERSION 决定。
    """
    code = str(code).strip()
    now = time.time()
    params = _strategy_params()
    param_sig = repr(sorted(params.items()))
    cache_key = (code, param_sig)
    cached = _marks_cache.get(cache_key)
    if cached and now - cached[0] < MARKS_CACHE_TTL:
        return cached[1], cached[2]
    try:
        rows = fetch_klines(code, scale=240, limit=500)
        flow = get_fund_flow(code)
    except Exception as e:
        logger.debug("共振信号标记数据获取失败 %s: %s", code, e)
        return {}, {}

    history = (flow or {}).get("history") or []
    flows_by_date = {
        str(h.get("date") or "")[:10]: h
        for h in history
        if h.get("main_ratio") is not None and h.get("main_net_yi") is not None
    }
    marks, details = compute_marks(rows, flows_by_date, params)
    _marks_cache[cache_key] = (time.time(), marks, details)
    return marks, details


def compute_signal_marks(code: str) -> dict[str, str]:
    """返回 {日期: 'B'|'S'|'BS'}（详情版见 compute_signal_marks_and_details）。"""
    marks, _details = compute_signal_marks_and_details(code)
    return marks
