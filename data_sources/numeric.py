# -*- coding: utf-8 -*-
"""
外部接口数值归一化 — 共享工具。

## 为什么需要它

金融数据接口在「该标的当前无数据」时，并不总是返回 `null`：

- 东方财富：返回字符串 `"-"`
- 新浪：可能返回空串 `""`
- 腾讯：`_parse_quote` 内部已用 try/except 兜住（见 quotes.py）

这会击穿 `v or 0` 这类常见兜底 —— 因为 `"-"` 是**非空字符串、是 truthy**，
`"-" or 0` 的结果仍然是 `"-"`，随后参与算术/转换就抛：

- `"-" / 1e4`      → TypeError: unsupported operand type(s) for /: 'str' and 'float'
- `float("-")`     → ValueError

## 实例（2026-09-24）

A 股盘前（09:04），东财 ETF 榜返回 100/100 条记录，f2/f3/f62/f184 **全部为 "-"**。
`data_sources/etf.py` 的 `round(flow / 1e4, 2)` 因此抛 TypeError，
`/api/etf-data` 直接 500，前端 ETF 行情页表现为「加载失败」。

## 使用约定

任何来自外部接口、准备参与计算或输出的数值字段，一律先过 `to_float()`，
不要自己写 `or 0`。
"""
from __future__ import annotations

from typing import Any

# 视为「无数据」的字面量（比较前统一转小写）
NULLISH = {"", "-", "--", "—", "–", "null", "none", "n/a", "na", "nan"}


def to_float(value: Any, default: float | None = None) -> float | None:
    """把外部接口的数值字段归一化为 float；无数据或不可解析时返回 default。

    可安全处理：None / "-" / "" / "N/A" / "null" / 数字字符串 / int / float。
    bool 显式挡掉（Python 中 True 是 int 子类，避免被当作 1.0）。
    """
    if value is None:
        return default
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if text.lower() in NULLISH:
        return default
    try:
        return float(text)
    except (TypeError, ValueError):
        return default


def is_missing(value: Any) -> bool:
    """判断是否为「无数据」值（供需要区分 0 与无数据的场景使用）。

    注意与 `to_float(v) is None` 的区别：0 是有效数据，本函数返回 False。
    """
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return False
    return str(value).strip().lower() in NULLISH
