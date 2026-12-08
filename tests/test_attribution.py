# -*- coding: utf-8 -*-
"""研判自动归因：方向判定纯函数回归。"""
from services.attribution import evaluate_direction


def test_evaluate_direction():
    assert evaluate_direction("up", 1.0) == "hit"
    assert evaluate_direction("up", -1.0) == "miss"
    assert evaluate_direction("down", -1.0) == "hit"
    assert evaluate_direction("down", 1.0) == "miss"
    # 小波动 / 缺失 / 无方向 → 不强行给结论
    assert evaluate_direction("up", 0.1) == "inconclusive"
    assert evaluate_direction("up", None) == "inconclusive"
    assert evaluate_direction("", 1.0) == "inconclusive"
    # 阈值边界：0.2% 刚好不算 flat
    assert evaluate_direction("up", 0.2) == "hit"
    assert evaluate_direction("up", -0.2) == "miss"
