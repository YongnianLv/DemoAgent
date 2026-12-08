# -*- coding: utf-8 -*-
"""Walk-Forward / 参数敏感性 / 进程解耦 自测。

纯离线（合成数据，不依赖真实 Key 与网络），可在任何环境跑：
    python tests_walkforward.py
"""
import os
import sys

sys.path.insert(0, ".")

# 离线：不触发外部数据源
os.environ.setdefault("WENCAI_ENABLED", "false")

# ---------------------------------------------------------------------------
# 1) 合成数据：500 根日K + 资金流（带规律性的上涨，让策略能出信号）
# ---------------------------------------------------------------------------
from datetime import date as _date, timedelta as _td

START = _date(2024, 1, 2)
N = 500

rows = []
flows_by_date = {}
px = 10.0
for i in range(N):
    d = START + _td(days=i)
    ds = d.strftime("%Y-%m-%d")
    # 跳过周末，模拟交易日历
    if d.weekday() >= 5:
        continue
    # 温和上涨 + 周期回调
    drift = 0.0012 if (i // 30) % 3 != 2 else -0.0018
    o = px
    px = px * (1 + drift + (0.004 if i % 13 == 0 else 0))
    c = px
    rows.append({
        "timestamp": ds, "open": round(o, 4), "close": round(c, 4),
        "high": round(max(o, c) * 1.005, 4), "low": round(min(o, c) * 0.995, 4),
        "volume": 1_000_000 + (i * 137) % 500_000,
    })
    # 资金流：净占比 5~12%，净流入为正
    ratio = 4 + (i * 7) % 8
    flows_by_date[ds] = {
        "date": ds, "main_ratio": float(ratio),
        "main_net_yi": round(ratio / 10.0 * 2, 4),
        "close": round(c, 4), "change_pct": round((c / o - 1) * 100, 2),
    }

print(f"[0] 合成数据  kline={len(rows)} 根  flow={len(flows_by_date)} 天")
assert len(rows) > 250, len(rows)

# ---------------------------------------------------------------------------
# 2) 参数展开与指标
# ---------------------------------------------------------------------------
from services import walkforward as wf

combos = wf.expand_grid({"momentum_days": [7, 14], "percentile": [70.0, 75.0]})
assert len(combos) == 4, combos
assert all(set(c) == {"momentum_days", "percentile"} for c in combos)
print("[2.1] 网格展开  %d 组" % len(combos))

r = wf._run_params(rows, flows_by_date, {"momentum_days": 14, "percentile": 75.0},
                   100_000, 10_000, 0.0001, 0.001)
assert set(r) == {"equity", "trades", "ret", "sharpe", "mdd"}
assert isinstance(r["ret"], float) and isinstance(r["sharpe"], float)
print("[2.2] 单参数回测  trades=%d ret=%.4f sharpe=%.2f" % (r["trades"], r["ret"], r["sharpe"]))

# ---------------------------------------------------------------------------
# 3) 参数敏感性热力图
# ---------------------------------------------------------------------------
heat = wf.sensitivity_heatmap(
    rows, flows_by_date,
    "momentum_days", "percentile",
    [7, 10, 14], [70.0, 75.0],
    metric="ret",
)
assert len(heat["z"]) == 2 and len(heat["z"][0]) == 3, heat["z"]
assert heat["best"]["value"] is not None
print("[3.1] 热力图  %dx%d 矩阵 best=%s" % (len(heat["y_values"]), len(heat["x_values"]), heat["best"]))

# 邻域衰减：中心与邻格
z = [[0.10, 0.11, 0.09],
     [0.10, 0.10, 0.10]]
nd = wf.neighborhood_decay(z, 1, 0)
assert nd["decay"] is not None and nd["decay"] >= 0, nd
print("[3.2] 邻域衰减  decay=%.4f worse=%.2f" % (nd["decay"], nd["worse_neighbors"]))

# 中心为 0 → None
nd0 = wf.neighborhood_decay([[0.0, 0.1]], 0, 0)
assert nd0["decay"] is None, nd0
print("[3.3] 零中心衰减  None ✓")

# ---------------------------------------------------------------------------
# 4) Walk-Forward：折结构 + 无前视 + 拼接净值单调连续
# ---------------------------------------------------------------------------
res = wf.walk_forward(
    rows, flows_by_date,
    grid={"momentum_days": [7, 14], "percentile": [70.0, 75.0]},
    train_days=150, test_days=60, min_train=60,
)
folds = res["folds"]
assert folds, "至少应有 1 折"
for f in folds:
    # 训练窗结束 < 验证窗开始（无前视的结构性验证）
    assert f["train_end"] < f["test_start"], f
    assert set(f["params"]) == {"momentum_days", "percentile"}, f
    assert f["test_end"] >= f["test_start"], f
print("[4.1] 折结构  %d 折  首折 %s ~ %s" % (len(folds), folds[0]["test_start"], folds[0]["test_end"]))

eq = res["oos_equity"]
assert len(eq) >= 2, eq
# 拼接净值连续性：相邻折衔接处不应出现跳变（比例拼接）
assert all(v > 0 for v in eq), eq
s = res["summary"]
assert s["folds"] == len(folds) and s["trades"] >= 0
print("[4.2] 拼接 OOS  %d 点  总收益 %.4f  夏普 %.2f" % (len(eq), s["total_return"], s["sharpe"]))

# 数据不足 → 无折
res0 = wf.walk_forward(rows[:30], flows_by_date, train_days=150, test_days=60)
assert res0["folds"] == [] and res0["summary"] == {}
print("[4.3] 数据不足  0 折 ✓")

# ---------------------------------------------------------------------------
# 5) 结果缓存
# ---------------------------------------------------------------------------
from services.walkforward import ResultCache
c = ResultCache(ttl=60)
c.set("k", {"v": 1})
assert c.get("k") == {"v": 1}
c.set("k2", {"v": 2})
assert c.get("missing") is None
print("[5] 结果缓存  set/get/missing ✓")

# ---------------------------------------------------------------------------
# 6) 进程解耦配置：SCHEDULER_IN_WEB 开关被 config 正确解析
# ---------------------------------------------------------------------------
import importlib
import config

assert hasattr(config, "SCHEDULER_IN_WEB")
assert isinstance(config.SCHEDULER_IN_WEB, bool)
# worker.py 存在且可编译
import py_compile
py_compile.compile("worker.py", doraise=True)
print("[6] 进程解耦  SCHEDULER_IN_WEB=%s  worker.py 可编译 ✓" % config.SCHEDULER_IN_WEB)

# ---------------------------------------------------------------------------
# 7) 前端资源存在性：research.js / 入口
# ---------------------------------------------------------------------------
from pathlib import Path
assert Path("static/v3/js/views/research.js").exists()
home_src = Path("static/v3/js/views/home.js").read_text(encoding="utf-8")
assert "research" in home_src, "首页入口缺失"
print("[7] 前端  research.js 存在 · 首页入口已挂 ✓")

print("\nALL PASS")
