# -*- coding: utf-8 -*-
"""情绪-形态-趋势共振策略 —— 纯函数引擎（信号与回测共用，无网络/无配置依赖）。

与旧实现（data_sources/resonance.py 内联逻辑）的关键差异：
1. **expanding-window 分位阈值**：评估第 i 天时，净占比分位阈值只由「日期 <= i」
   的历史计算，杜绝全样本分位造成的 look-ahead（前视偏差）。旧实现用整段历史的
   75 分位回看每一天，回测收益被系统性抬高。
2. **信号/标记/回测单一入口**：`compute_marks` 同时供线上标记、回测、扫描复用。

数据口径：main_ratio 为百分比（14.86 = 14.86%），main_net_yi 为亿元。
"""
from __future__ import annotations

from datetime import datetime, time as dt_time
from typing import Any

from strategy.units import normalize_flow, ratio_to_decimal

SIGNAL_TYPE = "resonance_daily"
STRATEGY_NAME = "情绪-形态-趋势共振"
STRATEGY_VERSION = "v2.1.0-expanding"   # 相比旧版：分位阈值改为 expanding-window

MIN_MAIN_RATIO = 0.05               # 样本不足时的保底净占比（小数，即 5%）
MA_PERIOD = 20                      # 评估起点（75 分位需足够样本，从第 21 根起）
STOP_LOSS = -0.05                   # 硬性止损 -5%
MIN_SAMPLES = 20                    # 分位阈值最少样本数，不足则回退保底阈值

CLOSE_CONFIRM_TIME = dt_time(15, 0)  # 15:00 前不算收盘


def _flag(v: Any, default: bool = True) -> bool:
    if v is None or v == "":
        return default
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _num(v: Any, default: float, cast=float) -> float:
    try:
        return cast(v)
    except (TypeError, ValueError):
        return default


def dynamic_ratio_threshold(ratios_pct: list[float], percentile: float = 75.0,
                            fallback: float = 5.0) -> float:
    """按历史主力净占比的分位数确定买入阈值（返回百分比数值）。

    样本不足（< MIN_SAMPLES 个有效值）时回退到保底阈值。
    """
    clean = [float(v) for v in ratios_pct if v is not None]
    if len(clean) < MIN_SAMPLES:
        return float(fallback or 5.0)
    values = sorted(clean)
    n = len(values)
    pos = max(0.0, min(100.0, float(percentile))) / 100.0 * (n - 1)
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return round(values[lo] * (1 - frac) + values[hi] * frac, 2)


def last_confirmed_index(rows: list[dict[str, Any]]) -> int:
    """返回最后一个「已收盘确认」的日K下标（rows 按日期升序）。

    若最新一根日K是今天且尚未到 15:00，回退到上一根，避免把未走完的盘中
    数据当成收盘信号。
    """
    if not rows:
        return -1
    now = datetime.now()
    last_date = str(rows[-1].get("timestamp") or "")[:10]
    if last_date == now.strftime("%Y-%m-%d") and now.time() < CLOSE_CONFIRM_TIME:
        return len(rows) - 2
    return len(rows) - 1


