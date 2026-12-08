# -*- coding: utf-8 -*-
"""组合层 — 信号只是候选池，组合构造器决定买不买、买多少。

现有系统的断点：共振 B/S 信号对每只标的独立判断，十只同时出 B 时没有
仓位答案。本模块补上这一层，规则全部可解释、参数全部显式：

1. **波动率目标**：组合年化波动超过目标（默认 15%）时整体缩仓，
   缩出的部分进现金——不是砍单只，而是控制组合层面的风险预算。
2. **相关性约束**：新标的与现有持仓的相关性超过上限（默认 0.7）时
   降权并入池——防止“五个仓位其实是一个仓位”。
3. **回撤熔断**：组合从净值高点回撤超过阈值（默认 15%）时进入
   risk_off，只保留最低配置（如现金 + 国债），直到回撤修复到阈值内。
4. **单票上限**：任何标的权重不超过 max_weight（默认 40%）。

纯函数（build_target / apply_correlation_constraint / vol_target_scale /
drawdown_state）可单测；数据 IO 隔离在 price_panel / portfolio_snapshot。
"""
from __future__ import annotations

import json
import logging
import math
import time
from typing import Any

from config import DATA_DIR

logger = logging.getLogger(__name__)

PORTFOLIO_FILE = DATA_DIR / "portfolio_state.json"

DEFAULTS = {
    "target_vol": 0.15,          # 组合年化波动目标
    "max_weight": 0.40,          # 单票权重上限
    "corr_limit": 0.70,          # 与现有持仓的相关性上限
    "corr_shrink": 0.50,         # 超限时的降权系数
    "drawdown_limit": -0.15,     # 回撤熔断阈值（负数）
    "risk_off_weight": 0.20,     # 熔断时风险资产保留的总权重
    "vol_window": 60,            # 波动率/相关性估计窗口（交易日）
    "top_n": 5,                  # 信号候选池最多取几只
}


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------

def annualized_vol(returns: list[float]) -> float:
    """日收益序列的年化波动（样本标准差 × √252）。样本 < 20 天返回 0。"""
    n = len(returns)
    if n < 20:
        return 0.0
    mean = sum(returns) / n
    var = sum((x - mean) ** 2 for x in returns) / (n - 1)
    return math.sqrt(var) * math.sqrt(252)


def pairwise_corr(a: list[float], b: list[float]) -> float:
    """皮尔逊相关（按尾部对齐后至少 20 个样本，否则 0 = 不约束）。"""
    n = min(len(a), len(b))
    if n < 20:
        return 0.0
    a, b = a[-n:], b[-n:]
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return 0.0
    return cov / math.sqrt(va * vb)


def apply_correlation_constraint(candidates: list[dict[str, Any]],
                                 returns_by_code: dict[str, list[float]],
                                 corr_limit: float = DEFAULTS["corr_limit"],
                                 corr_shrink: float = DEFAULTS["corr_shrink"]) -> list[dict[str, Any]]:
    """对候选池按顺序应用相关性约束：与已入选标的相关性超限 → 降权保留。

    降权而不是剔除：相关性高不等于没有信息（如同链 ETF 与芯片 ETF），
    只是给出折扣，让组合层可解释。
    """
    picked: list[dict[str, Any]] = []
    for cand in sorted(candidates, key=lambda c: -(c.get("score") or 0)):
        c = dict(cand)
        w = float(c.get("weight") or 1.0)
        rets = returns_by_code.get(c.get("code", "")) or []
        for p in picked:
            pr = returns_by_code.get(p.get("code", "")) or []
            corr = pairwise_corr(rets, pr)
            if abs(corr) > corr_limit:
                w *= corr_shrink
                c.setdefault("notes", []).append(
                    f"与 {p.get('code')} 相关 {corr:+.2f} 降权")
        c["weight"] = w
        picked.append(c)
    return picked


