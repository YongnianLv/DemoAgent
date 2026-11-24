# -*- coding: utf-8 -*-
"""
情绪-形态-趋势共振策略（日线级监控信号）—— 第三套策略。

数据源：
- 日K：新浪 K 线（scale=240，按日期升序，[{timestamp, open, high, low, close, volume}]）
- 主力资金：东方财富 fflow / 本地缓存（history 按日期降序，main_ratio 为百分比）

买入信号（默认 3 个条件同时满足，当日收盘后确认、次日开盘买入；
全部条件可在【设置→监控策略】开关与调参）：
  1) 主力情绪强烈：main_ratio >= 历史分位阈值（默认75分位，可调）
  2) 穿头：high > REF(high,1)（可切换“穿头破脚”：再加 low < REF(low,1)）
  3) 动量过滤：N日涨幅 > X%（默认 14日涨幅 > 0）
  可选：放量（volume >= 5日均量×倍数）、20日均线（方向向上 / 收盘站上）

卖出信号（持仓后每日收盘检查，任一触发则次日开盘卖出）：
  A) 硬性止损：收益 <= -止损线（默认 -5%，可调）
  B) 情绪转弱：连续 N 日（默认 2）满足 main_net < 0 且 main_ratio < -转弱阈值
     （转弱阈值默认取历史分位，也可用固定值；避免单日短暂流出卖飞）

注意：
- avg_volume_5 / avg_price_20 均动态计算（含当日，前 N-1 日），不依赖未来数据。
- 盘中不确认当日信号：若最新一根日K是今天且尚未收盘（<15:00），回退到上一交易日。
- main_ratio 单位统一：东财返回百分比（如 14.86），策略内转为小数比较。
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, time as dt_time
from typing import Any

from config import KLINE_WORKERS
from data_sources.fund_flow import get_fund_flow
from data_sources.kline import fetch_klines
from services.cache import TTLCache
from services.settings import get_monitor

logger = logging.getLogger(__name__)

SIGNAL_TYPE = "resonance_daily"     # 信号类型（前端/日志统一使用）
STRATEGY_NAME = "情绪-形态-趋势共振"
STRATEGY_VERSION = "v2.0.2-config"  # 策略版本（前端/详情弹窗可见，便于区分新旧策略）

MIN_MAIN_RATIO = 0.05               # 主力净占比阈值（小数，即 5%，按参考回测口径）
MA_PERIOD = 20                      # 历史样本起点（75分位需足够样本，从第 21 根起评估）
STOP_LOSS = -0.05                   # 硬性止损 -5%

CLOSE_CONFIRM_TIME = dt_time(15, 0)  # 每日收盘确认时间（15:00 前不算收盘）

# B/S 标记缓存：避免每次打开资金流向页都重复拉取日K/资金流；
# 键含策略参数指纹，配置变更后即使不重启也会自动按新参数重算。
# 带 TTL + 容量上限（旧实现是裸 dict，过期项从不删除、无上限）。
MARKS_CACHE_TTL = 1800               # 30 分钟
_marks_cache: TTLCache = TTLCache(ttl=MARKS_CACHE_TTL, maxsize=256)


def ratio_to_decimal(value: Any, is_percent: bool = True) -> float | None:
    """把主力净占比统一为小数（0.10 = 10%）。

    项目内数据源（东财 fflow / MySQL 缓存 / seed）的 main_ratio 均为百分比
    （如 14.86 表示 14.86%，0.19 表示 0.19%），默认按百分比转换；
    若外部数据已是小数（如 0.10 表示 10%），传 is_percent=False。
    """
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v / 100.0 if is_percent else v


def dynamic_ratio_threshold(ratios_pct: list[float], percentile: float = 75.0,
                            fallback: float = 5.0) -> float:
    """按历史主力净占比的分位数动态确定买入阈值（返回百分比数值）。

    优化口径：直接用分位数作为阈值（默认 75 分位）；样本不足（<20 个有效值）时
    回退到保底阈值（默认 5%，可在设置页调整）。
    """
    clean = [float(v) for v in ratios_pct if v is not None]
    if len(clean) < 20:
        return float(fallback or 5.0)
    values = sorted(clean)
    n = len(values)
    pos = max(0.0, min(100.0, float(percentile))) / 100.0 * (n - 1)
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    p75 = values[lo] * (1 - frac) + values[hi] * frac
    return round(p75, 2)


def _flag(v: Any, default: bool = True) -> bool:
    if v is None or v == "":
        return default
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _num(v: Any, default: float, cast=float) -> float:
    try:
        return cast(v)
    except (TypeError, ValueError):
        return default


def _strategy_params() -> dict[str, Any]:
    """从设置页读取情绪-形态-趋势共振策略参数（可在【设置→监控策略】调整，保存即时生效）。

    买入条件（每项均可配置）：
      percentile           净占比阈值取历史分位（默认 75）
      min_ratio_pct        样本不足/分位过低时的保底净占比（默认 5%）
      breakout_mode        high=仅穿头（高>前高）；both=穿头破脚（高>前高 且 低<前低）
      momentum_days        动量周期（默认 14 日）
      momentum_min_pct     动量下限（默认 0，即 >0）
      volume_enabled       是否要求放量（默认关闭）
      volume_multiple      成交量 ≥ 5日均量 × 倍数（默认 0.8）
      ma20_enabled         是否要求 20 日均线过滤（默认关闭）
      ma20_mode            rising=20日均线方向向上；above=收盘站上20日线
    卖出条件：
      weak_days            情绪转弱需连续满足天数（默认 2）
      stop_loss            硬性止损（默认 -5%）
      weak_use_p75         情绪转弱阈值是否用历史分位（默认 True）
      weak_pct             情绪转弱固定阈值（默认 5%），weak_use_p75=False 时使用
    """
    mon = get_monitor() or {}
    return {
        "strategy_version": STRATEGY_VERSION,
        "percentile": int(_num(mon.get("resonance_p75"), 75, int)),
        "min_ratio_pct": float(_num(mon.get("resonance_min_ratio"), 5)),
        "breakout_mode": str(mon.get("resonance_breakout_mode") or "high").lower(),
        "momentum_days": max(2, int(_num(mon.get("resonance_momentum_days"), 14, int))),
        "momentum_min_pct": float(_num(mon.get("resonance_momentum_min"), 0)),
        "volume_enabled": _flag(mon.get("resonance_volume_enabled"), False),
        "volume_multiple": max(0.0, float(_num(mon.get("resonance_volume_multiple"), 0.8))),
        "ma20_enabled": _flag(mon.get("resonance_ma20_enabled"), False),
        "ma20_mode": str(mon.get("resonance_ma20_mode") or "rising").lower(),
        "weak_days": max(1, int(_num(mon.get("resonance_weak_days"), 2, int))),
        "stop_loss": -abs(float(_num(mon.get("resonance_stop_loss"), 5))) / 100.0,
        "weak_use_p75": _flag(mon.get("resonance_weak_use_p75"), True),
        "weak_pct": abs(float(_num(mon.get("resonance_weak_pct"), 5))),
    }


def last_confirmed_index(rows: list[dict[str, Any]]) -> int:
    """返回最后一个“已收盘确认”的日K下标（rows 按日期升序）。

    规则：若最新一根日K是今天且当前时间还没到 15:00，说明是未走完的盘中数据，
    回退到上一根；否则取最后一根（收盘后/非交易日取最近一个交易日）。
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
    """对第 idx 根日K评估“情绪-形态-趋势共振”买入信号（纯逻辑，供监控/回测/标记复用）。

    cfg 支持在设置页全量配置（见 _strategy_params）；缺省时保持历史口径：
    1) 净占比 >= min_ratio（动态阈值，由调用方按历史分位计算）
    2) 穿头：high > 前高（breakout_mode=both 时再加 低<前低）
    3) 动量：momentum_days 日涨幅 > momentum_min_pct%
    可选：放量（volume >= 5日均量×倍数）、20日均线（站上/方向向上）。

    rows: 日K列表（升序）；flows_by_date: {日期: 资金流记录}；
    返回 (是否命中, 明细)。明细含各条件的判定结果，便于排查。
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
    main_net = flow.get("main_net_yi")  # 亿元
    if ratio is None or main_net is None:
        return False, None

    cond1 = ratio >= min_ratio                                 # 主力情绪强烈（阈值可动态）
    if str(cfg.get("breakout_mode") or "high").lower() == "both":
        cond2 = rec["high"] > prev["high"] and rec["low"] < prev["low"]   # 穿头破脚
    else:
        cond2 = rec["high"] > prev["high"]                                # 仅穿头
    cond3 = momentum > momentum_min                            # N日涨幅 > 下限

    # 可选条件：放量（成交量 >= 5日均量 × 倍数，含当日动态计算）
    avg5 = None
    cond_vol = True
    if cfg.get("volume_enabled"):
        start = max(0, idx - 4)
        seg = rows[start:idx + 1]
        avg5 = sum(float(r.get("volume") or 0) for r in seg) / len(seg)
        cond_vol = float(rec.get("volume") or 0) >= avg5 * float(cfg.get("volume_multiple") or 0.8)

    # 可选条件：20日均线（方向向上 / 收盘站上）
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
        "main_ratio": flow.get("main_ratio"),   # 原始百分比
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
    """持仓中的卖出判定（纯逻辑，供回测/未来持仓监控复用）。

    规则：
    - hard_stop_loss：当日亏损 <= 止损线（cfg.stop_loss，默认 -5%），单日即触发；
    - emotion_weak：连续 weak_days 日（cfg.weak_days，默认 2）满足 净流入为负 且
      净占比 < -转弱阈值（cfg.weak_use_p75=True 时用 -历史分位；否则用 cfg.weak_pct）。

    参数 weak_streak：之前已连续满足“情绪转弱”的天数。
    参数 p75_pct：该标的历史主力净占比分位（百分比，cfg 未覆盖时使用）。
    返回 (是否卖出, 原因, 情绪转弱连续天数)：未卖出时连续天数用于跨日累计；中断则归零。
    """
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
        main_net is not None
        and ratio is not None
        and main_net < 0
        and (ratio * 100.0) < -weak_pct
    )
    if weak_today:
        streak = weak_streak + 1
        if streak >= max(1, weak_days):
            return True, "emotion_weak", streak
        return False, "", streak
    return False, "", 0


def check_resonance_signal(code: str, force: bool = False) -> dict[str, Any] | None:
    """检测单只标的的共振买入信号（仅评估最近一个已收盘的交易日）。"""
    code = str(code).strip()
    try:
        rows = fetch_klines(code, scale=240, limit=60)
        flow = get_fund_flow(code, force=force)
    except Exception as e:
        logger.debug("共振策略数据获取失败 %s: %s", code, e)
        return None

    if len(rows) < MA_PERIOD + 1:
        return None
    history = (flow or {}).get("history") or []
    flows_by_date = {
        str(h.get("date") or "")[:10]: h
        for h in history
        if h.get("main_ratio") is not None and h.get("main_net_yi") is not None
    }
    if not flows_by_date:
        return None
    params = _strategy_params()
    threshold_pct = dynamic_ratio_threshold(
        [float(h.get("main_ratio")) for h in history if h.get("main_ratio") is not None],
        percentile=params["percentile"],
        fallback=params["min_ratio_pct"],
    )
    min_ratio = threshold_pct / 100.0

    idx = last_confirmed_index(rows)
    if idx < MA_PERIOD:
        return None

    ok, detail = evaluate_resonance(rows, flows_by_date, idx, min_ratio=min_ratio, cfg=params)
    if not ok or detail is None:
        return None

    # 次日开盘价：若信号日不是最新一根（如盘中扫描昨日收盘确认），则已知次日开盘价
    entry_ref = None
    if idx + 1 < len(rows):
        entry_ref = round(float(rows[idx + 1].get("open") or 0), 2) or None

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return {
        "code": code,
        "name": (flow or {}).get("name") or code,
        "price": round(detail["close"], 2),
        "signal_type": SIGNAL_TYPE,
        "strategy": STRATEGY_NAME,
        "date": detail["date"],
        "entry_ref": entry_ref,
        "main_ratio": round(float(detail["main_ratio"] or 0), 2),  # 百分比
        "main_net_yi": round(float(detail["main_net_yi"] or 0), 4),
        "momentum7": round(float(detail["momentum7"] or 0) * 100, 2),  # 百分比
        "prev_high": round(detail["prev_high"], 2),
        "prev_low": round(detail["prev_low"], 2),
        "strategy_version": params.get("strategy_version"),
        "signal_time": now_str,
        "created_at": now_str,
        "note": "收盘确认 · 次日开盘买入",
    }


def scan_resonance_signals(
    codes: list[str],
    workers: int | None = None,
) -> list[dict[str, Any]]:
    """并发扫描监控池，返回共振买入信号列表。"""
    if not codes:
        return []
    workers = min(workers or KLINE_WORKERS, len(codes))
    signals = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(check_resonance_signal, c): c for c in codes}
        for future in as_completed(futures):
            try:
                sig = future.result()
                if sig:
                    signals.append(sig)
            except Exception as e:
                logger.debug("共振扫描失败 %s: %s", futures[future], e)
    return signals


def compute_signal_marks_and_details(code: str) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """把“日K + 主力资金流”完整跑一遍共振策略状态机。

    返回 (marks, details)：
    - marks: {日期: 'B'|'S'|'BS'}——B/S 独立判定：当日满足买入三条件即标 B，
      满足卖出条件（情绪转弱连续 N 日 / 相对最近一次买入的硬止损）即标 S，
      不再受“空仓才买、持仓才卖”约束；
    - details: {日期: {date, mark, main_ratio, main_net_yi, close, high, prev_high,
      momentum7, entry_ref}}，供前端信号详情弹窗使用。

    覆盖全部可取历史（日K 500 根，约 2 年）；当日未收盘（盘中）不计入。
    结果按标的缓存 30 分钟，避免页面反复拉取数据。
    """
    code = str(code).strip()
    now = time.time()
    params = _strategy_params()
    param_sig = repr(sorted(params.items()))
    cache_key = (code, param_sig)
    cached = _marks_cache.get(cache_key)
    if cached and now - cached[0] < MARKS_CACHE_TTL:
        return cached[1], cached[2]
    try:
        rows = fetch_klines(code, scale=240, limit=500)
        flow = get_fund_flow(code)
    except Exception as e:
        logger.debug("共振信号标记数据获取失败 %s: %s", code, e)
        return {}, {}

    history = (flow or {}).get("history") or []
    flows_by_date = {
        str(h.get("date") or "")[:10]: h
        for h in history
        if h.get("main_ratio") is not None and h.get("main_net_yi") is not None
    }
    threshold_pct = dynamic_ratio_threshold(
        [float(h.get("main_ratio")) for h in history if h.get("main_ratio") is not None],
        percentile=params["percentile"],
        fallback=params["min_ratio_pct"],
    )
    min_ratio = threshold_pct / 100.0
    sell_threshold = threshold_pct if params.get("weak_use_p75") else params["weak_pct"]
    n = len(rows)
    if n < MA_PERIOD + 1 or not flows_by_date:
        return {}, {}

    end_idx = last_confirmed_index(rows)  # 只评估已收盘确认的交易日
    if end_idx < MA_PERIOD:
        return {}, {}

    marks: dict[str, str] = {}
    details: dict[str, dict[str, Any]] = {}
    weak_streak = 0
    last_entry: float | None = None
    stop_loss = params["stop_loss"]
    weak_days = params["weak_days"]

    def next_active(j: int) -> int:
        """下一个有成交量的交易日（停牌顺延）。"""
        while j < n and float(rows[j].get("volume") or 0) <= 0:
            j += 1
        return j

    # B/S 独立判定：不再要求“空仓才买、持仓才卖”
    for i in range(MA_PERIOD, end_idx + 1):
        date_i = str(rows[i].get("timestamp") or "")[:10]
        flow_i = flows_by_date.get(date_i)
        mark_today = ""

        # B：买入条件（净占比≥分位 + 穿头 + N日动量 [+可选放量/均线]）
        ok, det = evaluate_resonance(rows, flows_by_date, i, min_ratio=min_ratio, cfg=params)
        if ok:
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
                "weak_days": params["weak_days"],
                "strategy_version": params.get("strategy_version"),
            }

        # S：情绪转弱（连续 weak_days 日 净流入<0 且 净占比 < -转弱阈值）
        sell_weak = False
        if flow_i is not None:
            ratio_dec = ratio_to_decimal(flow_i.get("main_ratio"))
            main_net = flow_i.get("main_net_yi")
            weak_today = (
                main_net is not None and ratio_dec is not None
                and main_net < 0 and (ratio_dec * 100.0) < -sell_threshold
            )
            weak_streak = weak_streak + 1 if weak_today else 0
            if weak_streak >= max(1, weak_days):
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
                "date": date_i, "mark": mark_today.replace("S", "B"),
                "main_ratio": round(float(flow_i.get("main_ratio") or 0), 2) if flow_i else None,
                "main_net_yi": round(float(flow_i.get("main_net_yi") or 0), 4) if flow_i else None,
                "close": round(float(rows[i].get("close") or 0), 2),
                "high": round(float(rows[i].get("high") or 0), 2),
                "low": round(float(rows[i].get("low") or 0), 2),
                "prev_high": round(float(rows[i - 1].get("high") or 0), 2) if i > 0 else None,
                "prev_low": round(float(rows[i - 1].get("low") or 0), 2) if i > 0 else None,
                "entry_ref": last_entry,
                "threshold_pct": round(sell_threshold, 2),
                "weak_days": params["weak_days"],
                "strategy_version": params.get("strategy_version"),
            }
            base["reason"] = reason
            base["mark"] = mark_today
            details[date_i] = base
            if sell_stop:
                last_entry = None

        if mark_today:
            marks[date_i] = mark_today
    _marks_cache[cache_key] = (time.time(), marks, details)
    return marks, details


def compute_signal_marks(code: str) -> dict[str, str]:
    """返回 {日期: 'B'|'S'}（详情版见 compute_signal_marks_and_details）。"""
    marks, _details = compute_signal_marks_and_details(code)
    return marks
