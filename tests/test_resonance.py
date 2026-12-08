# -*- coding: utf-8 -*-
"""共振策略纯函数回归：expanding-window 无前视 + 单位规范化。"""
import pytest

from helpers import make_flows, make_rows
from strategy.resonance import compute_marks, dynamic_ratio_threshold, ratio_to_decimal
from strategy.units import normalize_flow, ratio_to_percent


def _date(rows, i):
    return str(rows[i]["timestamp"])[:10]


def test_expanding_window_no_lookahead(params):
    """未来数据不应改变过去的 B 信号与当时的分位阈值。

    旧实现用整段历史 75 分位回看每天，未来高占比数据会把过去阈值抬上去、
    抹掉过去的 B 信号。expanding-window 必须保证「过去不变」。
    """
    # 基准：day20 触发 B（8% vs 历史约 1%），其余日平坦无信号
    rows_base = make_rows(n=50, signal_day=20)
    flows_base = make_flows(rows_base, signal_day=20, base_ratio=1.0, hi_ratio=8.0)
    marks_base, details_base = compute_marks(rows_base, flows_base, params)

    d20 = _date(rows_base, 20)
    assert "B" in marks_base.get(d20, ""), marks_base
    thresh_base = details_base[d20]["threshold_pct"]

    # 追加 30 天极高占比（50%）：旧逻辑会把全样本 75 分位抬到 50%，从而抹掉 d20 的 B
    rows_ext = make_rows(n=80, signal_day=20)
    flows_ext = make_flows(rows_ext, signal_day=20, base_ratio=1.0, hi_ratio=8.0)
    for i in range(21, 80):
        flows_ext[_date(rows_ext, i)]["main_ratio"] = 50.0
    marks_ext, details_ext = compute_marks(rows_ext, flows_ext, params)

    # 过去信号与阈值都不变
    assert "B" in marks_ext.get(d20, "")
    assert details_ext[d20]["threshold_pct"] == pytest.approx(thresh_base)
    assert thresh_base == pytest.approx(1.0)   # 21 个样本：20×1% + 1×8% 的 75 分位 = 1%


def test_dynamic_threshold_fallback_with_small_sample():
    assert dynamic_ratio_threshold([1.0, 2.0], percentile=75, fallback=5.0) == 5.0


def test_units_contract():
    assert ratio_to_decimal(14.86) == pytest.approx(0.1486)
    assert ratio_to_decimal(0.1486, is_percent=False) == pytest.approx(0.1486)
    assert ratio_to_percent(0.1486) == pytest.approx(14.86)

    # 百分比 1% 不应被误判成小数（回归：旧 normalize_flow 曾把 |x|<=1 当成小数）
    f = normalize_flow({"main_ratio": 1.0, "main_net_yi": 0.5})
    assert f["main_ratio"] == 1.0

    # 明确声明外部是小数时才会乘 100
    f2 = normalize_flow({"main_ratio": 0.1486, "main_net_yi": 0.5}, ratio_is_percent=False)
    assert f2["main_ratio"] == pytest.approx(14.86)
