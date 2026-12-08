# -*- coding: utf-8 -*-
"""
LLM 客户端 — OpenAI 兼容协议（百炼 / 方舟 / 任意 OpenAI 兼容服务）。

配置来源：运行时设置（settings.json）优先，其次 .env 环境变量。
无 Key 时返回 None（调用方退化为规则回答）。

## 模型降级（2026-11-10 新增）

线上曾出现：主模型 `deepseek-v4.1-flash` 免费额度耗尽，每次请求 403，
研判与对话全部静默降级成规则回答 —— 但账号里还有多个可用模型。
现在每次调用都按「主模型 → 备选链」顺序尝试：

- 401（Key 整体无效）不重试，直接放弃；
- 403 额度耗尽 / 404 模型下线 / 429 限流 / 5xx / 网络异常 → 换下一个模型；
- 流式接口只在**尚未输出任何内容**时切换，避免用户看到两段重复回答。

备选链默认值见 config.LLM_FALLBACK_MODELS，可用 .env 的
`LLM_FALLBACK_MODELS=a,b,c` 或设置页覆盖。
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from config import LLM_MAX_ATTEMPTS
from data_sources.http import get_session
from services.settings import get_llm

logger = logging.getLogger(__name__)

# 值得「换一个模型再试」的 HTTP 状态
_RETRY_STATUS = {403, 404, 408, 409, 425, 429, 500, 502, 503, 504}

# 最近一次成功调用的模型名（排查用：判断是否发生了降级）
_last_model: str = ""

# LLM 调用埋点（内存聚合；单 worker 部署下即可，跨 worker 需落库）
_metrics: dict[str, Any] = {
    "calls": 0, "ok": 0, "fail": 0,
    "total_ms": 0.0, "total_chars": 0, "last": {},
}


def _record(ok: bool, ms: float, chars: int, model: str) -> None:
    _metrics["calls"] += 1
    _metrics["ok" if ok else "fail"] += 1
    _metrics["total_ms"] += ms
    _metrics["total_chars"] += chars
    _metrics["last"] = {
        "ok": ok, "ms": round(ms, 1), "chars": chars,
        "model": model, "at": time.strftime("%H:%M:%S"),
    }


def llm_metrics() -> dict[str, Any]:
    """返回 LLM 调用埋点快照（供日志/自检，不含任何密钥）。"""
    avg_ms = (_metrics["total_ms"] / _metrics["calls"]) if _metrics["calls"] else 0.0
    return {
        **_metrics,
        "avg_ms": round(avg_ms, 1),
    }


def llm_available() -> bool:
    return bool(get_llm().get("api_key"))


def last_model() -> str:
    """最近一次成功使用的模型（未降级时等于配置的主模型）。"""
    return _last_model


def _model_chain(cfg: dict[str, Any]) -> list[str]:
    """主模型 + 备选链，去重保序，最多 LLM_MAX_ATTEMPTS 个。"""
    raw = cfg.get("fallback_models") or []
    if isinstance(raw, str):
        raw = raw.split(",")
    chain: list[str] = []
    for m in [str(cfg.get("model") or "")] + [str(x) for x in raw]:
        m = m.strip()
        if m and m not in chain:
            chain.append(m)
    return chain[: max(1, LLM_MAX_ATTEMPTS)]


def _switchable(status: int, body: str) -> bool:
    """该失败是否值得换下一个模型。

    401 是 Key 无效，换模型无意义；其余（额度/下线/限流/服务端错误）都值得换。
    400 只有提到 model / parameter 时才换 —— 可能是该模型不支持某个参数
    （实测 kimi 系列不支持 temperature=0.3），换模型确实能解决。
    """
    if status == 401:
        return False
    if status in _RETRY_STATUS:
        return True
    low = (body or "").lower()
    return status >= 400 and ("model" in low or "parameter" in low)


def _note_used(model: str, primary: str) -> None:
    global _last_model
    _last_model = model
    if primary and model != primary:
        logger.info("LLM 已降级到备选模型 %s（主模型 %s 不可用）", model, primary)


def chat(
    messages: list[dict[str, str]],
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: int | None = None,
) -> str | None:
    """调用 LLM 生成回复（非流式）。

    messages: [{"role": "system"|"user"|"assistant", "content": "..."}]
    返回文本；整条模型链都失败或未配置时返回 None。
    """
    cfg = get_llm()
    api_key = cfg.get("api_key", "")
    if not api_key:
        return None

    url = str(cfg["base_url"]).rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    primary = str(cfg.get("model") or "")
    started = time.time()

    for model in _model_chain(cfg):
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature if temperature is not None else cfg.get("temperature", 0.7),
            "max_tokens": max_tokens or cfg.get("max_tokens", 1500),
            "stream": False,
        }
        try:
            resp = get_session().post(
                url,
                json=payload,
                headers=headers,
                timeout=(10, timeout or cfg.get("timeout", 60)),
            )
        except Exception as e:
            logger.warning("LLM 调用异常 model=%s: %s", model, e)
            continue

        if resp.status_code != 200:
            logger.warning("LLM 请求失败 model=%s status=%s body=%s",
                           model, resp.status_code, resp.text[:200])
            if not _switchable(resp.status_code, resp.text):
                return None
            continue

        data = resp.json()
        content = (data.get("choices") or [{}])[0].get("message", {}).get("content")
        if content and content.strip():
            _note_used(model, primary)
            _record(True, (time.time() - started) * 1000, len(content), model)
            return content
        # 200 但正文为空：多见于「思考型模型 + max_tokens 太小」（token 全花在 reasoning）
        logger.warning("LLM 返回空正文 model=%s finish=%s，尝试下一个",
                       model, (data.get("choices") or [{}])[0].get("finish_reason"))

    _record(False, (time.time() - started) * 1000, 0, primary)
    return None


def format_tool_result(title: str, content: str) -> str:
    """工具结果 → LLM 上下文片段。"""
    return f"【{title}】\n{content}"


def _open_stream(cfg: dict[str, Any], payload: dict[str, Any], headers: dict[str, str],
                 timeout: int | None):
    """按模型链开流：返回 (响应对象, 实际模型)；全失败返回 (None, "")。

    只在「HTTP 非 200」阶段切换模型 —— 此时还没有向用户输出任何内容，
    切换是安全的。一旦开始读流就不再换，否则会出现两段拼接的回答。
    """
    url = str(cfg["base_url"]).rstrip("/") + "/chat/completions"
    primary = str(cfg.get("model") or "")
    for model in _model_chain(cfg):
        body = {**payload, "model": model}
        try:
            resp = get_session().post(
                url, json=body, headers=headers,
                timeout=(10, timeout or cfg.get("timeout", 60)), stream=True,
            )
        except Exception as e:
            logger.warning("LLM 流式调用异常 model=%s: %s", model, e)
            continue
        if resp.status_code == 200:
            _note_used(model, primary)
            return resp, model
        logger.warning("LLM 流式请求失败 model=%s status=%s body=%s",
                       model, resp.status_code, resp.text[:300])
        if not _switchable(resp.status_code, resp.text):
            break
    return None, ""


def stream_completion(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str = "auto",
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: int | None = None,
):
    """流式调用，同时支持 function calling。

    yield 三类事件（元组，便于编排层直接消费）：
      ("delta", str)            文本增量
      ("tool_calls", list)      本轮模型要求调用的工具（已拼装完整 arguments）
      ("done", finish_reason)   收尾，finish_reason 可能是 "tool_calls" / "stop" / None

    为什么工具决策也走流式：非流式 + 流式两套请求会让「第一轮没有工具」的闲聊
    多等一个来回；统一流式后，纯聊天也是逐字出现的。
    """
    cfg = get_llm()
    api_key = cfg.get("api_key", "")
    if not api_key:
        return

    base_payload: dict[str, Any] = {
        "messages": messages,
        "temperature": temperature if temperature is not None else cfg.get("temperature", 0.7),
        "max_tokens": max_tokens or cfg.get("max_tokens", 1500),
        "stream": True,
    }
    if tools:
        base_payload["tools"] = tools
        base_payload["tool_choice"] = tool_choice

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    started = time.time()
    chars = 0
    resp, _model = _open_stream(cfg, base_payload, headers, timeout)
    if resp is None:
        _record(False, (time.time() - started) * 1000, 0, "")
        yield ("done", "error")
        return

    try:
        # index -> {id, name, arguments}
        acc: dict[int, dict[str, str]] = {}
        finish: str | None = None

        for raw in resp.iter_lines(decode_unicode=False):
            if not raw:
                continue
            line = raw.decode("utf-8", errors="ignore").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                j = json.loads(data)
            except Exception:
                continue

            choice = (j.get("choices") or [{}])[0]
            delta = choice.get("delta") or {}

            content = delta.get("content")
            if content:
                chars += len(content)
                yield ("delta", content)

            for tc in (delta.get("tool_calls") or []):
                idx = int(tc.get("index", 0) or 0)
                slot = acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                if tc.get("id"):
                    slot["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    slot["name"] = fn["name"]          # 分片时以最后一片为准，避免重复拼接
                if fn.get("arguments"):
                    slot["arguments"] += fn["arguments"]

            if choice.get("finish_reason"):
                finish = choice["finish_reason"]

        if acc:
            yield ("tool_calls", [acc[k] for k in sorted(acc)])
        _record(True, (time.time() - started) * 1000, chars, _model)
        yield ("done", finish)

    except Exception as e:
        _record(False, (time.time() - started) * 1000, chars, _model)
        logger.warning("LLM 流式调用异常: %s", e)
        yield ("done", "error")


def chat_stream(
    messages: list[dict[str, str]],
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
    timeout: int | None = None,
):
    """流式调用 LLM，逐段 yield 文本增量。

    用于 SSE 逐字输出：整段生成可能耗时数十秒，逐字输出能显著改善体感。
    若整条模型链都失败，不会 yield 任何内容，调用方据此退化为规则回答。
    """
    cfg = get_llm()
    api_key = cfg.get("api_key", "")
    if not api_key:
        return

    base_payload = {
        "messages": messages,
        "temperature": temperature if temperature is not None else cfg.get("temperature", 0.7),
        "max_tokens": max_tokens or cfg.get("max_tokens", 1500),
        "stream": True,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    resp, _model = _open_stream(cfg, base_payload, headers, timeout)
    if resp is None:
        return

    try:
        for raw in resp.iter_lines(decode_unicode=False):
            if not raw:
                continue
            line = raw.decode("utf-8", errors="ignore").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                j = json.loads(data)
            except Exception:
                continue
            choice = (j.get("choices") or [{}])[0]
            delta = (choice.get("delta") or {}).get("content")
            if delta:
                yield delta
    except Exception as e:
        logger.warning("LLM 流式调用异常: %s", e)
        return
