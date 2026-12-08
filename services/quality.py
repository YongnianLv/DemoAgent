# -*- coding: utf-8 -*-
"""数据质量门禁 — 数据在进入策略/回测之前的验收层。

设计原则：
1. **纯函数优先**：日历对齐、缺口检测、异常值检测均为纯函数（可单测、无 IO）。
2. **门禁结论三态**：pass / warn / fail。策略层只消费 pass 的数据；
   warn 表示可用但记录在案（如最新一根数据在盘后尚未落库）；
   fail 拒绝进入回测（如出现缺口，回测数字不可信）。
3. **源健康度**：挂在统一 HTTP 客户端上的轻量埋点（内存计数，进程内有效），
   延迟/失败率超阈值时源降级为 unhealthy，调度器据此跳过自动扫描。
4. **交易日历**：以「市场中指数日K」为日历源（免费、权威、无需额外依赖），
   缓存 30 分钟；对指定标的的 K 线缺口检测即与日历逐日比对。

典型接入点：
    report = quality.check_kline(code, rows)          # 策略取数后
    if report.status == "fail":
        # 丢弃本次信号计算，写入日志
        ...
    healthy = quality.source_health_snapshot()        # 调度器/设置页展示
"""
from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from typing import Any

logger = logging.getLogger(__name__)

STATUS_PASS = "pass"
STATUS_WARN = "warn"
STATUS_FAIL = "fail"

MAX_GAPS = 0                  # 允许缺口数：0 = 出现任一缺口即 fail（回测口径）
MAX_STALE_DAYS = 3            # 最新数据距今超过 N 个交易日视为 fail（停牌除外无法判定，保守判 warn）
MAX_ZERO_VOLUME_RUN = 5       # 连续零成交量 K 线数（疑似停牌/数据缺失）超过即 warn

CALENDAR_CACHE_TTL = 1800     # 指数日历缓存 30 分钟
_calendar_cache: tuple[float, list[str]] | None = None
_calendar_lock = threading.Lock()

# ---------------------------------------------------------------------------
# 源健康度（HTTP 埋点）
# ---------------------------------------------------------------------------

_HEALTH_WINDOW = 60           # 滑动窗口内保留最近 60 次请求
_HEALTH_FAIL_RATE = 0.5       # 失败率阈值（窗口内）
_HEALTH_AVG_LATENCY = 5.0     # 平均延迟阈值（秒）

_source_stats: dict[str, dict[str, Any]] = {}
_health_lock = threading.Lock()


def record_request(source: str, ok: bool, latency: float) -> None:
    """由统一 HTTP 客户端调用：记录一次请求结果（极轻量，内存操作）。"""
    if not source:
        return
    with _health_lock:
        st = _source_stats.setdefault(source, {"ok": deque(maxlen=_HEALTH_WINDOW),
                                               "lat": deque(maxlen=_HEALTH_WINDOW)})
        st["ok"].append(1 if ok else 0)
        st["lat"].append(latency)


def source_health_snapshot() -> dict[str, dict[str, Any]]:
    """返回各源健康度：{source: {requests, fail_rate, avg_latency, status}}。"""
    out: dict[str, dict[str, Any]] = {}
    with _health_lock:
        for src, st in _source_stats.items():
            oks = list(st["ok"])
            lats = [x for x in st["lat"] if x is not None]
            n = len(oks)
            if n == 0:
                continue
            fail_rate = 1.0 - sum(oks) / n
            avg_lat = sum(lats) / len(lats) if lats else 0.0
            if fail_rate >= _HEALTH_FAIL_RATE:
                status = "unhealthy"
            elif fail_rate >= _HEALTH_FAIL_RATE / 2 or avg_lat >= _HEALTH_AVG_LATENCY:
                status = "degraded"
            else:
                status = "healthy"
            out[src] = {
                "requests": n,
                "fail_rate": round(fail_rate, 3),
                "avg_latency": round(avg_lat, 3),
                "status": status,
            }
    return out


def source_is_available(source: str) -> bool:
    """调度器用：源是否还值得去请求（unhealthy 时省下打爆的时间）。"""
    snap = source_health_snapshot()
    info = snap.get(source)
    return info is None or info["status"] != "unhealthy"


# ---------------------------------------------------------------------------
# 交易日历
# ---------------------------------------------------------------------------

