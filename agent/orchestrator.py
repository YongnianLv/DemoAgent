# -*- coding: utf-8 -*-
"""
Agent 编排器 —— 多轮 function calling 循环。

一次对话的流程：
    system(含页面上下文) + 历史 + 用户问题
      → LLM 流式返回「文本 / tool_calls」
      → 有 tool_calls：逐个执行工具（发 tool_start / tool_end 事件，携带卡片）
                     把 assistant(tool_calls) + tool(结果摘要) 追加进消息，进入下一轮
      → 无 tool_calls：本轮文本即最终答案
    最多 MAX_STEPS 轮，防止模型陷入工具循环。

事件协议（前端 agentbridge.js 消费）：
    {"type":"step",       "n":1}
    {"type":"tool_start", "name":"fund_flow", "title":"资金流向", "args":{...}}
    {"type":"tool_end",   "name":"fund_flow", "ok":true, "card":{...}, "actions":[...]}
    {"type":"reset"}                              # 丢弃本轮已渲染的过程文本
    {"type":"delta",      "text":"..."}
    {"type":"done",       "answer":"...", "llm_used":true, "steps":2}
    {"type":"error",      "msg":"..."}
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Iterator

from agent import llm, registry
from agent.prompts import FALLBACK_HINT, build_system_prompt
from agent.registry import ToolContext, ToolResult

logger = logging.getLogger(__name__)

MAX_STEPS = 5            # 单次对话最多几轮工具调用
MAX_HISTORY = 8          # 保留最近几条消息进上下文
SESSION_TTL = 3600
MAX_SESSIONS = 200

_sessions: dict[str, list[dict[str, str]]] = {}
_touched: dict[str, float] = {}


# --------------------------------------------------------------------------
# 会话记忆
# --------------------------------------------------------------------------

def _evict(now: float) -> None:
    for k in [k for k, t in _touched.items() if now - t > SESSION_TTL]:
        _sessions.pop(k, None)
        _touched.pop(k, None)
    overflow = len(_sessions) - MAX_SESSIONS
    if overflow > 0:
        for k, _t in sorted(_touched.items(), key=lambda kv: kv[1])[:overflow]:
            _sessions.pop(k, None)
            _touched.pop(k, None)


def get_history(session_id: str) -> list[dict[str, str]]:
    now = time.time()
    _touched[session_id] = now
    hist = _sessions.setdefault(session_id, [])
    _evict(now)
    return hist


def clear_session(session_id: str) -> None:
    _sessions.pop(session_id, None)
    _touched.pop(session_id, None)


def _remember(hist: list[dict[str, str]], question: str, answer: str) -> None:
    hist.append({"role": "user", "content": question})
    hist.append({"role": "assistant", "content": answer[:2000]})
    if len(hist) > MAX_HISTORY:
        hist[:] = hist[-MAX_HISTORY:]


# --------------------------------------------------------------------------
# 工具执行
# --------------------------------------------------------------------------

def _parse_args(raw: str) -> dict[str, Any]:
    raw = (raw or "").strip()
    if not raw:
        return {}
    try:
        val = json.loads(raw)
        return val if isinstance(val, dict) else {}
    except Exception:
        logger.warning("工具参数不是合法 JSON: %s", raw[:200])
        return {}


def _run_tool(name: str, raw_args: str, ctx: ToolContext) -> ToolResult:
    t = registry.get(name)
    if t is None:
        return ToolResult.fail(f"不存在名为 {name} 的工具")
    return t.run(_parse_args(raw_args), ctx)


# --------------------------------------------------------------------------
# 规则兜底（无 LLM Key / 模型不支持 tools）
# --------------------------------------------------------------------------

def _rule_tool_choice(question: str, ctx: ToolContext) -> tuple[str, dict[str, Any]] | None:
    """关键词兜底：挑一个工具。"""
    t = registry.match_by_keywords(question)
    if t is not None:
        args: dict[str, Any] = {}
        try:
            from services.symbols import extract_codes
            codes = extract_codes(question)
        except Exception:
            codes = []
        if codes and t.name in ("fund_flow", "fund_flow_rank"):
            args["code"] = codes[0]
        elif codes and t.name in ("quote", "etf_kline"):
            args["code" if t.name == "etf_kline" else "codes"] = codes[0] if t.name == "etf_kline" else codes
        elif codes:
            args["keyword"] = codes[0]
        elif ctx.symbol and t.name in ("fund_flow", "etf_kline", "quote"):
            args["code" if t.name != "quote" else "codes"] = ctx.symbol
        return t.name, args

    # 没有关键词但问题里有代码 → 直接报价
    try:
        from services.symbols import extract_codes
        codes = extract_codes(question)
    except Exception:
        codes = []
    if codes:
        return "quote", {"codes": codes}
    return None


def _short_summary(text: str, limit: int = 420) -> str:
    """把工具 summary 压成适合直接展示的几句话。

    summary 是给模型看的「事实清单」，常带缩进的明细行；规则模式下直接回显会让
    用户看到一屏原始数据。这里只保留前几条非缩进结论行。
    """
    lines = [ln.strip() for ln in (text or "").split("\n") if ln.strip()]
    head = [ln for ln in lines if not ln.startswith(("·", "-", "  "))][:3]
    return ("\n".join(head) or (lines[0] if lines else ""))[:limit]


def _rule_stream(question: str, hist: list[dict[str, str]], ctx: ToolContext) -> Iterator[dict[str, Any]]:
    choice = _rule_tool_choice(question, ctx)
    if not choice:
        answer = FALLBACK_HINT
        _remember(hist, question, answer)
        yield {"type": "done", "answer": answer, "llm_used": False, "steps": 0}
        return

    name, args = choice
    t = registry.get(name)
    yield {"type": "step", "n": 1}
    yield {"type": "tool_start", "name": name, "title": t.title if t else name, "args": args}
    result = _run_tool(name, json.dumps(args, ensure_ascii=False), ctx)
    yield {
        "type": "tool_end", "name": name, "ok": result.ok,
        "card": result.card,
        "actions": [a.get("action") for a in (result.actions or []) if a.get("action")],
    }

    # 规则模式：优先用工具自带的自然语言摘要，其次才是裁剪后的 summary
    answer = result.answer or _short_summary(result.summary) or (
        "暂时没有取到数据。" if not result.ok else "已取到数据。")
    _remember(hist, question, answer)
    yield {"type": "done", "answer": answer, "llm_used": False, "steps": 1}


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------

def _assistant_tool_message(text: str, tool_calls: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": text or None,
        "tool_calls": [
            {
                "id": tc.get("id") or f"call_{i}",
                "type": "function",
                "function": {"name": tc.get("name", ""), "arguments": tc.get("arguments") or "{}"},
            }
            for i, tc in enumerate(tool_calls)
        ],
    }


def run_stream(question: str, session_id: str = "default", ctx: ToolContext | None = None) -> Iterator[dict[str, Any]]:
    """执行一次对话，yield 事件字典。"""
    question = (question or "").strip()
    if not question:
        yield {"type": "error", "msg": "问题不能为空"}
        return

    ctx = ctx or ToolContext()
    hist = get_history(session_id)

    if not llm.llm_available():
        yield from _rule_stream(question, hist, ctx)
        return

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": build_system_prompt(
            page=ctx.page, symbol=ctx.symbol, username=ctx.user, role=ctx.role)},
        *hist[-MAX_HISTORY:],
        {"role": "user", "content": question},
    ]

    tool_schemas = registry.schemas()
    answer_parts: list[str] = []
    steps_used = 0
    got_any_delta = False

    for step in range(1, MAX_STEPS + 1):
        steps_used = step
        yield {"type": "step", "n": step}

        round_text: list[str] = []
        round_tools: list[dict[str, Any]] = []
        finish: str | None = None

        for kind, payload in llm.stream_completion(messages, tools=tool_schemas):
            if kind == "delta":
                got_any_delta = True
                round_text.append(payload)
                yield {"type": "delta", "text": payload}
            elif kind == "tool_calls":
                round_tools = payload
            elif kind == "done":
                finish = payload

        # 模型要求调工具：本轮的文字只是「过程话术」，让前端丢弃
        if round_tools and step < MAX_STEPS:
            if round_text:
                yield {"type": "reset"}
            messages.append(_assistant_tool_message("".join(round_text), round_tools))

            for tc in round_tools:
                name = tc.get("name") or ""
                t = registry.get(name)
                args = _parse_args(tc.get("arguments") or "")
                yield {
                    "type": "tool_start", "name": name,
                    "title": t.title if t else name, "args": args,
                }
                result = _run_tool(name, tc.get("arguments") or "{}", ctx)
                yield {
                    "type": "tool_end", "name": name, "ok": result.ok,
                    "card": result.card,
                    "actions": [a.get("action") for a in (result.actions or []) if a.get("action")],
                }
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id") or f"call_{name}",
                    "content": (result.summary or ("执行失败" if not result.ok else "无数据"))[:4000],
                })
            continue

        # 没有工具调用 → 本轮文本就是最终答案
        answer_parts = round_text
        break

    answer = "".join(answer_parts).strip()

    if not answer:
        # 模型异常 / 不支持 tools / 达到轮数上限 → 规则兜底，保证用户不会看到空白
        logger.warning("LLM 未产出文本，降级规则回答（finish=%s）", finish)
        choice = _rule_tool_choice(question, ctx)
        if choice:
            name, args = choice
            t = registry.get(name)
            yield {"type": "tool_start", "name": name, "title": t.title if t else name, "args": args}
            result = _run_tool(name, json.dumps(args, ensure_ascii=False), ctx)
            yield {"type": "tool_end", "name": name, "ok": result.ok,
                   "card": result.card, "actions": []}
            answer = result.answer or _short_summary(result.summary) or "暂时没有取到数据。"
        else:
            answer = FALLBACK_HINT
        _remember(hist, question, answer)
        yield {"type": "done", "answer": answer, "llm_used": False, "steps": steps_used}
        return

    _remember(hist, question, answer)
    yield {"type": "done", "answer": answer, "llm_used": True, "steps": steps_used}


def run(question: str, session_id: str = "default", ctx: ToolContext | None = None) -> dict[str, Any]:
    """非流式：把事件流收敛成一个结果字典（兼容旧接口）。"""
    answer, cards, actions, llm_used, steps = "", [], [], False, 0
    for ev in run_stream(question, session_id, ctx):
        et = ev.get("type")
        if et == "delta":
            answer += ev.get("text") or ""
        elif et == "tool_end" and ev.get("card"):
            cards.append(ev["card"])
        elif et == "tool_end":
            actions.extend(ev.get("actions") or [])
        elif et == "done":
            answer = ev.get("answer") or answer
            llm_used = bool(ev.get("llm_used"))
            steps = int(ev.get("steps") or 0)
        elif et == "error":
            return {"answer": ev.get("msg") or "处理失败", "llm_used": False, "cards": [], "actions": []}

    return {
        "answer": answer,
        "llm_used": llm_used,
        "steps": steps,
        "cards": cards,
        "actions": actions,
        "ts": time.strftime("%H:%M:%S"),
    }