def evaluate_resonance(
    rows: list[dict[str, Any]],
    flows_by_date: dict[str, dict[str, Any]],
    idx: int,
    min_ratio: float = MIN_MAIN_RATIO,
    cfg: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any] | None]:
    """评估第 idx 根日K是否命中共振买入（纯逻辑，无副作用）。

    cfg 键与设置页对齐：momentum_days / momentum_min_pct / breakout_mode /
    volume_enabled / volume_multiple / ma20_enabled / ma20_mode。
    """
    cfg = cfg or {}
    mdays = max(2, int(cfg.get("momentum_days") or 7))
    ma20_on = bool(cfg.get("ma20_enabled"))
    need = max(mdays, 19 if ma20_on else 0)
    if idx < need:
        return False, None
    rec = rows[idx]
    prev = rows[idx - 1]
    date = str(rec.get("timestamp") or "")[:10]
    flow = flows_by_date.get(date)
    if not flow:
        return False, None

    close_m = rows[idx - mdays].get("close", 0)
    momentum = (rec["close"] - close_m) / close_m if close_m and close_m > 0 else 0.0
    momentum_min = float(cfg.get("momentum_min_pct") or 0) / 100.0

    ratio = ratio_to_decimal(flow.get("main_ratio"))
    main_net = flow.get("main_net_yi")
    if ratio is None or main_net is None:
        return False, None

    cond1 = ratio >= min_ratio
    if str(cfg.get("breakout_mode") or "high").lower() == "both":
        cond2 = rec["high"] > prev["high"] and rec["low"] < prev["low"]
    else:
        cond2 = rec["high"] > prev["high"]
    cond3 = momentum > momentum_min

    avg5 = None
    cond_vol = True
    if cfg.get("volume_enabled"):
        start = max(0, idx - 4)
        seg = rows[start:idx + 1]
        avg5 = sum(float(r.get("volume") or 0) for r in seg) / len(seg)
        cond_vol = float(rec.get("volume") or 0) >= avg5 * float(cfg.get("volume_multiple") or 0.8)

    ma20 = None
    cond_ma = True
    if ma20_on:
        closes = [float(r.get("close") or 0) for r in rows[idx - 19:idx + 1]]
        ma20 = sum(closes) / 20.0
        if str(cfg.get("ma20_mode") or "rising").lower() == "above":
            cond_ma = rec["close"] >= ma20
        else:
            closes_prev = [float(r.get("close") or 0) for r in rows[idx - 20:idx]]
            ma20_prev = sum(closes_prev) / 20.0 if len(closes_prev) == 20 else ma20
            cond_ma = ma20 > ma20_prev

    detail = {
        "date": date,
        "close": rec["close"],
        "high": rec["high"],
        "low": rec["low"],
        "prev_high": prev["high"],
        "prev_low": prev["low"],
        "volume": rec["volume"],
        "avg_volume_5": round(avg5, 2) if avg5 is not None else None,
        "ma20": round(ma20, 4) if ma20 is not None else None,
        "momentum_days": mdays,
        "momentum7": round(momentum, 6),
        "main_ratio": flow.get("main_ratio"),
        "main_net_yi": main_net,
        "conditions": {
            "main_ratio": cond1,
            "breakout": cond2,
            "momentum7": cond3,
            "volume": cond_vol,
            "ma20": cond_ma,
        },
    }
    return (cond1 and cond2 and cond3 and cond_vol and cond_ma), detail


def evaluate_exit(
    flow: dict[str, Any] | None,
    buy_price: float,
    close: float,
    weak_streak: int = 0,
    p75_pct: float = 5.0,
    weak_days: int = 2,
    stop_loss: float = -0.05,
    cfg: dict[str, Any] | None = None,
) -> tuple[bool, str, int]:
    """持仓卖出判定（纯逻辑）。返回 (是否卖出, 原因, 情绪转弱连续天数)。"""
    if cfg:
        stop_loss = float(cfg.get("stop_loss") if cfg.get("stop_loss") is not None else stop_loss)
        weak_days = int(cfg.get("weak_days") or weak_days)
        weak_pct = p75_pct if cfg.get("weak_use_p75") else float(cfg.get("weak_pct") or 5.0)
    else:
        weak_pct = p75_pct
    if not buy_price or buy_price <= 0:
        return False, "", 0
    if (close - buy_price) / buy_price <= stop_loss:
        return True, "hard_stop_loss", 0
    ratio = ratio_to_decimal(flow.get("main_ratio")) if flow else None
    main_net = flow.get("main_net_yi") if flow else None
    weak_today = (
        main_net is not None and ratio is not None
        and main_net < 0
        and (ratio * 100.0) < -weak_pct
    )
    if weak_today:
        streak = weak_streak + 1
        if streak >= max(1, weak_days):
            return True, "emotion_weak", streak
        return False, "", streak
    return False, "", 0


