# -*- coding: utf-8 -*-
"""
Agent 对外接口（兼容层）。

历史上 brain.py 同时承担「意图匹配 + 工具调度 + LLM 生成」，能力上限受限：
只能关键词命中单个工具，无法多步编排。现在真正的编排逻辑在 agent/orchestrator.py
（LLM function calling 多轮循环），本文件只保留稳定的对外函数名，避免调用方改动。

新增能力请写在 orchestrator / registry / tools_*，不要再往这里堆逻辑。
"""
from __future__ import annotations

from typing import Any, Iterator

from agent.orchestrator import clear_session, run, run_stream
from agent.registry import ToolContext

__all__ = ["chat", "chat_stream", "clear_session", "ToolContext"]


def chat(
    question: str,
    session_id: str = "default",
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """非流式问答，返回 {answer, tool, tool_ok, llm_used, cards, actions, ts}。

    兼容旧字段：tool / tool_ok 由 cards 是否存在推导，前端旧代码仍可读。
    """
    ctx = _ctx_from_dict(context)
    result = run(question, session_id, ctx)
    cards = result.get("cards") or []
    return {
        "answer": result.get("answer", ""),
        "tool": None,
        "tool_ok": bool(cards) or None,
        "llm_used": bool(result.get("llm_used")),
        "cards": cards,
        "actions": result.get("actions") or [],
        "ts": result.get("ts", ""),
    }


def chat_stream(
    question: str,
    session_id: str = "default",
    context: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    """流式问答，yield orchestrator 定义的事件字典。"""
    yield from run_stream(question, session_id, _ctx_from_dict(context))


def _ctx_from_dict(context: dict[str, Any] | None) -> ToolContext:
    """前端传来的上下文 → ToolContext（只取白名单字段，避免脏数据）。"""
    context = context or {}
    return ToolContext(
        page=str(context.get("page") or "")[:24],
        symbol=str(context.get("symbol") or "")[:16],
        user=str(context.get("user") or "")[:32],
        role=str(context.get("role") or "viewer")[:16],
    )
