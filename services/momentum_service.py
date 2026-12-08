# -*- coding: utf-8 -*-
"""
动量轮动信号服务 — 数据同步 / 信号生成 / 钉钉推送（复用现有调度器线程）。

挂在 services/scheduler.py 的主循环里（每日 15:30 后）：
  - 同步动量池日线（增量，昨日已同步则跳过）
  - 生成信号：周三收盘算 s1/s2，每日算 s3；变化才推送（去重）

与 routes/momentum.py 的分工：本模块是后台任务与核心逻辑，
路由只做参数校验和 JSON 包装。
"""
from __future__ import annotations

import logging
import threading
import traceback
from datetime import datetime, time as dt_time

import pandas as pd

from config import MOMENTUM_AUTO_SYNC, MOMENTUM_PUSH_ENABLED
from data_sources.momentum import (
    ALL_POOL_NAMES,
    UNIVERSE,
    fetch_daily_history,
    invalidate_panel_cache,
    load_panel_from_db,
    next_weekday,
)
from services.momentum_db import (
    last_daily_date,
    save_signal,
    latest_signals,
    upsert_daily,
)
from services.momentum_engine import (
    DataPanel,
    STRATEGIES,
    s1_signal,
    s2_signal,
    s3_blocked,
    s3_should_rebalance,
    s3_weights,
    wls_scores,
)

logger = logging.getLogger(__name__)

_lock = threading.Lock()


def sync_universe(full: bool = False) -> dict:
    """同步全部标的日线。full=True 全量（首装）。返回逐标的行数。

    同时写入 MySQL（原链路）与 DuckDB 本地仓库（可复现回测链路）。
    """
    invalidate_panel_cache()
    results = {}
    for a in UNIVERSE:
        try:
            df = fetch_daily_history(a, full=full)
            n = upsert_daily(df, a["code"], a["name"]) if df is not None else 0
            results[a["name"]] = n
            if n == -1:
                logger.warning("momentum 同步 %s 入库失败（DB 不可用）", a["name"])
            if df is not None and len(df):
                try:
                    from services.warehouse import upsert_klines
                    rows = [{"date": str(r["date"].date()), "open": r["open"],
                             "high": r["high"], "low": r["low"], "close": r["close"],
                             "volume": r["volume"]} for _, r in df.iterrows()]
                    upsert_klines(a["code"], rows, "tencent_fq")
                except Exception as e:
                    logger.warning("momentum 同步 %s 写 DuckDB 失败: %s", a["name"], e)
        except Exception as e:
            results[a["name"]] = f"ERR: {e}"
            logger.warning("momentum 同步 %s 失败: %s", a["name"], e)
    invalidate_panel_cache()
    return results


def _build_panel() -> tuple[DataPanel, pd.Series] | None:
    loaded = load_panel_from_db()
    if not loaded:
        return None
    prices, idx = loaded
    return DataPanel(prices), idx


def _fmt_md(sname: str, signal_date: str, execute_date: str,
            weights: dict, reasons: list[str], prev: dict | None) -> str:
    from data_sources.momentum import CODE2NAME
    lines = [f"### 【{sname}】调仓指令", ""]
    lines.append(f"**信号日**: {signal_date} 收盘")
    lines.append(f"**执行**: {execute_date} 开盘")
    lines.append("")
    lines.append("**目标持仓**:")
    for name, w in weights.items():
        code = _code_of(name) or ""
        arrow = ""
        if prev is not None:
            old = prev.get(name, 0)
            if old > 0 and w > old:
                arrow = " ↑加仓"
            elif old > 0 and w == old:
                arrow = " →持有"
            elif old > 0:
                arrow = " ↓减仓"
            else:
                arrow = " ＋新买"
        lines.append(f"- {name}({code}): {w:.1%}{arrow}")
    if not weights:
        lines.append("- （空仓）")
    sold = [n for n in (prev or {}) if n not in weights]
    if sold:
        lines.append("")
        lines.append(f"**清仓**: {', '.join(sold)}")
    if reasons:
        lines.append("")
        lines.append("**原因**:")
        for r in reasons[:8]:
            lines.append(f"- {r}")
    return "\n".join(lines)


def _code_of(name: str) -> str:
    from data_sources.momentum import UNIVERSE as U
    for a in U:
        if a["name"] == name:
            return a["code"]
    return ""


def _next_trade_date(P: DataPanel, sig_date: pd.Timestamp) -> pd.Timestamp:
    """信号日之后的执行日：数据里有就用，数据尽头（当日出信号常态）推算下一工作日。"""
    dates = P.dates
    pos = dates.get_loc(sig_date) if sig_date in dates else None
    if pos is not None and pos + 1 < len(dates):
        return dates[pos + 1]
    return next_weekday(sig_date)


