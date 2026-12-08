# -*- coding: utf-8 -*-
"""确定性合成数据构造器：不依赖网络，供策略/回测回归测试使用。"""
from __future__ import annotations

from datetime import date, timedelta


def make_rows(
    n: int = 60,
    signal_day: int = 20,
    sell_open_day: int | None = None,
    sell_open: float = 9.8,
) -> list[dict]:
    """生成 n 根升序日K。

    默认价格平坦（close=9.5, high=9.6, low=9.3, open=9.4），保证除 signal_day 外
    不触发「穿头 + 动量」买入。signal_day 当天做出放量突破。
    """
    start = date(2026, 1, 1)
    rows: list[dict] = []
    for i in range(n):
        d = (start + timedelta(days=i)).strftime("%Y-%m-%d")
        open_p, high, low, close = 9.4, 9.6, 9.3, 9.5
        if i == signal_day:
            open_p, high, low, close = 9.6, 10.5, 9.4, 10.0
        if sell_open_day is not None and i == sell_open_day:
            open_p = sell_open
        rows.append({
            "timestamp": d, "open": open_p, "high": high, "low": low, "close": close, "volume": 1000.0,
        })
    return rows


def make_flows(
    rows: list[dict],
    signal_day: int = 20,
    weak_days: tuple[int, ...] = (),
    base_ratio: float = 1.0,
    hi_ratio: float = 8.0,
    weak_ratio: float = -5.0,
    weak_net: float = -1.0,
) -> dict[str, dict]:
    """按日期生成资金流，main_ratio 为百分比、main_net_yi 为亿元。"""
    flows: dict[str, dict] = {}
    for i, r in enumerate(rows):
        d = str(r["timestamp"])[:10]
        ratio, net = base_ratio, 0.0
        if i == signal_day:
            ratio = hi_ratio
        if i in weak_days:
            ratio, net = weak_ratio, weak_net
        flows[d] = {"date": d, "main_ratio": ratio, "main_net_yi": net}
    return flows
