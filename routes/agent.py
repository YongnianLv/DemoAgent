# -*- coding: utf-8 -*-
"""AI Agent 路由：问答（普通/流式）、会话重置、财经简报、每日行情总结。"""
from __future__ import annotations

import json

from flask import Blueprint, Response, jsonify, request

from agent.brain import chat as agent_chat
from config import AUTH_ENABLED
from routes.common import logger
from services.auth import current_user, require_role

bp = Blueprint("agent", __name__)


@bp.route("/api/agent/chat", methods=["POST"])
def api_agent_chat():
    body = request.get_json(silent=True) or {}
    question = (body.get("question") or "").strip()
    session_id = (body.get("session_id") or "default").strip()[:64]
    if not question:
        return jsonify({"success": False, "msg": "问题不能为空"})
    try:
        # 页面上下文由前端传入（当前页 / 聚焦标的）；用户与角色以服务端 session 为准，
        # 不信任前端自报的角色，避免越权触发写工具。
        context = dict(body.get("context") or {})
        user = current_user() or {}
        context["user"] = user.get("username", "")
        context["role"] = user.get("role", "viewer") if user else ("admin" if not AUTH_ENABLED else "viewer")
        result = agent_chat(question, session_id, context)
        return jsonify({"success": True, **result})
    except Exception as e:
        logger.exception("Agent 处理失败")
        return jsonify({"success": False, "msg": f"处理失败: {e}"})


@bp.route("/api/agent/chat-stream", methods=["POST"])
def api_agent_chat_stream():
    """SSE 流式问答：逐字输出，避免整段生成时前端「思考中…」空等数十秒。

    事件格式（每行一个 JSON，前缀 data: ）：
      {"type":"meta",  "tool":..., "tool_ok":...}
      {"type":"delta", "text":"..."}
      {"type":"done",  "answer":"...", "llm_used":...}
      {"type":"error", "msg":"..."}
    末尾以 data: [DONE] 结束。
    """
    from agent.brain import chat_stream

    body = request.get_json(silent=True) or {}
    question = (body.get("question") or "").strip()
    session_id = (body.get("session_id") or "default").strip()[:64]
    if not question:
        return jsonify({"success": False, "msg": "问题不能为空"}), 400

    context = dict(body.get("context") or {})
    user = current_user() or {}
    context["user"] = user.get("username", "")
    context["role"] = user.get("role", "viewer") if user else ("admin" if not AUTH_ENABLED else "viewer")

    def gen():
        try:
            for ev in chat_stream(question, session_id, context):
                yield "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
        except Exception as e:
            logger.exception("流式问答失败")
            yield "data: " + json.dumps({"type": "error", "msg": f"处理失败: {e}"}, ensure_ascii=False) + "\n\n"
        yield "data: [DONE]\n\n"

    resp = Response(gen(), mimetype="text/event-stream")
    # 关闭缓冲/压缩，确保每个分片即时到达浏览器
    resp.headers["Cache-Control"] = "no-cache, no-transform"
    resp.headers["X-Accel-Buffering"] = "no"
    resp.headers["Connection"] = "keep-alive"
    return resp


@bp.route("/api/agent/tools")
def api_agent_tools():
    """工具清单（调试用）：确认注册了哪些能力、参数结构是什么。

    不返回任何密钥；仅暴露工具名、标题、描述与参数 schema。
    """
    from agent.registry import all_tools

    return jsonify({
        "success": True,
        "count": len(all_tools()),
        "tools": [{
            "name": t.name,
            "title": t.title,
            "description": t.description,
            "mutating": t.mutating,
            "parameters": t.parameters,
        } for t in all_tools()],
    })


@bp.route("/api/agent/reset", methods=["POST"])
@require_role("admin")
def api_agent_reset():
    from agent.brain import clear_session
    body = request.get_json(silent=True) or {}
    clear_session((body.get("session_id") or "default").strip()[:64])
    return jsonify({"success": True})


@bp.route("/api/agent/brief", methods=["POST"])
def api_agent_brief():
    """AI 财经简报：接收新闻与资金上下文，LLM 生成简报。"""
    body = request.get_json(silent=True) or {}
    news = (body.get("news") or "").strip()
    hot_money = (body.get("hot_money") or "").strip()
    if not news and not hot_money:
        return jsonify({"success": False, "msg": "缺少新闻数据"})

    from agent.llm import chat as llm_chat

    system = "你是专业的财经新闻编辑，输出简体中文财经简报。"
    user = (
        "请根据以下今日快讯与资金数据，生成一份 300 字以内的财经简报，包含："
        "①今日要点 2-3 条 ②资金动向 ③风险提示。\n\n"
        f"【快讯】\n{news[:6000]}\n\n【资金动向】\n{hot_money or '暂无'}"
    )
    brief = llm_chat([{"role": "system", "content": system}, {"role": "user", "content": user}], max_tokens=1200)
    if not brief:
        return jsonify({"success": False, "msg": "未配置大模型 Key 或生成失败"})
    return jsonify({"success": True, "brief": brief})


@bp.route("/api/agent/daily-brief", methods=["GET", "POST"])
def api_daily_brief():
    """按时段自动研判（盘前 / 盘中 / 盘后）。

    与上面的 /api/agent/brief 区别：那个是「把新闻丢给模型写一段简报」，
    这个是由系统自己判断当前处于哪个时段、自己决定看什么数据，属于主动研判。

    永远立即返回：没有内容时在后台生成，前端据 status=generating 轮询。
    """
    from services.daily_agent import get_brief

    force = request.args.get("refresh", "false").lower() in ("1", "true", "yes")
    try:
        return jsonify({"success": True, **get_brief(force=force)})
    except Exception as e:
        logger.exception("每日研判获取失败")
        return jsonify({"success": False, "msg": f"获取失败: {e}", "status": "error"})


@bp.route("/api/agent/market-review", methods=["POST", "GET"])
def api_market_review():
    """每日行情总结：自媒体专栏风格（标题 + 导语 + 看点 + 技术面/消息面/资金面/基本面 + 结论）。

    自动采集全球指数、A股指数技术面（MA/量能）、近几日新闻、主力资金，
    交由 LLM 生成；未配置 Key 时规则直出。
    """
    from services.market_review import generate_market_review
    body = request.get_json(silent=True) or {}
    style = (request.args.get("style") or body.get("style") or "professional").strip()
    if style not in ("professional", "vivid", "concise"):
        style = "professional"
    try:
        result = generate_market_review(style=style)
        result["style"] = style
        result["success"] = True
        return jsonify(result)
    except Exception as e:
        logger.exception("每日行情总结生成失败")
        return jsonify({"success": False, "msg": f"生成失败: {e}"})
