# -*- coding: utf-8 -*-
"""
每日钉钉推送 — 盘前/盘后研判 + 当日信号汇总。

与三大策略（momentum_service）推送的关系：
  - 三大策略调仓：信号变化时即时推（momentum 推送，保持不动）；
  - 本模块：按固定节律推「行情研判 + 信号汇总」——
      盘前 08:00 前后：推「盘前研判」（隔夜外盘 + 今日关注）；
      盘后 15:30 后：推「盘后研判」（复盘 + 明日计划）+ 当日信号汇总。

设计原则（与 daily_agent 一致）：
  1. 只推已生成完成的研判（等 daily_agent 生成，不自己生成，避免双份 LLM 调用）；
  2. 每个阶段每天只推一次（本地状态文件记录，进程重启后凭 date 去重）；
  3. 钉钉未配置 / LLM 不可用时静默降级：推规则摘要版，绝不断链；
  4. 盘后研判与信号汇总合成一条 markdown，避免刷屏。
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from typing import Any

from config import DATA_DIR, DAILY_PUSH_ENABLED

logger = logging.getLogger(__name__)

# 推送状态：{"pre": "2026-12-08", "post": "2026-12-08", "signals": "2026-12-08"}
STATE_FILE = DATA_DIR / "daily_push_state.json"

# 盘前推 08:00 之后（研判 07:30 生成，08:00 推送给上早班的人）
PRE_PUSH_HOUR = 8
# 盘后推 15:30 之后（研判 15:00 后生成，15:30 收盘数据稳定再推）
POST_PUSH_HOUR = 15


# --------------------------------------------------------------------------
# 状态（记录当天推过哪个阶段，防重复）
# --------------------------------------------------------------------------

def _load_state() -> dict[str, str]:
    try:
        if STATE_FILE.exists():
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning("读取推送状态失败: %s", e)
    return {}


def _save_state(state: dict[str, str]) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        logger.warning("写入推送状态失败: %s", e)


def _pushed_today(kind: str, today: str) -> bool:
    return _load_state().get(kind) == today


def _mark_pushed(kind: str, today: str) -> None:
    state = _load_state()
    state[kind] = today
    _save_state(state)


# --------------------------------------------------------------------------
# 消息组装（规则层，不依赖 LLM —— 研判正文由 daily_agent 生成）
# --------------------------------------------------------------------------

def _brief_md(entry: dict[str, Any]) -> str:
    """研判 entry → 钉钉 markdown 段。"""
    lines: list[str] = []
    label = entry.get("phase_label") or ""
    headline = entry.get("headline") or ""
    if label:
        lines.append(f"### 【{label}研判】{headline}")
    else:
        lines.append(f"### {headline}")
    lines.append("")
    points = entry.get("points") or []
    if points:
        lines.append("**要点**:")
        for p in points[:5]:
            lines.append(f"- {p}")
    narrative = (entry.get("narrative") or "").strip()
    if narrative:
        lines.append("")
        # 钉钉 markdown 消息建议 20000 字节以内；研判正文都在几百字级
        lines.append(narrative[:1500])
    actions = entry.get("actions") or []
    if actions:
        lines.append("")
        lines.append("**下一步**:")
        for a in actions[:3]:
            lines.append(f"- {a}")
    llm_used = entry.get("llm_used")
    if not llm_used:
        lines.append("")
        lines.append("*(本次研判为规则生成，AI 模型暂不可用)*")
    return "\n".join(lines)


def _signals_md(today: str) -> str:
    """当日信号日志 → 汇总段（来自监控扫描的 B/S、K线、放量信号）。"""
    try:
        from services.journal import list_signals
        records = list_signals(limit=120)
    except Exception as e:
        logger.warning("推送取信号日志失败: %s", e)
        return ""

    today_rows = [r for r in records if str(r.get("date") or r.get("signal_time") or "").startswith(today)]
    if not today_rows:
        return ""

    type_label = {
        "bs": "B/S 共振", "1h_ma_long": "K线做多", "volume_5m": "5分钟放量",
        "resonance_daily": "日线共振",
    }
    by_type: dict[str, list[dict[str, Any]]] = {}
    for r in today_rows:
        by_type.setdefault(str(r.get("signal_type") or "其他"), []).append(r)

    lines = ["### 当日信号汇总", ""]
    for t, rows in by_type.items():
        label = type_label.get(t, t)
        lines.append(f"**{label}**（{len(rows)}）:")
        for r in rows[:6]:
            name = r.get("name") or r.get("code") or ""
            extra = str(r.get("detail") or r.get("reason") or "").strip()
            line = f"- {name}"
            if extra:
                line += f"：{extra[:60]}"
            lines.append(line)
        if len(rows) > 6:
            lines.append(f"- …等 {len(rows)} 条")
        lines.append("")
    return "\n".join(lines).rstrip()


# --------------------------------------------------------------------------
# 推送动作
# --------------------------------------------------------------------------

def _send(title: str, text: str) -> bool:
    from services.notify_dingtalk import send_markdown
    ok, msg = send_markdown(title, text)
    if ok:
        logger.info("钉钉推送成功: %s", title)
    else:
        logger.warning("钉钉推送失败: %s %s", title, msg)
    return ok


def push_phase_brief(phase: str, force: bool = False) -> tuple[bool, str]:
    """推送某阶段研判。返回 (ok, msg)。

    只推 status=ready 的完整研判；generating 时返回提示（下轮 tick 再推）。
    """
    if not DAILY_PUSH_ENABLED:
        return False, "DAILY_PUSH_ENABLED=false"
    today = datetime.now().strftime("%Y-%m-%d")
    if not force and _pushed_today(phase, today):
        return False, "今日已推送过"

    try:
        from services.daily_agent import get_brief
        entry = get_brief()
    except Exception as e:
        return False, f"取研判失败: {e}"

    # 只推当前阶段的内容；跨阶段（如 closed）直接跳过
    if entry.get("phase") != phase:
        return False, f"当前阶段 {entry.get('phase')} 与目标 {phase} 不符"
    if entry.get("status") not in ("ready", "stale"):
        return False, f"研判状态 {entry.get('status')}，等待生成"

    title = f"游龙Agent·{entry.get('phase_label') or phase}研判 {today}"
    ok = _send(title, _brief_md(entry))
    if ok:
        _mark_pushed(phase, today)
    return ok, "ok" if ok else "钉钉发送失败"


def push_daily_signals(force: bool = False) -> tuple[bool, str]:
    """推送当日信号汇总（与盘后研判合成一条，避免刷屏）。"""
    if not DAILY_PUSH_ENABLED:
        return False, "DAILY_PUSH_ENABLED=false"
    today = datetime.now().strftime("%Y-%m-%d")
    if not force and _pushed_today("signals", today):
        return False, "今日已推送过"
    md = _signals_md(today)
    if not md:
        return False, "今日无信号"
    ok = _send(f"游龙Agent·当日信号 {today}", md)
    if ok:
        _mark_pushed("signals", today)
    return ok, "ok" if ok else "钉钉发送失败"


# --------------------------------------------------------------------------
# 调度器钩子（scheduler 主循环每 60s 调一次）
# --------------------------------------------------------------------------

def tick() -> None:
    """按时间窗推送：盘前 08:00 后推 pre；盘后 15:30 推 post + 信号汇总。"""
    if not DAILY_PUSH_ENABLED:
        return
    try:
        now = datetime.now()
        if now.weekday() >= 5:  # 周末不推
            return
        today = now.strftime("%Y-%m-%d")
        h = now.hour

        # 盘前：08:00-09:30 窗口内推一次
        if PRE_PUSH_HOUR <= h < 9 and not _pushed_today("pre", today):
            try:
                push_phase_brief("pre")
            except Exception as e:
                logger.warning("盘前推送异常: %s", e)

        # 盘后：15:30 之后推研判 + 信号汇总
        if h >= POST_PUSH_HOUR:
            if not _pushed_today("post", today):
                try:
                    push_phase_brief("post")
                except Exception as e:
                    logger.warning("盘后推送异常: %s", e)
            if not _pushed_today("signals", today) and _pushed_today("post", today):
                # 等研判推送完成后再推信号（研判没推成不推信号，避免半套消息）
                try:
                    push_daily_signals()
                except Exception as e:
                    logger.warning("信号汇总推送异常: %s", e)
    except Exception as e:
        logger.warning("每日推送 tick 异常: %s", e)
