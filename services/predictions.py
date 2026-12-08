# -*- coding: utf-8 -*-
"""研判账本（predictions）—— 记录系统每天「说了什么」，留待事后归因。

为什么要有这一层：
盘前/盘后研判、机会榜每天都在产生观点，但没有「我说对了没有」的闭环，就无法
自我迭代、也无法对用户证明价值。这里把观点落成可审计的记录：
    key（日期|阶段|类型）→ headline / actions / 摘要 → status(pending→realized) → outcome

数据只追加到本地 JSON（data/predictions.json），容量封顶，避免无限增长。
自动「事后对错」需要拿到下一交易日真实行情，属于后续步骤；本模块先保证
观点可落账、可手工/脚本回填 outcome。
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from config import DATA_DIR

logger = logging.getLogger(__name__)

PREDICTIONS_FILE = DATA_DIR / "predictions.json"
MAX_RECORDS = 200


def _load() -> list[dict[str, Any]]:
    try:
        if PREDICTIONS_FILE.exists():
            with open(PREDICTIONS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception as e:
        logger.warning("读取研判账本失败: %s", e)
    return []


def _save(records: list[dict[str, Any]]) -> None:
    try:
        PREDICTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(PREDICTIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=1)
    except Exception as e:
        logger.error("写入研判账本失败: %s", e)


def record_prediction(pred: dict[str, Any]) -> dict[str, Any]:
    """新增/覆盖一条研判记录（按 key 幂等，key 未传时由 date+phase/kind 派生）。"""
    key = pred.get("key") or f"{pred.get('date', '')}|{pred.get('phase') or pred.get('kind', '')}"
    rec = {
        "key": key,
        "date": str(pred.get("date") or ""),
        "phase": str(pred.get("phase") or ""),
        "kind": str(pred.get("kind") or ""),
        "source": str(pred.get("source") or "unknown"),
        "headline": str(pred.get("headline") or ""),
        "actions": list(pred.get("actions") or []),
        "digest": str(pred.get("digest") or "")[:500],
        # 自动归因字段：方向预期 + 参考标的 + 参考日期（无方向预期的记录不自动归因）
        "expected_direction": str(pred.get("expected_direction") or ""),
        "reference_code": str(pred.get("reference_code") or ""),
        "reference_date": str(pred.get("reference_date") or ""),
        "status": "pending",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "realized_at": None,
        "outcome": None,
        "result": None,
    }
    records = _load()
    records = [r for r in records if r.get("key") != key]
    records.append(rec)
    if len(records) > MAX_RECORDS:
        records = records[-MAX_RECORDS:]
    _save(records)
    return rec


def list_predictions(limit: int = 50, status: str | None = None) -> list[dict[str, Any]]:
    """按创建时间倒序返回研判记录。"""
    records = _load()
    if status:
        records = [r for r in records if r.get("status") == status]
    records.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    return records[:limit]


def close_prediction(
    key: str,
    outcome: str,
    result: str = "",
    realized_at: str | None = None,
) -> dict[str, Any] | None:
    """回填一条研判的「事后对错」。

    outcome: "hit"（说中）/ "miss"（说反）/ "inconclusive"（无法判定）。
    """
    records = _load()
    for r in records:
        if r.get("key") == key:
            r["status"] = "realized"
            r["outcome"] = outcome
            r["result"] = result[:500]
            r["realized_at"] = realized_at or time.strftime("%Y-%m-%d %H:%M:%S")
            _save(records)
            return r
    return None


def pending_count() -> int:
    return sum(1 for r in _load() if r.get("status") == "pending")