def normalize_weights(items: list[dict[str, Any]],
                      max_weight: float = DEFAULTS["max_weight"]) -> list[dict[str, Any]]:
    """权重归一化 + 单票上限（只分配给未达上限的标的，溢出部分留给现金）。

    注意：标的数 × max_weight 可能 < 1（如 2 只 × 40% = 80%），
    剩余 20% 由调用方计入现金——单票上限的语义就是允许空仓。
    """
    out = [dict(i) for i in items]
    total = sum(float(i.get("weight") or 0) for i in out)
    if total <= 0 or not out:
        for i in out:
            i["weight"] = 0.0
        return out
    for i in out:
        i["weight"] = float(i.get("weight") or 0) / total
    # 逐个截断-再分配（只在未达上限的标的中分配，防振荡）：
    # 把超过 max_weight 的部分分给仍有余量的标的，直至收敛
    for _ in range(100):
        hi = [i for i in out if i["weight"] > max_weight + 1e-9]
        if not hi:
            break
        excess = sum(i["weight"] - max_weight for i in hi)
        for i in hi:
            i["weight"] = max_weight
        # 有余量的标的（严格小于上限）接收溢出；没有就到此为止（剩余=现金）
        others = [i for i in out if i["weight"] < max_weight - 1e-9]
        ssum = sum(i["weight"] for i in others)
        if not others or ssum <= 0:
            break
        for i in others:
            i["weight"] += excess * (i["weight"] / ssum)
    # 兜底钳制（浮点尾差）；总和 < 1 的部分 = 现金，不再强行归一
    for i in out:
        i["weight"] = round(min(i["weight"], max_weight), 4)
    return out


def vol_target_scale(weights: dict[str, float],
                      vols_by_code: dict[str, float],
                      target_vol: float = DEFAULTS["target_vol"]) -> tuple[float, dict[str, float]]:
    """组合波动率目标缩放：返回 (风险预算系数, 缩放后权重)。

    组合波动用简化公式 σp = Σ w_i·σ_i（上界近似，忽略相关项——保守方向，
    实际组合波动低于该值，缩仓只会更早不会更晚）。系数上限 1（不加杠杆）。
    """
    sigma_p = sum(abs(w) * vols_by_code.get(code, 0.0) for code, w in weights.items())
    if sigma_p <= 0:
        return 1.0, dict(weights)
    scale = min(1.0, target_vol / sigma_p)
    if scale >= 1.0:
        return 1.0, dict(weights)
    scaled = {c: round(w * scale, 4) for c, w in weights.items()}
    scaled["__CASH__"] = round(1.0 - sum(scaled.values()), 4)
    return scale, scaled


def drawdown_state(nav_series: list[float],
                    limit: float = DEFAULTS["drawdown_limit"]) -> dict[str, Any]:
    """回撤熔断状态：{risk_off, drawdown, peak, trough}。

    risk_off 触发后，回撤修复到 limit 的一半以内才解除（滞回防抖动）。
    """
    if not nav_series:
        return {"risk_off": False, "drawdown": 0.0, "peak": None, "trough": None}
    peak = -float("inf")
    max_dd = 0.0
    dd_now = 0.0
    hi = nav_series[0]
    for v in nav_series:
        if v > peak:
            peak = v
        dd = v / peak - 1 if peak > 0 else 0.0
        max_dd = min(max_dd, dd)
        dd_now = dd
    risk_off = dd_now <= limit or max_dd <= limit and dd_now <= limit / 2
    return {"risk_off": bool(risk_off), "drawdown": round(dd_now, 4),
            "peak": round(peak, 4), "max_drawdown": round(max_dd, 4)}