def run_signals(push: bool = True) -> list[dict]:
    """生成当日全部信号，入库并推送（持仓无变化不推）。返回信号列表。"""
    if not _lock.acquire(blocking=False):
        logger.info("momentum 信号生成已在进行中，跳过并发触发")
        return []
    out = []
    try:
        panel = _build_panel()
        if panel is None:
            logger.warning("momentum 面板不可用（数据未同步？），跳过信号生成")
            return []
        P, idx = panel
        today = pd.Timestamp(datetime.now().date())
        sig_date = None
        for d in reversed(P.dates):
            if d <= today:
                sig_date = d
                break
        if sig_date is None:
            return []
        ex_date = _next_trade_date(P, sig_date)
        logger.info("momentum 信号: 信号日=%s 执行日=%s", sig_date.date(), ex_date.date())

        tasks = []
        if sig_date.weekday() == 2:  # 周三: 周频策略
            tasks = ["s1", "s2", "s3"]
        else:
            tasks = ["s3"]

        # 全表指标只算一次（三策略共享）
        from services.momentum_engine import Precomputed
        pre = Precomputed(P, idx)
        s3_score = wls_scores(P.close)
        s3_block_tab = s3_blocked(P)

        for sid in tasks:
            try:
                prev = latest_signals(sid, limit=1)
                prev_w = prev[0].get("weights") or {} if prev else {}
                if sid == "s1":
                    w, rs = s1_signal(P, sig_date, pre=pre)
                elif sid == "s2":
                    w, rs = s2_signal(P, sig_date, idx, pre=pre)
                else:
                    from data_sources.momentum import POOL3_RISK
                    pool = [n for n in POOL3_RISK if n in P.close.columns]
                    ph = {k for k, v in prev_w.items() if v > 0.01 and k != "国债ETF"}
                    lc = {k: P.close.at[sig_date, k] for k in ph
                          if k in P.close.columns and pd.notna(P.close.at[sig_date, k])}
                    ok, picks, rs = s3_should_rebalance(P, sig_date, s3_score, s3_block_tab,
                                                        pool, ph, lc)
                    if not ok:
                        continue
                    w, wr = s3_weights(pre, sig_date, picks)
                    rs = rs + wr
                if not w:
                    continue
                # 去重：与上次信号一致（权重差<2%）不推送不重复入库
                if prev_w and set(prev_w) == set(w) and all(
                        abs(prev_w.get(k, 0) - v) < 0.02 for k, v in w.items()):
                    continue
                sname = STRATEGIES[sid]["name"]
                save_signal(sid, str(sig_date.date()), str(ex_date.date()),
                            w, "; ".join(rs))
                pushed, pmsg = (False, "未推送")
                if push and MOMENTUM_PUSH_ENABLED:
                    from services.notify_dingtalk import send_markdown
                    pushed, pmsg = send_markdown(
                        f"{sname}调仓",
                        _fmt_md(sname, str(sig_date.date()), str(ex_date.date()),
                                w, rs, prev_w))
                out.append({
                    "strategy": sid, "name": sname,
                    "signal_date": str(sig_date.date()),
                    "execute_date": str(ex_date.date()),
                    "weights": w, "reasons": rs,
                    "pushed": pushed, "push_msg": pmsg,
                })
                logger.info("momentum 信号 %s %s -> %s %s push=%s",
                            sid, sig_date.date(), ex_date.date(), w, pushed)
            except Exception as e:
                logger.error("momentum 信号 %s 失败: %s\n%s", sid, e, traceback.format_exc())
        return out
    finally:
        _lock.release()


# ---------- 调度器接入（由 services/scheduler.py 的主循环每分钟调一次） ----------

_last_sync_date = ""


def tick() -> None:
    """调度器钩子：交易日 15:30 后增量同步 + 15:45 后生成信号（每日一次）。"""
    global _last_sync_date
    try:
        now = datetime.now()
        if now.weekday() >= 5:
            return
        if not MOMENTUM_AUTO_SYNC:
            return
        today = now.strftime("%Y-%m-%d")
        if now.time() >= dt_time(15, 30) and _last_sync_date != today:
            _last_sync_date = today
            last_db = last_daily_date()
            if last_db != today:  # 当日已有数据（手动同步过）则跳过
                r = sync_universe(full=False)
                ok = [k for k, v in r.items() if isinstance(v, int) and v >= 0]
                logger.info("momentum 日线同步: %d/%d 只成功", len(ok), len(r))
        if now.time() >= dt_time(15, 45):
            run_signals(push=True)
    except Exception as e:
        logger.warning("momentum tick 异常: %s", e)
