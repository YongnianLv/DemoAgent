# -*- coding: utf-8 -*-
"""信号归因引擎 — 把「信号」变成「可被审判的记录」。

解决的问题：现有 journal 只记录信号发生，从不回答“这些信号值得信吗”。
本模块对每条 B 类信号计算前向收益（1/5/20 交易日），汇总胜率/期望/相对基准
超额，并按共振条件（main_ratio / breakout / momentum 等）拆分贡献。

投资口径（保守、可审计）：
- 入场价 = 信号日【次日开盘价】（与共振策略“收盘确认 · 次日开盘买入”一致）；
- 前向收益基于入场价，而非信号日收盘价（避免用决策时点买不到的价格）；
- 未来函数保护：只对「信号日 + 20 个交易日已完整过去」的信号出终局统计；
- 基准 = 上证指数同期收益（可配置）；个股信号与指数基准比较为超额。

工程口径：
- 归因结果持久化为 data/signal_attribution.json（+ MySQL），幂等可重算；
- 纯函数 core（eval_signal / summarize）可单测；IO 层单独隔离；
- 调度器收盘后自动 tick，路由支持手动触发。
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from config import DATA_DIR

logger = logging.getLogger(__name__)

ATTRIBUTION_FILE = DATA_DIR / "signal_attribution.json"
FORWARD_HORIZONS = (1, 5, 20)
BENCHMARK_CODE = "sh000001"
MAX_RECORDS = 5000

_lock = threading.Lock()


# ---------------------------------------------------------------------------
# 纯函数核心
# ---------------------------------------------------------------------------

def _px_at(rows: list[dict[str, Any]], dates: list[str], date: str, field: str = "close") -> float | None:
    """取 date 当日的 field 值；缺失返回 None。"""
    i = dates.index(date) if date in dates else -1
    if i < 0:
        return None
    try:
        return float(rows[i].get(field) or 0) or None
    except (TypeError, ValueError):
        return None


def eval_signal(signal: dict[str, Any],
                rows: list[dict[str, Any]],
                today: str | None = None) -> dict[str, Any] | None:
    """对单条信号计算前向收益。

    rows 为该标的日线（升序）。若入场日或某 horizon 终点尚未走完，对应字段
    为 None（pending），不入终局统计。
    """
    sig_date = str(signal.get("date") or "")[:10]
    if not sig_date or not rows:
        return None
    dates = [str(r.get("timestamp") or r.get("date") or "")[:10] for r in rows]
    if sig_date not in dates:
        return None
    i = dates.index(sig_date)
    if i + 1 >= len(rows):
        return None                      # 次日开盘还没走出来
    try:
        entry = float(rows[i + 1].get("open") or 0)
    except (TypeError, ValueError):
        return None
    if entry <= 0:
        return None
    out: dict[str, Any] = {
        "code": signal.get("code", ""),
        "signal_type": signal.get("signal_type", ""),
        "date": sig_date,
        "entry": round(entry, 4),
    }
    for h in FORWARD_HORIZONS:
        j = i + 1 + h                    # 持有 h 个交易日
        if j < len(rows):
            try:
                px = float(rows[j].get("close") or 0)
            except (TypeError, ValueError):
                px = 0.0
            out[f"ret_{h}d"] = round(px / entry - 1, 6) if px > 0 else None
        else:
            out[f"ret_{h}d"] = None
    if today is not None:
        out["evaluated_at"] = today
    return out


def _agg(values: list[float]) -> dict[str, Any]:
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "win_rate": None, "median": None}
    sv = sorted(values)
    mean = sum(values) / n
    median = sv[n // 2] if n % 2 else (sv[n // 2 - 1] + sv[n // 2]) / 2
    return {"n": n, "mean": round(mean, 6),
            "win_rate": round(sum(1 for v in values if v > 0) / n, 4),
            "median": round(median, 6)}


def summarize(evals: list[dict[str, Any]],
              benchmark_rets: dict[str, dict[str, float]] | None = None) -> dict[str, Any]:
    """汇总：总胜率/期望 + 逐信号类型 + 逐条件贡献。

    benchmark_rets: {date: {"1": b1, "5": b5, "20": b20}} 基准同期收益（百分点小数）。
    条件贡献口径：对共振信号 details.conditions 中为 True 的每个条件分组统计，
    回答“这个条件过滤进来的样本表现如何”；缺 conditions 的信号不参与条件拆分。
    """
    by_type: dict[str, list[dict[str, Any]]] = {}
    for e in evals:
        if e.get("ret_20d") is None:
            continue                      # 只统计已走完最长窗口的样本
        by_type.setdefault(e.get("signal_type") or "", []).append(e)

    result: dict[str, Any] = {"by_type": {}, "by_condition": {}}
    for stype, group in by_type.items():
        stat = {f"h{h}": _agg([g[f"ret_{h}d"] for g in group
                               if g.get(f"ret_{h}d") is not None])
                for h in FORWARD_HORIZONS}
        # 基准超额（20日）
        if benchmark_rets:
            excess = []
            for g in group:
                b = benchmark_rets.get(str(g.get("date") or "")[:10], {}).get("20")
                if b is not None and g.get("ret_20d") is not None:
                    excess.append(g["ret_20d"] - b)
            if excess:
                stat["excess_20d"] = _agg(excess)
        result["by_type"][stype] = stat

    # 条件贡献（仅共振信号带 conditions，随信号 payload 传入）
    cond_groups: dict[str, list[float]] = {}
    for e in evals:
        if e.get("ret_20d") is None:
            continue
        conds = (e.get("_conditions") or {})
        for cname, on in conds.items():
            if on:
                cond_groups.setdefault(cname, []).append(e["ret_20d"])
    for cname, vals in cond_groups.items():
        result["by_condition"][cname] = _agg(vals)
    return result


# ---------------------------------------------------------------------------
# IO 层
# ---------------------------------------------------------------------------

def _load() -> dict[str, Any]:
    try:
        import json
        if ATTRIBUTION_FILE.exists():
            with open(ATTRIBUTION_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
    except Exception as e:
        logger.warning("读取归因结果失败: %s", e)
    return {"evals": [], "summary": {}}


def _save(data: dict[str, Any]) -> None:
    import json
    try:
        ATTRIBUTION_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(ATTRIBUTION_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error("写入归因结果失败: %s", e)


def _benchmark_returns(horizons_days: list[str]) -> dict[str, dict[str, float]]:
    """基准（上证指数）在指定信号日的 1/5/20 日同期收益。"""
    try:
        from data_sources.kline import fetch_klines
        rows = fetch_klines(BENCHMARK_CODE, scale=240, limit=500,
                            sina_symbol=BENCHMARK_CODE)
    except Exception as e:
        logger.debug("基准行情获取失败: %s", e)
        return {}
    dates = [str(r.get("timestamp") or "")[:10] for r in rows]
    out: dict[str, dict[str, float]] = {}
    for d in horizons_days:
        if d not in dates:
            continue
        i = dates.index(d)
        if i + 1 >= len(rows):
            continue
        try:
            entry = float(rows[i + 1].get("open") or 0)
        except (TypeError, ValueError):
            continue
        if entry <= 0:
            continue
        item: dict[str, float] = {}
        for h in FORWARD_HORIZONS:
            j = i + 1 + h
            if j < len(rows):
                try:
                    px = float(rows[j].get("close") or 0)
                except (TypeError, ValueError):
                    px = 0.0
                if px > 0:
                    item[str(h)] = px / entry - 1
        out[d] = item
    return out


def tick(force: bool = False) -> dict[str, Any]:
    """对信号日志中未归因/未走完的信号做一轮计算（幂等，调度器收盘后调用）。

    返回 {"evaluated": n, "summary": {...}}。force=True 时全量重算。
    """
    if not _lock.acquire(blocking=False):
        return {"evaluated": 0, "summary": {}, "skipped": "busy"}
    try:
        from services.journal import list_signals
        signals = list_signals(None, limit=500)
        if not signals:
            return {"evaluated": 0, "summary": {}}
        data = _load() if not force else {"evals": [], "summary": {}}
        done_keys = {(e.get("code"), e.get("signal_type"), e.get("date"))
                     for e in data.get("evals", [])}
        pending = [s for s in signals
                   if (s.get("code"), s.get("signal_type"), s.get("date")) not in done_keys]
        if not pending:
            return {"evaluated": 0, "summary": data.get("summary", {})}

        # 按 code 批量取日K（一次拉取服务一组信号）
        by_code: dict[str, list[dict[str, Any]]] = {}
        try:
            from data_sources.kline import fetch_klines
            for code in {s.get("code", "") for s in pending if s.get("code")}:
                by_code[code] = fetch_klines(code, scale=240, limit=500)
        except Exception as e:
            logger.warning("归因取K线失败: %s", e)

        new_evals: list[dict[str, Any]] = []
        for s in pending:
            rows = by_code.get(s.get("code", ""))
            if not rows:
                continue
            e = eval_signal(s, rows)
            if e is None:
                continue
            conds = (s.get("conditions") or {})
            ev = dict(e)
            if conds:
                ev["_conditions"] = conds
            # 保留原信号上下文，供前端展示
            for k in ("name", "main_ratio", "main_net_yi", "momentum7",
                      "threshold_pct", "strategy_version"):
                if s.get(k) is not None:
                    ev[k] = s[k]
            new_evals.append(ev)

        if new_evals:
            data.setdefault("evals", []).extend(new_evals)
            data["evals"] = data["evals"][-MAX_RECORDS:]

        # 汇总（含全部历史 evals；benchmark 只对有 20d 结果的日期取）
        mature_dates = [str(e.get("date") or "")[:10] for e in data["evals"]
                        if e.get("ret_20d") is not None]
        bench = _benchmark_returns(sorted(set(mature_dates))) if mature_dates else {}
        data["summary"] = summarize(data["evals"], bench)
        data["summary"]["benchmark"] = BENCHMARK_CODE
        data["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _save(data)
        return {"evaluated": len(new_evals), "summary": data["summary"]}
    finally:
        _lock.release()


def get_report() -> dict[str, Any]:
    """读取当前归因报告（不触发计算）。"""
    return _load()
