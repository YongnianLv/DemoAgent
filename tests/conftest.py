# -*- coding: utf-8 -*-
"""pytest 共享配置：把 tests/ 目录加入导入路径，并提供默认策略参数 fixture。"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def params() -> dict:
    """与设置页 `_strategy_params()` 结构一致的默认参数（纯测试用）。"""
    return {
        "strategy_version": "test",
        "percentile": 75,
        "min_ratio_pct": 5.0,
        "breakout_mode": "high",
        "momentum_days": 14,
        "momentum_min_pct": 0,
        "volume_enabled": False,
        "volume_multiple": 0.8,
        "ma20_enabled": False,
        "ma20_mode": "rising",
        "weak_days": 2,
        "stop_loss": -0.05,
        "weak_use_p75": True,
        "weak_pct": 5.0,
    }
