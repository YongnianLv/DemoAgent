# -*- coding: utf-8 -*-
"""
自动信号扫描调度器 —— 后台线程按设定间隔对监控池自动检测信号。

- K线做多信号：默认每 30 分钟自动检测（可在设置页配置 kline_scan_interval）
- 5分钟放量信号：默认每 5 分钟自动检测（可在设置页配置 volume_scan_interval）
- 日线情绪共振：每个交易日收盘后（≥15:05）自动检测一次；错过则在次日开盘前补扫
- K线/放量仅在交易时段运行；手动扫描（/api/scan）保留不变
- 命中信号写入信号日志（每日保留，可在监控页查看当日）
"""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime, timedelta, time as dt_time

from config import DATA_DIR
from data_sources.kline import (
    is_trading_session,
    scan_long_signals,
    scan_volume_spikes,
)
from data_sources.resonance import scan_resonance_signals
from services.journal import add_signal
from services.settings import get_monitor
from services.watchlist import load_watchlist

logger = logging.getLogger(__name__)

_started = False
_stop = threading.Event()
_lock = threading.Lock()
_singleton_fh = None          # 跨进程锁文件句柄（进程存活期间一直持有）


def _codes_from_pool() -> tuple[list[str], dict[str, str]]:
    pool = load_watchlist() or {}
    stocks = pool.get("stocks") or []
    return [s["code"] for s in stocks], {s["code"]: s.get("name", "") for s in stocks}


def _prev_weekday(d: datetime) -> str:
    """返回 d 之前最近的一个工作日（不含 d），YYYY-MM-DD。"""
    p = d
    for _ in range(4):
        p = p - timedelta(days=1)
        if p.weekday() < 5:
            return p.strftime("%Y-%m-%d")
    return ""


def _scan_and_log(sig_type: str) -> int:
    """执行一次指定类型扫描并写入日志，返回命中数。加锁防止并发重复。"""
    if not _lock.acquire(blocking=False):
        return 0
    try:
        # 数据源健康度门禁：sina_kline 近期失败率过高时跳过本轮自动扫描，
        # 避免拿着断连数据算出假信号，也避免继续打爆数据源
        try:
            from services.quality import source_is_available
            if not source_is_available("sina_kline"):
                logger.info("自动扫描[%s]跳过：sina_kline 数据源不健康", sig_type)
                return 0
        except Exception as e:
            logger.debug("健康度检查失败（继续扫描）: %s", e)
        codes, name_map = _codes_from_pool()
        if not codes:
            logger.info("自动扫描跳过：监控池为空")
            return 0
        mon = get_monitor()
        if sig_type == "1h_ma_long":
            hits = scan_long_signals(codes)
        elif sig_type == "resonance_daily":
            hits = scan_resonance_signals(codes)
        else:
            hits = scan_volume_spikes(codes, min_multiple=mon.get("volume_min_multiple"))
        for h in hits:
            h["name"] = name_map.get(h.get("code", ""), "")
        saved = [add_signal(h) for h in hits]
        if saved:
            logger.info("自动扫描[%s]命中 %d 个信号: %s", sig_type, len(saved),
                        ", ".join(f"{s.get('name')}({s.get('code')})" for s in saved[:10]))
        return len(saved)
    except Exception as e:
        logger.warning("自动扫描[%s]异常: %s", sig_type, e)
        return 0
    finally:
        _lock.release()


