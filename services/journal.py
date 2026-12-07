# -*- coding: utf-8 -*-
"""监控信号日志 — 追加式 JSON 记录，供前端信号页与 Agent 查询。"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

from config import SIGNAL_JOURNAL_FILE

logger = logging.getLogger(__name__)

MAX_RECORDS = 500


def _load() -> list[dict[str, Any]]:
    from services.db import load_signals_db
    db_records = load_signals_db()
    if db_records is not None:
        return db_records
    try:
        if SIGNAL_JOURNAL_FILE.exists():
            with open(SIGNAL_JOURNAL_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception as e:
        logger.warning("读取信号日志失败: %s", e)
    return []


def _save(records: list[dict[str, Any]]) -> None:
    try:
        SIGNAL_JOURNAL_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(SIGNAL_JOURNAL_FILE, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error("写入信号日志失败: %s", e)


def add_signal(signal: dict[str, Any]) -> dict[str, Any]:
    """追加一条信号。

    去重规则：
    - 日线级信号（带 date 字段，如共振策略）：同 code + 同类型 + 同日期只记一次；
    - 盘中信号：同 code + 同类型 + 5 分钟内不重复记录。
    """
    records = _load()
    code = signal.get("code", "")
    sig_type = signal.get("signal_type", "")
    sig_date = str(signal.get("date") or "")
    now = time.time()

    # 去重
    for r in records[-20:]:
        if r.get("code") == code and r.get("signal_type") == sig_type:
            if sig_date:
                if str(r.get("date") or "") == sig_date:
                    return r
            else:
                try:
                    rts = time.mktime(time.strptime(r.get("signal_time", ""), "%Y-%m-%d %H:%M:%S"))
                    if now - rts < 300:
                        return r
                except (ValueError, TypeError):
                    pass

    signal.setdefault("signal_time", time.strftime("%Y-%m-%d %H:%M:%S"))
    signal.setdefault("created_at", time.strftime("%Y-%m-%d %H:%M:%S"))
    records.append(signal)
    from services.db import add_signal_db
    add_signal_db(signal)
    # 仅保留最近 MAX_RECORDS 条
    if len(records) > MAX_RECORDS:
        records = records[-MAX_RECORDS:]
    _save(records)
    return signal


def list_signals(signal_type: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    """查询信号日志（按时间倒序）。"""
    records = _load()
    if signal_type:
        records = [r for r in records if r.get("signal_type") == signal_type]
    records.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    return records[:limit]


def clear_signals() -> int:
    """清空信号日志，返回清除条数。"""
    count = len(_load())
    _save([])
    from services.db import clear_signals_db
    clear_signals_db()
    return count
