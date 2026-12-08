# -*- coding: utf-8 -*-
"""研究闭环自测：数据质量门禁 / 信号归因 / 组合层。

纯离线（不依赖真实 Key 与网络），可在任何环境跑：
    python tests_research.py
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, ".")

# ---------------------------------------------------------------------------
# 1) 数据质量门禁 — 纯函数
# ---------------------------------------------------------------------------
from services import quality

cal = [f"2026-10-{d:02d}" for d in range(9, 31)]
rows = [{"timestamp": d} for d in cal]
gaps = quality.find_gaps(rows, cal)
assert gaps == [], gaps

missing = [r for r in rows if r["timestamp"] != "2026-10-15"]
gaps = quality.find_gaps(missing, cal)
assert gaps == ["2026-10-15"], gaps
print("[1.1] 缺口检测  gaps=%s" % gaps)

# 异常值：正常序列无异常；插入一个 3 倍跳变后命中
normal = [{"timestamp": f"2026-10-{d:02d}", "close": 10 + i * 0.1, "volume": 1000.0}
          for i, d in enumerate(range(9, 31))]
assert quality.find_outliers(normal) == []
normal[10]["close"] = 100.0          # 单日 10 倍跳变
out = quality.find_outliers(normal)
assert "2026-10-19" in out, out
print("[1.2] outlier detect  %s" % out)

# 零成交量 / 滞后
zv_rows = [{"timestamp": r["timestamp"], "close": 10.0, "volume": 1000.0}
           for r in normal[:15]] + [
    {"timestamp": f"2026-10-{d:02d}", "close": 10.0, "volume": 0}
    for d in range(24, 31)
]
assert quality.zero_volume_run(zv_rows) == 7, quality.zero_volume_run(zv_rows)
print("[1.3] 零成交检测  run=%d" % quality.zero_volume_run(zv_rows))

# check_kline 三态：完整=pass（today 在序列内）；缺口=fail；无数据=fail
clean = [{"timestamp": f"2026-10-{d:02d}", "close": 10 + i * 0.1, "volume": 1000.0}
         for i, d in enumerate(range(9, 31))]
rep = quality.check_kline(clean, "test", calendar=cal, today="2026-10-30")
assert rep["status"] == "pass", rep
rep2 = quality.check_kline(missing, "test", calendar=cal, today="2026-10-30")
assert rep2["status"] == "fail" and "缺口" in rep2["issues"][0], rep2
rep3 = quality.check_kline([], "test", calendar=cal)
assert rep3["status"] == "fail", rep3
print("[1.4] K线门禁三态  pass/fail/fail ✓")

# 源健康度埋点
for _ in range(10):
    quality.record_request("test_src_ok", True, 0.1)
for _ in range(10):
    quality.record_request("test_src_bad", False, 6.0)
snap = quality.source_health_snapshot()
assert snap["test_src_ok"]["status"] == "healthy", snap
assert snap["test_src_bad"]["status"] == "unhealthy", snap
assert quality.source_is_available("test_src_ok") is True
assert quality.source_is_available("test_src_bad") is False
print("[1.5] 源健康度  ok=healthy bad=unhealthy ✓")

# ---------------------------------------------------------------------------
# 2) 信号归因 — 纯函数
# ---------------------------------------------------------------------------
from services import signal_attribution as sa

# 构造日K：信号日 d0，次日开盘 10.0，之后逐日上涨
base_date = "2026-09-01"
dates = [f"2026-09-{d:02d}" for d in range(1, 25)]
closes = [10.0 * (1 + 0.01 * i) for i in range(len(dates))]
krows = []
for i, d in enumerate(dates):
    krows.append({"timestamp": d, "open": 10.0 if i == 0 else closes[i - 1],
                  "close": closes[i]})

sig = {"code": "510300", "signal_type": "resonance_daily", "date": dates[0],
       "conditions": {"main_ratio": True, "breakout": True, "momentum7": True}}
e = sa.eval_signal(sig, krows)
assert e is not None
assert e["entry"] == 10.0, e
# 1d: close[2]/entry；20d: close[21]/entry
assert abs(e["ret_1d"] - closes[2] / 10.0 + 1) < 1e-9, e
assert abs(e["ret_20d"] - closes[21] / 10.0 + 1) < 1e-9, e
print("[2.1] 前向收益  entry=%.2f ret1d=%.4f ret20d=%.4f"
      % (e["entry"], e["ret_1d"], e["ret_20d"]))

# 未走完的 horizon 为 None；无次日开盘返回 None
sig_pending = dict(sig, date=dates[-1])
e2 = sa.eval_signal(sig_pending, krows)
assert e2 is None, e2
print("[2.2] 未完成样本  pending→None ✓")

# 汇总：3 条全赢的信号
evals = []
for k in (0, 1, 2):
    ev = sa.eval_signal(dict(sig, code=f"50{k}", date=dates[k]), krows)
    ev["_conditions"] = sig["conditions"]
    evals.append(ev)
bench = {dates[k]: {"1": 0.001, "5": 0.005, "20": 0.02} for k in (0, 1, 2)}
summ = sa.summarize(evals, bench)
st = summ["by_type"]["resonance_daily"]
assert st["h20"]["n"] == 3 and st["h20"]["win_rate"] == 1.0, st
assert st["excess_20d"]["mean"] > 0
assert summ["by_condition"]["main_ratio"]["n"] == 3, summ["by_condition"]
print("[2.3] 汇总+条件贡献  n=%d win=100%% excess20d=%.4f"
      % (st["h20"]["n"], st["excess_20d"]["mean"]))

# ---------------------------------------------------------------------------
# 3) 组合层 — 纯函数
# ---------------------------------------------------------------------------
from services import portfolio as pf

# 波动率
flat = [0.001] * 30
assert pf.annualized_vol(flat) < 0.05
wild = [0.03, -0.03] * 15
assert pf.annualized_vol(wild) > 0.3
print("[3.1] 年化波动  flat=%.3f wild=%.3f" % (pf.annualized_vol(flat), pf.annualized_vol(wild)))

# 相关性：完全同步 vs 完全反向
a = [0.01, 0.02, -0.01, 0.005] * 10
b = [0.01, 0.02, -0.01, 0.005] * 10
c = [-0.01, -0.02, 0.01, -0.005] * 10
assert abs(pf.pairwise_corr(a, b) - 1.0) < 1e-9
assert abs(pf.pairwise_corr(a, c) + 1.0) < 1e-9
print("[3.2] 相关性  corr=+1 / -1 ✓")

# 相关性约束：三只高相关 → 后两只降权
rets = {"A": [0.01, -0.005] * 20, "B": [0.01, -0.005] * 20, "C": [0.011, -0.004] * 20}
cands = [{"code": "A", "weight": 1}, {"code": "B", "weight": 1}, {"code": "C", "weight": 1}]
picked = pf.apply_correlation_constraint(cands, rets, corr_limit=0.7)
wts = {p["code"]: p["weight"] for p in picked}
assert wts["A"] == 1.0 and wts["B"] < 1.0 and wts["C"] < 1.0, wts
print("[3.3] 相关性约束  A=%.2f B=%.2f C=%.2f" % (wts["A"], wts["B"], wts["C"]))

# 归一化 + 单票上限（2只×40% → 风险仓位80%，其余现金语义）
items = [{"code": "X", "weight": 10}, {"code": "Y", "weight": 1}]
norm = pf.normalize_weights(items, max_weight=0.4)
nw = {i["code"]: i["weight"] for i in norm}
assert nw["X"] <= 0.4 + 1e-9 and sum(nw.values()) <= 1 + 1e-6, nw
# 3 只时上限不再绑定：合计应回到 1
items3 = [{"code": "X", "weight": 5}, {"code": "Y", "weight": 3}, {"code": "Z", "weight": 2}]
norm3 = pf.normalize_weights(items3, max_weight=0.4)
nw3 = {i["code"]: i["weight"] for i in norm3}
assert abs(sum(nw3.values()) - 1) < 1e-6, nw3
print("[3.4] weight caps  X=%.3f Y=%.3f (2只=0.8) / 3只 sum=%.3f"
      % (nw["X"], nw["Y"], sum(nw3.values())))

# 波动率目标缩仓
weights = {"A": 0.5, "B": 0.5}
vols = {"A": 0.30, "B": 0.10}
scale, scaled = pf.vol_target_scale(weights, vols, target_vol=0.10)
sigma_p = 0.5 * 0.30 + 0.5 * 0.10
expect_scale = 0.10 / sigma_p
assert abs(scale - expect_scale) < 1e-9 and "__CASH__" in scaled, scaled
print("[3.5] 波动率目标  scale=%.3f cash=%.3f" % (scale, scaled["__CASH__"]))

# 回撤熔断
nav_ok = [1.0, 1.05, 1.1, 1.08]
nav_bad = [1.0, 1.1, 0.90, 0.88]
s_ok = pf.drawdown_state(nav_ok)
s_bad = pf.drawdown_state(nav_bad)
assert s_ok["risk_off"] is False, s_ok
assert s_bad["risk_off"] is True and s_bad["drawdown"] <= -0.15, s_bad
print("[3.6] 回撤熔断  normal=off dd=%.1f%% / bad=on dd=%.1f%%"
      % (s_ok["drawdown"] * 100, s_bad["drawdown"] * 100))

# build_target 闭环：高波动候选 → 缩仓 + 现金
sig_cands = [{"code": "A", "score": 3}, {"code": "B", "score": 2}]
rets_hi = {"A": [0.02, -0.02] * 40, "B": [0.01, -0.01] * 40}
t = pf.build_target(sig_cands, rets_hi, {"target_vol": 0.10}, nav_series=[1.0])
assert t["scale"] < 1.0 and t["cash"] > 0, t
assert abs(sum(t["weights"].values()) + t["cash"] - 1) < 1e-3, t
print("[3.7] 组合闭环  weights=%s cash=%.3f reasons=%d"
      % (t["weights"], t["cash"], len(t["reasons"])))

# 熔断状态下组合压至 risk_off_weight
nav_crash = [1.0, 1.1, 0.85, 0.80]
t2 = pf.build_target(sig_cands, rets_hi, {"target_vol": 0.50}, nav_series=nav_crash)
assert t2["risk_off"] is True and t2["cash"] >= 0.79, t2
print("[3.8] 熔断闭环  risk_off=%s cash=%.3f" % (t2["risk_off"], t2["cash"]))

print("\nALL PASS")
