# -*- coding: utf-8 -*-
"""研判账本 lifecycle 回归（写入临时文件，不污染 data/）。"""
from services import predictions


def test_prediction_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(predictions, "PREDICTIONS_FILE", tmp_path / "predictions.json")

    r = predictions.record_prediction({
        "key": "brief:2026-01-01|pre", "phase": "pre", "kind": "daily_brief",
        "headline": "盘前偏强", "actions": ["盯 A"], "digest": "摘要",
        "expected_direction": "up", "reference_code": "sh000001", "reference_date": "2026-01-01",
    })
    assert r["status"] == "pending"
    assert r["expected_direction"] == "up" and r["reference_code"] == "sh000001"
    assert predictions.pending_count() == 1

    lst = predictions.list_predictions()
    assert len(lst) == 1 and lst[0]["headline"] == "盘前偏强"

    # 同 key 幂等覆盖
    predictions.record_prediction({"key": "brief:2026-01-01|pre", "headline": "更新后"})
    assert predictions.pending_count() == 1
    assert predictions.list_predictions()[0]["headline"] == "更新后"

    c = predictions.close_prediction("brief:2026-01-01|pre", "hit", "说中了")
    assert c["status"] == "realized" and c["outcome"] == "hit"
    assert predictions.pending_count() == 0