def compute_marks(
    rows: list[dict[str, Any]],
    flows_by_date: dict[str, dict[str, Any]],
    params: dict[str, Any],
    end_idx: int | None = None,
) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """把「日K + 资金流」跑一遍共振策略状态机，返回 (marks, details)。

    rows 升序；flows_by_date 的 key 为 'YYYY-MM-DD'，value 含 main_ratio(百分比)、
    main_net_yi(亿元)。当日未收盘（盘中）不计入。

    **expanding-window**：第 i 天的买入/转弱阈值由「日期 <= date_i」的资金流
    分位动态计算，而非整段历史的全样本分位。
    """
    n = len(rows)
    if n < MA_PERIOD + 1 or not flows_by_date:
        return {}, {}

    end_idx = end_idx if end_idx is not None else last_confirmed_index(rows)
    if end_idx < MA_PERIOD:
        return {}, {}

    # 规范化资金流 + 预排序（用于 expanding-window 分位）
    flow_ratio_by_date: dict[str, float] = {}
    for d, f in flows_by_date.items():
        f = normalize_flow(f)
        if f is None:
            continue
        r = f.get("main_ratio")
        if r is not None:
            flow_ratio_by_date[str(d)[:10]] = float(r)
    flow_dates = sorted(flow_ratio_by_date)

    percentile = float(params.get("percentile") or 75.0)
    fallback = float(params.get("min_ratio_pct") or 5.0)
    weak_use_p75 = bool(params.get("weak_use_p75"))
    weak_pct_fixed = float(params.get("weak_pct") or 5.0)
    weak_days = max(1, int(params.get("weak_days") or 2))
    stop_loss = float(params.get("stop_loss") or STOP_LOSS)
    strategy_version = params.get("strategy_version") or STRATEGY_VERSION

    marks: dict[str, str] = {}
    details: dict[str, dict[str, Any]] = {}
    weak_streak = 0
    last_entry: float | None = None

    def next_active(j: int) -> int:
        while j < n and float(rows[j].get("volume") or 0) <= 0:
            j += 1
        return j

    def threshold_upto(date_i: str) -> float:
        ratios = [flow_ratio_by_date[d] for d in flow_dates if d <= date_i]
        return dynamic_ratio_threshold(ratios, percentile=percentile, fallback=fallback)

    for i in range(MA_PERIOD, end_idx + 1):
        date_i = str(rows[i].get("timestamp") or "")[:10]
        flow_i = flows_by_date.get(date_i)
        mark_today = ""

        # B：expanding-window 买入阈值
        threshold_pct = threshold_upto(date_i)
        min_ratio = threshold_pct / 100.0
        ok, det = evaluate_resonance(rows, flows_by_date, i, min_ratio=min_ratio, cfg=params)
        if ok and det is not None:
            mark_today += "B"
            j = next_active(i + 1)
            entry_ref = round(float(rows[j].get("open") or 0), 2) if j < n else None
            last_entry = entry_ref
            details[date_i] = {
                "date": date_i, "mark": "B",
                "main_ratio": round(float(det["main_ratio"] or 0), 2),
                "main_net_yi": round(float(det["main_net_yi"] or 0), 4),
                "close": round(det["close"], 2),
                "high": round(det["high"], 2),
                "prev_high": round(det["prev_high"], 2),
                "momentum7": round(float(det["momentum7"] or 0) * 100, 2),
                "entry_ref": entry_ref,
                "threshold_pct": round(threshold_pct, 2),
                "weak_days": weak_days,
                "strategy_version": strategy_version,
            }

        # S：情绪转弱（连续 weak_days 日 净流入<0 且 净占比 < -转弱阈值）
        sell_threshold = threshold_pct if weak_use_p75 else weak_pct_fixed
        sell_weak = False
        if flow_i is not None:
            ratio_dec = ratio_to_decimal(flow_i.get("main_ratio"))
            main_net = flow_i.get("main_net_yi")
            weak_today = (
                main_net is not None and ratio_dec is not None
                and main_net < 0 and (ratio_dec * 100.0) < -sell_threshold
            )
            weak_streak = weak_streak + 1 if weak_today else 0
            if weak_streak >= weak_days:
                sell_weak = True
                weak_streak = 0

        # S：硬止损（相对最近一次 B 的次日开盘参考价）
        sell_stop = False
        if last_entry and float(rows[i].get("close") or 0) <= last_entry * (1 + stop_loss):
            sell_stop = True

        if sell_weak or sell_stop:
            mark_today += "S"
            reason = "hard_stop_loss" if sell_stop else "emotion_weak"
            base = details.get(date_i) or {
                "date": date_i,
                "main_ratio": round(float(flow_i.get("main_ratio") or 0), 2) if flow_i else None,
                "main_net_yi": round(float(flow_i.get("main_net_yi") or 0), 4) if flow_i else None,
                "close": round(float(rows[i].get("close") or 0), 2),
                "high": round(float(rows[i].get("high") or 0), 2),
                "low": round(float(rows[i].get("low") or 0), 2),
                "prev_high": round(float(rows[i - 1].get("high") or 0), 2) if i > 0 else None,
                "prev_low": round(float(rows[i - 1].get("low") or 0), 2) if i > 0 else None,
                "entry_ref": last_entry,
                "threshold_pct": round(sell_threshold, 2),
                "weak_days": weak_days,
                "strategy_version": strategy_version,
            }
            base["reason"] = reason
            base["mark"] = mark_today
            details[date_i] = base
            if sell_stop:
                last_entry = None

        if mark_today:
            marks[date_i] = mark_today

    return marks, details
