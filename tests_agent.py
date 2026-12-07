# -*- coding: utf-8 -*-
"""Agent 编排自测：mock LLM，验证 多轮 tool-calling / 卡片 / 动作 / 规则降级。

不依赖真实 Key，可在任何环境跑：
    python tests_agent.py
"""
import sys, json
sys.path.insert(0, '.')

from agent import llm
from agent.registry import ToolContext
from agent.orchestrator import run_stream, run


def collect(events):
    out = {"tools": [], "cards": [], "actions": [], "answer": "", "deltas": 0, "steps": []}
    for ev in events:
        t = ev.get("type")
        if t == "step":
            out["steps"].append(ev["n"])
        elif t == "tool_start":
            out["tools"].append((ev["name"], ev.get("ok")))
        elif t == "tool_end":
            out["tools"][-1] = (ev["name"], ev.get("ok"))
            if ev.get("card"):
                out["cards"].append(ev["card"].get("type"))
            out["actions"].extend(ev.get("actions") or [])
        elif t == "delta":
            out["deltas"] += 1
            out["answer"] += ev.get("text") or ""
        elif t == "done":
            out["answer"] = ev.get("answer") or out["answer"]
            out["llm_used"] = ev.get("llm_used")
    return out


# --------------------------------------------------------------------------
# 1) 无 Key → 规则降级
# --------------------------------------------------------------------------
llm.llm_available = lambda: False
r = collect(run_stream("510300 的资金流向", "case1", ToolContext(page="money")))
print("[1] 规则降级  tools=%s cards=%s answer=%r" % (r["tools"], r["cards"], r["answer"][:40]))
assert r["tools"] and r["tools"][0][0] == "fund_flow", r["tools"]
assert r["cards"] == ["metrics"], r["cards"]
assert not r["llm_used"]

# --------------------------------------------------------------------------
# 2) 有 Key → 两轮 tool-calling
# --------------------------------------------------------------------------
calls = {"n": 0}


def fake_stream(messages, tools=None, **kw):
    calls["n"] += 1
    if calls["n"] == 1:
        yield ("tool_calls", [{"id": "c1", "name": "fund_flow", "arguments": '{"code":"510300"}'}])
        yield ("done", "tool_calls")
    else:
        for ch in "沪深300ETF 主力净流出，资金面偏弱。":
            yield ("delta", ch)
        yield ("done", "stop")


llm.llm_available = lambda: True
llm.stream_completion = fake_stream
r = collect(run_stream("510300 资金流向怎么样", "case2", ToolContext(page="money", symbol="510300")))
print("[2] 两轮编排  steps=%s tools=%s cards=%s llm=%s answer=%r"
      % (r["steps"], r["tools"], r["cards"], r["llm_used"], r["answer"][:30]))
assert r["steps"] == [1, 2], r["steps"]
assert r["tools"] and r["tools"][0][0] == "fund_flow" and r["tools"][0][1] is True
assert r["cards"] == ["metrics"]
assert r["llm_used"] and "资金面偏弱" in r["answer"]

# --------------------------------------------------------------------------
# 3) 并行多工具 + 导航动作
# --------------------------------------------------------------------------
calls["n"] = 0


def fake_multi(messages, tools=None, **kw):
    calls["n"] += 1
    if calls["n"] == 1:
        yield ("tool_calls", [
            {"id": "c1", "name": "market_overview", "arguments": "{}"},
            {"id": "c2", "name": "navigate", "arguments": '{"page":"money","code":"510300"}'},
        ])
        yield ("done", "tool_calls")
    else:
        yield ("delta", "已为你打开资金流向。")
        yield ("done", "stop")


llm.stream_completion = fake_multi
r = collect(run_stream("打开资金流向看 510300", "case3", ToolContext(page="home")))
print("[3] 多工具+动作  tools=%s cards=%s actions=%s" % (r["tools"], r["cards"], r["actions"]))
assert len(r["tools"]) == 2, r["tools"]
assert any(a.get("type") == "navigate" and a.get("page") == "money" for a in r["actions"]), r["actions"]

# --------------------------------------------------------------------------
# 4) 工具执行失败不打断流程
# --------------------------------------------------------------------------
calls["n"] = 0


def fake_bad(messages, tools=None, **kw):
    calls["n"] += 1
    if calls["n"] == 1:
        yield ("tool_calls", [{"id": "c1", "name": "no_such_tool", "arguments": "{}"}])
        yield ("done", "tool_calls")
    else:
        yield ("delta", "换只标的试试。")
        yield ("done", "stop")


llm.stream_completion = fake_bad
r = collect(run_stream("随便问问", "case4", ToolContext()))
print("[4] 未知工具容错  tools=%s answer=%r" % (r["tools"], r["answer"]))
assert r["tools"][0][1] is False
assert "换只标的" in r["answer"]

# --------------------------------------------------------------------------
# 5) 非流式接口
# --------------------------------------------------------------------------
calls["n"] = 0
llm.stream_completion = fake_stream
res = run("510300 资金流", "case5", ToolContext())
print("[5] 非流式  llm=%s cards=%s answer=%r" % (res["llm_used"], [c.get("type") for c in res["cards"]], res["answer"][:24]))
assert res["cards"] and res["answer"]

print("\nALL PASS")