def _worker() -> None:
    """后台循环：每 5 秒检查一次，按各自间隔触发对应扫描。"""
    last_kline: float = time.time()   # 初始化当前时间，避免启动后立即触发
    last_volume: float = time.time()
    last_resonance: str = ""          # 日线共振：每个交易日只扫一次
    last_brief: float = 0.0           # 时段研判：每 60 秒检查一次是否该出
    mon_cache: dict = {}              # 策略配置本地缓存
    mon_refresh_at: float = 0.0       # 下次刷新策略配置的时间戳
    logger.info("自动信号扫描调度器已启动")

    # 机会榜冷启动要扫十几只，进程一起来就预热，用户打开首页时已有数据
    try:
        from services.opportunities import warm_up
        warm_up()
    except Exception as e:
        logger.warning("机会榜预热失败: %s", e)

    while not _stop.is_set():
        try:
            now = time.time()

            # 时段研判（盘前早报 / 盘中机会 / 盘后复盘）：每分钟检查一次，
            # 该阶段没内容（或盘中已过 45 分钟）才生成，避免反复打模型。
            if now - last_brief >= 60:
                last_brief = now
                try:
                    from services.daily_agent import tick as brief_tick
                    brief_tick()
                except Exception as e:
                    logger.debug("时段研判 tick 失败: %s", e)

                # 每日研判生成完成后顺带钉钉推送（盘前/盘后各一次）
                try:
                    from services.daily_push import tick as push_tick
                    push_tick()
                except Exception as e:
                    logger.debug("每日推送 tick 失败: %s", e)

            # 动量轮动：交易日 15:30 后增量同步日线 + 15:45 后生成信号/推送
            # （与监控扫描同一循环同一节律，不加新线程；momentum 内部有防并发锁）
            try:
                from services.momentum_service import tick as momentum_tick
                momentum_tick()
            except Exception as e:
                logger.debug("momentum tick 失败: %s", e)

            # 策略配置几乎不变：30 秒刷新一次即可（旧实现每 5 秒读一次设置，
            # 每次都走到 MySQL；配合设置层缓存后进一步降为 30 秒一次）
            if now >= mon_refresh_at:
                mon_cache = get_monitor()
                mon_refresh_at = now + 30
            mon = mon_cache
            enabled = bool(mon.get("auto_scan_enabled"))
            if enabled:
                now_dt = datetime.now()
                today = now_dt.strftime("%Y-%m-%d")
                # 日线共振：工作日收盘后(≥15:05)扫描一次；
                # 若服务当天未扫过且最近一个工作日也未扫（如错过收盘），次日开盘前(≤9:30)补扫
                t = now_dt.time()
                after_close = t >= dt_time(15, 5)
                morning_catchup = (
                    t <= dt_time(9, 30)
                    and today != last_resonance
                    and _prev_weekday(now_dt) != last_resonance
                )
                if now_dt.weekday() < 5 and today != last_resonance and (after_close or morning_catchup):
                    _scan_and_log("resonance_daily")
                    last_resonance = today
                    # 共振扫描完成后跑一轮信号归因（收盘数据已齐；失败不影响扫描）
                    try:
                        from services import signal_attribution
                        res = signal_attribution.tick()
                        if res.get("evaluated"):
                            logger.info("信号归因新增 %d 条", res["evaluated"])
                    except Exception as e:
                        logger.debug("信号归因 tick 失败: %s", e)
                if is_trading_session():
                    kline_interval = int(mon.get("kline_scan_interval") or 30)
                    volume_interval = int(mon.get("volume_scan_interval") or 5)
                    if now - last_kline >= kline_interval * 60:
                        _scan_and_log("1h_ma_long")
                        last_kline = now
                    if now - last_volume >= volume_interval * 60:
                        _scan_and_log("volume_5m")
                        last_volume = now
        except Exception as e:
            logger.warning("调度器循环异常: %s", e)
        _stop.wait(5)


def _acquire_singleton_lock() -> bool:
    """跨进程单例锁：只有拿到锁的进程才启动调度线程。

    多 worker / 调试重载 / 多实例部署时，避免每个进程都跑一份自动扫描
    （否则会重复写信号日志、重复打外部接口）。无法加锁时退化为进程内单例，
    不阻断调度功能。
    """
    global _singleton_fh
    try:
        lock_path = DATA_DIR / "scheduler.lock"
        fh = open(lock_path, "a+", encoding="utf-8")
        if os.name == "nt":
            import msvcrt
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                fh.write("l")
                fh.flush()
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        _singleton_fh = fh          # 持有引用，锁在进程退出前不释放
        return True
    except OSError:
        logger.info("调度器已在其它进程中运行，本进程跳过启动")
        return False
    except Exception as e:
        logger.warning("调度器单例锁获取异常(%s)，退化为进程内单例", e)
        return True


def start_scheduler() -> None:
    """启动后台调度线程（幂等）。"""
    global _started
    if _started:
        return
    if not _acquire_singleton_lock():
        _started = True
        return
    _started = True
    t = threading.Thread(target=_worker, name="signal-scheduler", daemon=True)
    t.start()
