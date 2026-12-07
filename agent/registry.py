# -*- coding: utf-8 -*-
"""
Agent 工具协议与注册表。

设计目标（可读性 / 模块化）：
  1. 每个工具 = 一份 JSON Schema + 一个纯函数 handler，LLM 侧零硬编码；
  2. handler 统一返回 ToolResult，其中 summary 给模型看、card 给前端渲染；
  3. 工具按域拆分在 tools_market / tools_flow / tools_monitor / tools_info 四个模块，
     本文件只负责协议与汇总，新增工具只需在对应模块里 register(...)。

新增工具的四步：
  ① 写 handler(args: dict, ctx: ToolContext) -> ToolResult
  ② @tool(...) 装饰器声明 name / description / parameters
  ③ 在 registry.load_all() 里 import 对应模块（模块内 import 即注册）
  ④ 前端卡片渲染器已支持通用 card 类型，通常无需改前端
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# 上下文：一次请求内共享的只读信息（用户、页面、当前标的）
# --------------------------------------------------------------------------

@dataclass
class ToolContext:
    """工具执行上下文。

    page    : 前端当前页面（home/market/money/monitor/chat/datacenter/...）
    symbol  : 页面当前聚焦标的（可选）
    user    : 当前登录用户名（只读接口可忽略）
    role    : admin / viewer，写操作类工具据此做二次校验
    """
    page: str = ""
    symbol: str = ""
    user: str = ""
    role: str = "viewer"
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


# --------------------------------------------------------------------------
# 结果：summary 给模型，card 给前端
# --------------------------------------------------------------------------

@dataclass
class ToolResult:
    """工具执行结果。

    ok      : 是否成功
    summary : 紧凑文本，直接拼进 LLM 的 tool 消息（控制 token）
    answer  : 面向用户的自然语言摘要；无 LLM 时直接作为回答，留空则取 summary 前几行
    card    : 结构化卡片，前端渲染成原生组件；None 表示只出文本
    actions : 附加动作按钮，形如 {"label": "看资金", "action": {...}}
    data    : 原始数据（调试 / 二次加工用，不下发给前端）
    """
    ok: bool = True
    summary: str = ""
    answer: str = ""
    card: dict[str, Any] | None = None
    actions: list[dict[str, Any]] = field(default_factory=list)
    data: Any = None

    @classmethod
    def fail(cls, msg: str) -> "ToolResult":
        return cls(ok=False, summary=f"工具执行失败：{msg}", data=None)


# --------------------------------------------------------------------------
# 工具声明
# --------------------------------------------------------------------------

@dataclass
class AgentTool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any], ToolContext], ToolResult]
    title: str = ""
    keywords: list[str] = field(default_factory=list)   # 无 LLM 时的规则兜底匹配
    timeout: float = 20.0
    mutating: bool = False                              # 写操作（需 admin）
    module: str = ""

    def schema(self) -> dict[str, Any]:
        """OpenAI function calling 格式。"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters or {"type": "object", "properties": {}},
            },
        }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if self.mutating and not ctx.is_admin:
            return ToolResult.fail("该操作需要管理员权限")
        started = time.time()
        try:
            result = self.handler(args or {}, ctx)
        except Exception as e:                      # 工具异常绝不能冒泡打断整个对话
            logger.exception("工具 %s 执行异常", self.name)
            return ToolResult.fail(str(e))
        if not isinstance(result, ToolResult):
            return ToolResult.fail(f"工具 {self.name} 返回类型不合法")
        logger.info("tool=%s ok=%s %.0fms", self.name, result.ok, (time.time() - started) * 1000)
        return result


# 名称 → 工具
_REGISTRY: dict[str, AgentTool] = {}


def register(tool: AgentTool) -> AgentTool:
    if tool.name in _REGISTRY:
        logger.warning("工具重名，后者覆盖前者: %s", tool.name)
    _REGISTRY[tool.name] = tool
    return tool


def tool(
    name: str,
    description: str,
    *,
    title: str = "",
    parameters: dict[str, Any] | None = None,
    keywords: list[str] | None = None,
    timeout: float = 20.0,
    mutating: bool = False,
) -> Callable[[Callable[..., ToolResult]], Callable[..., ToolResult]]:
    """装饰器：把 handler 注册成工具。"""

    def deco(fn: Callable[..., ToolResult]) -> Callable[..., ToolResult]:
        register(AgentTool(
            name=name,
            description=description,
            parameters=parameters or {"type": "object", "properties": {}},
            handler=fn,
            title=title or name,
            keywords=keywords or [],
            timeout=timeout,
            mutating=mutating,
            module=fn.__module__,
        ))
        return fn

    return deco


_loaded = False


def load_all() -> dict[str, AgentTool]:
    """导入各域工具模块（import 即注册），返回注册表。"""
    global _loaded
    if not _loaded:
        from agent import tools_market, tools_flow, tools_monitor, tools_info  # noqa: F401
        _loaded = True
    return _REGISTRY


def all_tools() -> list[AgentTool]:
    return list(load_all().values())


def schemas(exclude: set[str] | None = None) -> list[dict[str, Any]]:
    exclude = exclude or set()
    return [t.schema() for t in all_tools() if t.name not in exclude]


def get(name: str) -> AgentTool | None:
    return load_all().get(name)


# --------------------------------------------------------------------------
# 无 LLM 时的规则路由：关键词打分选工具（保留旧版能力，作为降级路径）
# --------------------------------------------------------------------------

def match_by_keywords(text: str) -> AgentTool | None:
    text_l = (text or "").lower()
    best, best_score = None, 0
    for t in all_tools():
        score = sum(1 for kw in t.keywords if kw and kw.lower() in text_l)
        if score > best_score:
            best, best_score = t, score
    return best if best_score > 0 else None


# --------------------------------------------------------------------------
# 卡片构造小工具（各 tools_*.py 复用，保证前端拿到的结构一致）
# --------------------------------------------------------------------------

def card_quotes(title: str, rows: list[dict[str, Any]], *, note: str = "") -> dict[str, Any]:
    """标的列表卡片。row: {code,name,price,change_pct,sub}"""
    return {"type": "quotes", "title": title, "note": note, "rows": rows[:60]}


def card_metrics(title: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """KPI 网格。item: {label,value,unit,trend(up/down/flat),hint}"""
    return {"type": "metrics", "title": title, "items": items[:8]}


def card_rank(title: str, rows: list[dict[str, Any]], *, value_label: str = "主力净流入") -> dict[str, Any]:
    """排行榜（带比例条）。row: {code,name,value,value_text,change_pct}"""
    mx = max([abs(float(r.get("value") or 0)) for r in rows] or [0])
    for r in rows:
        r["ratio"] = round(abs(float(r.get("value") or 0)) / mx, 4) if mx else 0
    return {"type": "rank", "title": title, "value_label": value_label, "rows": rows[:20]}


def card_signals(title: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "signals", "title": title, "rows": rows[:30]}


def card_news(title: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "news", "title": title, "rows": rows[:20]}


def card_table(title: str, columns: list[dict[str, str]], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """通用表格。columns: [{key,label,align,type}]"""
    return {"type": "table", "title": title, "columns": columns, "rows": rows[:50]}


def card_note(title: str, text: str) -> dict[str, Any]:
    return {"type": "note", "title": title, "text": text}


def card_chart(title: str, *, labels: list[str], series: list[dict[str, Any]], kind: str = "line") -> dict[str, Any]:
    """图表卡片。series: [{name,data,color?}]"""
    return {"type": "chart", "title": title, "kind": kind, "labels": labels, "series": series}
