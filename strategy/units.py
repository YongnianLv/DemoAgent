# -*- coding: utf-8 -*-
"""单位与口径规范化 —— 策略层唯一的数据换算入口。

契约（项目内约定，不做数量级猜测）：
    main_ratio   → 百分比数值（14.86 = 14.86%）
    main_net_yi  → 亿元
    main_net_wan → 万元（数据源层显式字段，策略层不使用）

历史教训：前端曾用 `wanToYi` 按数量级猜「万 / 元」，一旦猜错就是错误信号。
这里刻意**不做启发式猜测**：单位以数据源显式字段为准；只有外部数据源明确
给小数（如 0.1486 = 14.86%）时才显式声明 `is_percent=False`。
"""
from __future__ import annotations

from typing import Any


def to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def ratio_to_decimal(value: Any, is_percent: bool = True) -> float | None:
    """把主力净占比统一为小数（0.10 = 10%）。

    项目内 main_ratio 均为百分比（14.86 = 14.86%）。若外部数据已是小数
    （0.1486 = 14.86%），传 is_percent=False。
    """
    v = to_float(value)
    if v is None:
        return None
    return v / 100.0 if is_percent else v


def ratio_to_percent(value: Any, is_decimal: bool = True) -> float | None:
    """把主力净占比统一为百分比数值（14.86 = 14.86%）。"""
    v = to_float(value)
    if v is None:
        return None
    return v * 100.0 if is_decimal else v


def normalize_flow(flow: dict[str, Any] | None, ratio_is_percent: bool = True) -> dict[str, Any] | None:
    """把一条资金流记录规范为策略层口径，返回新 dict（不修改入参）。

    不猜单位：默认项目内 main_ratio 已是百分比、main_net_yi 已是亿元；
    仅当外部数据源明确给小数时传 ratio_is_percent=False（会乘 100 纠正为百分比）。
    """
    if not flow:
        return None
    out = dict(flow)
    ratio = to_float(out.get("main_ratio"))
    if ratio is not None:
        out["main_ratio"] = ratio if ratio_is_percent else ratio * 100.0
    net = to_float(out.get("main_net_yi"))
    if net is not None:
        out["main_net_yi"] = net
    return out