def build_target(signals: list[dict[str, Any]],
                 returns_by_code: dict[str, list[float]],
                 cfg: dict[str, Any] | None = None,
                 nav_series: list[float] | None = None) -> dict[str, Any]:
    """主入口：信号候选池 → 目标持仓。

    signals: [{code, name?, score?}]（监控扫描或共振 B 信号产出）
    returns_by_code: 各标的近 vol_window 日收益序列（价格面板产出）
    返回: {weights: {code: w}, cash: x, reasons: [...], risk_off, scale}
    """
    cfg = {**DEFAULTS, **(cfg or {})}
    reasons: list[str] = []

    top = sorted(signals, key=lambda s: -(s.get("score") or 0))[:int(cfg["top_n"])]
    if not top:
        return {"weights": {}, "cash": 1.0, "reasons": ["无候选信号，全现金"],
                "risk_off": False, "scale": 1.0}

    # 1) 相关性约束（候选池内部）
    picked = apply_correlation_constraint(
        top, returns_by_code, cfg["corr_limit"], cfg["corr_shrink"])
    norm = normalize_weights(picked, cfg["max_weight"])
    for i in norm:
        for note in i.get("notes") or []:
            reasons.append(note)

    # 2) 波动率目标
    vols = {c: annualized_vol(returns_by_code.get(c, [])) for c in
            [i["code"] for i in norm]}
    weights0 = {i["code"]: i["weight"] for i in norm if i.get("weight")}
    scale, scaled = vol_target_scale(weights0, vols, cfg["target_vol"])
    if scale < 1.0:
        reasons.append(f"组合波动超目标，缩仓至 {scale:.0%}")

    # 3) 回撤熔断
    dd = drawdown_state(nav_series or [], cfg["drawdown_limit"])
    if dd["risk_off"]:
        keep = float(cfg["risk_off_weight"])
        total_risk = sum(v for k, v in scaled.items() if k != "__CASH__")
        if total_risk > 0:
            k = keep / total_risk
            scaled = {c: round(w * k, 4) for c, w in scaled.items() if c != "__CASH__"}
        scaled["__CASH__"] = round(1.0 - sum(scaled.values()), 4)
        reasons.append(f"回撤熔断触发（{dd['drawdown']:.1%}），风险仓位压至 {keep:.0%}")

    cash = round(scaled.get("__CASH__", 1.0 - sum(
        v for k, v in scaled.items() if k != "__CASH__")), 4)
    return {
        "weights": {k: v for k, v in scaled.items() if k != "__CASH__" and v > 0},
        "cash": cash,
        "reasons": reasons,
        "risk_off": dd["risk_off"],
        "scale": round(scale, 4),
        "drawdown": dd.get("drawdown"),
    }


# ---------------------------------------------------------------------------
# IO 层（状态持久化 + 实时数据装配）
# ---------------------------------------------------------------------------

def _load_state() -> dict[str, Any]:
    try:
        if PORTFOLIO_FILE.exists():
            with open(PORTFOLIO_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
    except Exception as e:
        logger.warning("读取组合状态失败: %s", e)
    return {"nav": [1.0], "target": None, "history": []}


def _save_state(state: dict[str, Any]) -> None:
    try:
        PORTFOLIO_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(PORTFOLIO_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error("写入组合状态失败: %s", e)


def get_state() -> dict[str, Any]:
    return _load_state()


def compute_target_for_watchlist(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """对当前监控池信号实时计算一次目标持仓（不落盘，预览用）。"""
    from services.journal import list_signals
    from services.watchlist import load_watchlist

    pool = load_watchlist() or {}
    codes = [s["code"] for s in (pool.get("stocks") or [])]
    # 今日共振 B 信号优先作为候选；不足时用监控池前 N 名兜底
    signals = [s for s in list_signals("resonance_daily", limit=50)
               if s.get("code") in codes]
    candidates = [{"code": s["code"], "name": s.get("name", ""),
                   "score": s.get("main_ratio") or 0} for s in signals]
    if not candidates:
        candidates = [{"code": s["code"], "name": s.get("name", ""),
                       "score": s.get("score") or 0}
                      for s in (pool.get("stocks") or [])[:int((cfg or {}).get("top_n", DEFAULTS["top_n"]))]]

    returns_by_code: dict[str, list[float]] = {}
    try:
        from data_sources.kline import fetch_klines
        for c in {x["code"] for x in candidates}:
            rows = fetch_klines(c, scale=240, limit=int((cfg or {}).get("vol_window", DEFAULTS["vol_window"])) + 2)
            closes = [float(r.get("close") or 0) for r in rows if r.get("close")]
            returns_by_code[c] = [closes[i] / closes[i - 1] - 1
                                  for i in range(1, len(closes)) if closes[i - 1] > 0]
    except Exception as e:
        logger.warning("组合层取行情失败: %s", e)

    state = _load_state()
    nav = [float(v) for v in (state.get("nav") or [1.0])]
    return build_target(candidates, returns_by_code, cfg, nav)


def save_target(target: dict[str, Any]) -> dict[str, Any]:
    """确认目标持仓（写状态文件）。"""
    state = _load_state()
    state["target"] = target
    state.setdefault("history", []).append({
        "target": target,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    state["history"] = state["history"][-200:]
    _save_state(state)
    return state
