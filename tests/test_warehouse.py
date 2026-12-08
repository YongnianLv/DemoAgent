# -*- coding: utf-8 -*-
"""DuckDB 仓库读写回环回归（临时文件，不污染 data/）。"""
import pandas as pd
import pytest

from services import warehouse


@pytest.fixture
def wh(tmp_path, monkeypatch):
    monkeypatch.setattr(warehouse, "WAREHOUSE_FILE", tmp_path / "w.duckdb")
    return warehouse


def test_kline_roundtrip(wh):
    rows = [
        {"timestamp": "2026-01-02", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 100},
        {"timestamp": "2026-01-03", "open": 1.5, "high": 3, "low": 1, "close": 2.0, "volume": 200},
    ]
    assert wh.upsert_klines("510300", rows, "sina") == 2
    got = wh.get_klines("510300", "sina")
    assert len(got) == 2
    assert got[0]["timestamp"] == "2026-01-02"
    assert got[0]["close"] == pytest.approx(1.5)
    # 覆盖写入（幂等）
    assert wh.upsert_klines("510300", rows[:1], "sina") == 1
    assert len(wh.get_klines("510300", "sina")) == 2


def test_fund_flow_roundtrip(wh):
    flows = [
        {"date": "2026-01-02", "main_net_yi": 1.23, "main_ratio": 14.86, "close": 1.5, "change_pct": 2.0},
        {"date": "2026-01-03", "main_net_yi": -0.5, "main_ratio": -3.2, "close": 2.0, "change_pct": -1.0},
    ]
    assert wh.upsert_fund_flows("510300", flows, "eastmoney") == 2
    got = wh.get_fund_flows("510300", "eastmoney")
    assert len(got) == 2
    assert got[0]["main_ratio"] == pytest.approx(14.86)


def test_momentum_prices(wh):
    rows = [
        {"timestamp": "2026-01-02", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 100},
        {"timestamp": "2026-01-03", "open": 1.5, "high": 3, "low": 1, "close": 2.0, "volume": 200},
    ]
    wh.upsert_klines("510880", rows, "tencent_fq")
    df = wh.get_momentum_prices("510880", "tencent_fq")
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 2
    assert df.index.name == "date"
    assert df["close"].iloc[-1] == pytest.approx(2.0)


def test_counts(wh):
    c = wh.counts()
    assert c["kline_rows"] == 0
    assert c["fund_flow_rows"] == 0