def load_calendar() -> list[str]:
    """交易日历（YYYY-MM-DD 升序）。取上证指数日K作为权威日历源。"""
    global _calendar_cache
    now = time.time()
    with _calendar_lock:
        if _calendar_cache and now - _calendar_cache[0] < CALENDAR_CACHE_TTL:
            return _calendar_cache[1]
    try:
        from data_sources.kline import fetch_klines
        rows = fetch_klines("sh000001", scale=240, limit=500, sina_symbol="sh000001")
        dates = [str(r.get("timestamp") or "")[:10] for r in rows if r.get("timestamp")]
        dates.sort()
        if dates:
            with _calendar_lock:
                _calendar_cache = (now, dates)
            return dates
    except Exception as e:
        logger.debug("交易日历获取失败: %s", e)
    with _calendar_lock:
        return _calendar_cache[1] if _calendar_cache else []


def calendar_window(start: str, end: str) -> list[str]:
    """日历中 [start, end] 闭区间的交易日列表。"""
    dates = load_calendar()
    return [d for d in dates if start <= d <= end]


# ---------------------------------------------------------------------------
# 纯函数校验
# ---------------------------------------------------------------------------

def find_gaps(rows: list[dict[str, Any]], calendar: list[str]) -> list[str]:
    """缺口检测：rows 覆盖的日期范围内，日历有而 rows 缺失的交易日。"""
    if not rows or not calendar:
        return []
    have = {str(r.get("timestamp") or r.get("date") or "")[:10] for r in rows}
    have = {d for d in have if d}
    if not have:
        return []
    first, last = min(have), max(have)
    return [d for d in calendar if first <= d <= last and d not in have]


