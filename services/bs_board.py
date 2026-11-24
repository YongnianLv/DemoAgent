# -*- coding: utf-8 -*-
"""
B/S 机会榜 —— 兼容壳。

真正的全市场扫描已经升级为 services/opportunities.py：
候选池更大（资金榜 + 涨幅榜 + 监控池），一次扫描同时产出
B/S、K线做多、5分钟放量三类信号，另外附涨幅榜与资金方向。

本模块只保留旧函数名，避免 routes/strategy.py、agent/tools_flow.py 等调用方改动。
新代码请直接用 services.opportunities。
"""
from __future__ import annotations

from services.opportunities import (          # noqa: F401  (重新导出，供旧调用方使用)
    MAX_DAYS,
    STRATEGY_LABELS,
    get_board,
    get_opportunities,
    warm_up,
)

__all__ = ["get_board", "get_opportunities", "warm_up", "STRATEGY_LABELS", "MAX_DAYS"]
