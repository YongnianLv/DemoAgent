# -*- coding: utf-8 -*-
"""研判自动归因 —— 用下一交易日行情对带方向预期的研判打 hit / miss。

口径（保守、可解释）：
- 只归因带 `expected_direction`（up / down）且 `reference_date` 的记录；
- `reference_date` 是「盘前研判」发出的那个交易日 d；
- 实际涨跌 = 参考标的在 d 日的涨跌幅（close[d] 相对前一个交易日 close）；
- 阈值内视为 flat → inconclusive（不给结论，避免把小波动硬判对错）。

自动归因只需在盘后/次日跑一次（如调度器日终任务），把 pending 记录回填成 realized。
"""
from __future__ import annotations

import logging
import time
from bisect import bisect_left, bisect_right
from typing import Any

logger = logging.getLogger(__name__)

FLAT_THRESHOLD_PCT = 0.2   # |涨跌| < 0.2% 视为 flat，不给 hit/miss


def evaluate_direction(expected: str, actual_pct: float | None,
                       flat_threshold_pct: float = FLAT_THRESHOLD_PCT) -> str:
    """把「方向预期 vs 实际涨跌」映射为 hit / miss / inconclusive。"""
    if expected not in ("up", "down") or actual_pct is None:
        return "inconclusive"
    if abs(actual_pct) < flat_threshold_pct:
        return "inconclusive"
    actual = "up" if actual_pct > 0 else "down"
    return "hit" if expected == actual else "miss"


def _daily_closes(reference_code: str, limit: int = 60) -> dict[str, float]:
    """取参考标的日线收盘价序列 {YYYY-MM-DD: close}（升序日期由调用方排序）。"""
    from data_sources.kline import fetch_klines

    # 指数需显式给 sina_symbol；普通代码自动推断
    sina_symbol = reference_code.lower() if reference_code.lower().startswith(("sh", "sz")) else None
    rows = fetch_klines(reference_code, scale=240, limit=limit, sina_symbol=sina_symbol) or []
    return {str(r.get("timestamp") or "")[:10]: float(r.get("close") or 0) for r in rows if r.get("close")}


def attribute_due(reference_code: str = "sh000001") -> list[dict[str, Any]]:
    """对全部 pending 且带方向预期的研判做自动归因，返回逐条结果。"""
    from services.predictions import close_prediction, list_predictions

    pending = [
        p for p in list_predictions(limit=200)
        if p.get("status") == "pending"
        and p.get("expected_direction") in ("up", "down")
        and p.get("reference_date")
    ]
    if not pending:
        return []

    closes = _daily_closes(reference_code)
    dates = sorted(closes)
    if not dates:
        return []

    results = []
    for p in pending:
        ref_date = str(p["reference_date"])[:10]
        # reference_date 应是交易日；若不在序列里（节假日），取 <= 它的最近交易日作为 d
        pos = bisect_right(dates, ref_date) - 1
        if pos < 0 or pos + 1 > len(dates) or pos < 1:
            continue
        prev_date, day_date = dates[pos - 1], dates[pos]
        prev_close, day_close = closes[prev_date], closes[day_date]
        if not prev_close:
            continue
        actual = (day_close - prev_close) / prev_close * 100
        verdict = evaluate_direction(p["expected_direction"], actual)
        close_prediction(
            p["key"], verdict,
            f"{day_date} {actual:+.2f}%（预期 {p['expected_direction']}）",
            realized_at=time.strftime("%Y-%m-%d %H:%M:%S"),
        )
        results.append({
            "key": p["key"], "phase": p.get("phase"),
            "expected": p["expected_direction"], "actual_pct": round(actual, 2),
            "verdict": verdict,
        })
    return results