def find_outliers(rows: list[dict[str, Any]], key: str = "close",
                  mad_limit: float = 8.0) -> list[str]:
    """粗异常值检测：对数收益率按 MAD（中位数绝对偏差）判离群（复权跳变/脏数据）。

    用对数收益而非价格本身，避免长周期价格漂移被误判。用 MAD 而非 z-score：
    单点离群值会把均值/标准差拉偏到检测不出自己（小样本下 z 上界 ≈ √n），
    MAD 对离群值稳健，脏点再多也只影响中位数到二阶。
    """
    if len(rows) < 20:
        return []
    vals = []
    for r in rows:
        try:
            v = float(r.get(key) or 0)
        except (TypeError, ValueError):
            v = 0.0
        vals.append(math.log(v) if v > 0 else 0.0)
    rets = [vals[i] - vals[i - 1] for i in range(1, len(vals))]
    if not rets:
        return []
    med = sorted(rets)[len(rets) // 2]
    dev = sorted(abs(x - med) for x in rets)
    mad = dev[len(dev) // 2]
    if mad <= 0:
        # 中位数偏差为 0（多数收益完全相同）→ 用均值绝对偏差兜底
        mad = sum(abs(x - med) for x in rets) / len(rets)
    if mad <= 0:
        return []
    out = []
    for i, x in enumerate(rets, start=1):
        if abs(x - med) / mad > mad_limit:
            out.append(str(rows[i].get("timestamp") or rows[i].get("date") or "")[:10])
    return out


def zero_volume_run(rows: list[dict[str, Any]]) -> int:
    """末尾连续零成交量的 K 线数（疑似停牌/未开盘）。"""
    run = 0
    for r in reversed(rows):
        try:
            v = float(r.get("volume") or 0)
        except (TypeError, ValueError):
            v = 0.0
        if v <= 0:
            run += 1
        else:
            break
    return run


def stale_days(rows: list[dict[str, Any]], today: str | None = None,
               calendar: list[str] | None = None) -> int:
    """最新数据距今天（按交易日历）落后多少个交易日。"""
    if not rows:
        return 999
    today = today or time.strftime("%Y-%m-%d")
    dates = [str(r.get("timestamp") or r.get("date") or "")[:10] for r in rows]
    last = max(dates) if dates else ""
    cal = calendar if calendar is not None else load_calendar()
    if not cal:
        # 无日历时退化为自然日估计（仅用于 warn 判定，不精确）
        from datetime import datetime, timedelta
        try:
            d = (datetime.strptime(today, "%Y-%m-%d")
                 - datetime.strptime(last, "%Y-%m-%d")).days
            return max(0, d)
        except ValueError:
            return 0
    return sum(1 for d in cal if last < d <= today)


def check_kline(rows: list[dict[str, Any]], code: str = "",
                calendar: list[str] | None = None,
                today: str | None = None) -> dict[str, Any]:
    """K 线数据质量报告。status: pass / warn / fail。

    回测口径下任何缺口都 fail；线上信号口径下缺口 warn（当日数据可能尚未落库）。
    """
    issues: list[str] = []
    status = STATUS_PASS
    if not rows:
        return {"code": code, "status": STATUS_FAIL, "issues": ["无数据"],
                "gaps": [], "outliers": [], "stale": 999, "rows": 0}
    cal = calendar if calendar is not None else load_calendar()
    gaps = find_gaps(rows, cal)
    if gaps:
        issues.append(f"缺口 {len(gaps)} 个交易日: {gaps[0]}~{gaps[-1]}")
        status = STATUS_FAIL
    outliers = find_outliers(rows)
    if outliers:
        issues.append(f"疑似异常值 {len(outliers)} 个: {', '.join(outliers[:3])}")
        if status == STATUS_PASS:
            status = STATUS_WARN
    zv = zero_volume_run(rows)
    if zv > MAX_ZERO_VOLUME_RUN:
        issues.append(f"末尾连续零成交 {zv} 根（疑似停牌/缺数）")
        if status == STATUS_PASS:
            status = STATUS_WARN
    sd = stale_days(rows, today, cal)
    if sd > MAX_STALE_DAYS:
        issues.append(f"最新数据落后 {sd} 个交易日")
        status = STATUS_FAIL
    return {
        "code": code,
        "status": status,
        "issues": issues,
        "gaps": gaps,
        "outliers": outliers,
        "stale": sd,
        "zero_volume_run": zv,
        "rows": len(rows),
    }


def check_fund_flow(history: list[dict[str, Any]], code: str = "",
                    calendar: list[str] | None = None) -> dict[str, Any]:
    """资金流历史质量报告（口径同 check_kline，但缺口只 warn 不 fail：
    东财资金流缺失常见且不破坏价格序列，策略层会自然跳过无 flow 的日期）。
    """
    if not history:
        return {"code": code, "status": STATUS_FAIL, "issues": ["无资金流数据"],
                "gaps": [], "stale": 999, "rows": 0}
    cal = calendar if calendar is not None else load_calendar()
    rows = [{"timestamp": h.get("date")} for h in history if h.get("date")]
    gaps = find_gaps(rows, cal)
    issues = []
    status = STATUS_PASS
    if gaps:
        issues.append(f"缺口 {len(gaps)} 个交易日: {gaps[0]}~{gaps[-1]}")
        status = STATUS_WARN
    sd = stale_days(rows, today=None, calendar=cal)
    if sd > MAX_STALE_DAYS:
        issues.append(f"最新资金流落后 {sd} 个交易日")
        status = STATUS_FAIL
    return {"code": code, "status": status, "issues": issues,
            "gaps": gaps, "stale": sd, "rows": len(history)}


# ---------------------------------------------------------------------------
# 门禁汇总（供路由 / 调度器一次拿到全景）
# ---------------------------------------------------------------------------

def quality_report(codes: list[str] | None = None) -> dict[str, Any]:
    """对监控池（或指定代码）跑一轮门禁 + 源健康度，返回汇总报告。"""
    if codes is None:
        from services.watchlist import load_watchlist
        pool = load_watchlist() or {}
        codes = [s["code"] for s in (pool.get("stocks") or [])]
    reports = {}
    fails = warns = 0
    try:
        from data_sources.kline import fetch_klines
        from data_sources.fund_flow import get_fund_flow
        for code in codes[:80]:           # 上限防慢
            try:
                rows = fetch_klines(code, scale=240, limit=120)
                reports[code] = check_kline(rows, code)
            except Exception as e:
                reports[code] = {"code": code, "status": STATUS_FAIL,
                                 "issues": [f"取数异常: {e}"], "rows": 0}
        for code, rep in reports.items():
            if rep["status"] == STATUS_FAIL:
                fails += 1
            elif rep["status"] == STATUS_WARN:
                warns += 1
    except Exception as e:
        logger.warning("质量报告生成失败: %s", e)
    overall = STATUS_PASS
    if fails:
        overall = STATUS_FAIL
    elif warns:
        overall = STATUS_WARN
    return {
        "checked": len(reports),
        "fails": fails,
        "warns": warns,
        "overall": overall,
        "sources": source_health_snapshot(),
        "details": reports,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
