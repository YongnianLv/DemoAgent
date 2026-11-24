# -*- coding: utf-8 -*-
"""策略统计持久化 — 把每次搜索 ETF 的策略统计结果保存到数据库（策略统计页可查看/纠错）。

存储结构（strategy_stats 表，按 code 最新覆盖；DB 不可用时回退 data/strategy_stats.json）：
{
  "code": "159516",
  "name": "半导体设备ETF国泰",
  "updated_at": "2026-08-21 16:00:00",
  "b_count": 11, "s_count": 14,
  "threshold_pct": 12.3,
  "summary": {...回测汇总...},
  "trades": [...逐笔明细（遇 S 全部卖出）...],
  "open_trade": {...},
  "points": [...页面 B/S 点位（含日期/信号/买入参考/卖出原因），便于逐笔核对...]
}
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from typing import Any

from config import DATA_DIR

logger = logging.getLogger(__name__)

STATS_FILE = DATA_DIR / "strategy_stats.json"
_lock = threading.Lock()


def save_strategy_stats(record: dict[str, Any]) -> dict[str, Any] | None:
    """保存（按 code 覆盖）。返回落库记录；失败回退 JSON 文件。"""
    code = str(record.get("code") or "").strip()
    if not code:
        return None
    record = {
        "code": code,
        "name": record.get("name") or code,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "b_count": int(record.get("b_count") or 0),
        "s_count": int(record.get("s_count") or 0),
        "threshold_pct": record.get("threshold_pct"),
        "summary": record.get("summary") or {},
        "trades": record.get("trades") or [],
        "open_trade": record.get("open_trade"),
        "points": record.get("points") or [],
    }
    try:
        from services.db import save_strategy_stats_db
        if save_strategy_stats_db(record):
            return record
    except Exception as e:
        logger.debug("策略统计写库失败: %s", e)
    # 回退文件
    try:
        with _lock:
            data = _load_file()
            data[code] = record
            STATS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return record
    except Exception as e:
        logger.warning("策略统计文件保存失败: %s", e)
    return None


def _load_file() -> dict[str, dict[str, Any]]:
    if not STATS_FILE.exists():
        return {}
    try:
        data = json.loads(STATS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def list_strategy_stats() -> list[dict[str, Any]]:
    """返回全部已保存的策略统计（新→旧，仅列表字段）。"""
    out: dict[str, dict[str, Any]] = {}
    try:
        from services.db import list_strategy_stats_db
        rows = list_strategy_stats_db()
        if rows:
            out = {r["code"]: r for r in rows}
    except Exception as e:
        logger.debug("策略统计读库失败: %s", e)
    if not out:
        out = _load_file()
    items = list(out.values())
    items.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
    return items


def get_strategy_stats(code: str) -> dict[str, Any] | None:
    """读取单只标的完整统计。"""
    code = str(code).strip()
    try:
        from services.db import get_strategy_stats_db
        rec = get_strategy_stats_db(code)
        if rec:
            return rec
    except Exception as e:
        logger.debug("策略统计单条读库失败: %s", e)
    return _load_file().get(code)


def delete_strategy_stats(code: str) -> bool:
    """删除单条。"""
    code = str(code).strip()
    try:
        from services.db import delete_strategy_stats_db
        if delete_strategy_stats_db(code):
            return True
    except Exception as e:
        logger.debug("策略统计删除失败: %s", e)
    try:
        with _lock:
            data = _load_file()
            if code in data:
                del data[code]
                STATS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False


def clear_strategy_stats() -> int:
    """清空全部，返回删除条数。"""
    n = 0
    try:
        from services.db import clear_strategy_stats_db
        n = clear_strategy_stats_db()
    except Exception as e:
        logger.debug("策略统计清空失败: %s", e)
    try:
        with _lock:
            if STATS_FILE.exists():
                n = max(n, len(_load_file()))
                STATS_FILE.unlink(missing_ok=True)
    except Exception:
        pass
    return n
