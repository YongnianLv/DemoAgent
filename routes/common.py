# -*- coding: utf-8 -*-
"""路由层公共工具 —— 供各 Blueprint 共享的最小依赖。

从原 app.py 中抽出：避免每个域模块重复实现参数解析/浮点容错，
也避免它们反向 import app（会形成循环依赖）。
"""
from __future__ import annotations

import logging

from flask import request

logger = logging.getLogger("stock-agent")


def arg_int(name: str, default: int, lo: int | None = None, hi: int | None = None) -> int:
    """安全读取整数查询参数：非法值回退默认值，并按需裁剪到 [lo, hi]。

    旧实现直接 `int(request.args.get(...))`，客户端传 `?limit=abc` 会直接 500。
    """
    raw = request.args.get(name)
    if raw is None or str(raw).strip() == "":
        value = default
    else:
        try:
            value = int(float(str(raw).strip()))
        except (TypeError, ValueError):
            value = default
    if lo is not None and value < lo:
        value = lo
    if hi is not None and value > hi:
        value = hi
    return value


def safe_float(v, default: float = 0.0) -> float:
    """容错转浮点：外部接口偶发返回 "-" / 空串时不应抛异常。"""
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def arg_str_or_default(name: str, default: str) -> str:
    """安全读取字符串查询参数：空值回退默认值（不做类型转换）。"""
    raw = request.args.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip()
