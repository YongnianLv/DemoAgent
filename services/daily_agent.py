# -*- coding: utf-8 -*-
"""
按时段自动研判 —— 让 Agent 在合适的时点自己开口。

三个阶段，各有一条固定任务：
  · 盘前（07:30-09:30）：读最新财经快讯 + 隔夜外盘 + 昨日资金，给出开盘前最该盯的方向
  · 盘中（09:30-15:00）：扫今日机会（B/S、K线做多、5分钟放量），指出现在能做什么、风险在哪
  · 盘后（15:00-24:00）：复盘今天的盘面与信号，给出明天的关注清单

三个设计原则：
  1. **不阻塞请求**：接口永远立即返回缓存；没有内容就在后台线程生成，前端轮询。
  2. **不依赖 LLM 也能用**：headline / points 由规则从真实数据算出，narrative 才是模型写的。
     模型超时、没额度、Key 失效时，用户仍能看到一份有数据的研判。
  3. **不重复烧 token**：盘前/盘后同一天只生成一次；盘中 45 分钟内复用。

生成结果落盘 `data/agent_brief.json`，按 `日期|阶段` 存，只保留最近 3 天。
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from config import DATA_DIR

logger = logging.getLogger(__name__)

BRIEF_FILE = DATA_DIR / "agent_brief.json"
KEEP_DAYS = 3

PHASE_LABEL = {"pre": "盘前", "intraday": "盘中", "post": "盘后", "closed": "休市"}

# 盘前/盘后当天只生成一次；盘中 45 分钟内复用（避免每次开 App 都打一次模型）
# 盘前给 90 分钟：7:30 出的早报，9:00 前后消息面可能已变，值得再刷一次。
TTL = {"pre": 90 * 60, "intraday": 45 * 60, "post": 6 * 3600, "closed": 6 * 3600}

_lock = threading.Lock()
_generating: set[str] = set()


# --------------------------------------------------------------------------
# 阶段判定
# --------------------------------------------------------------------------

def current_phase(now: datetime | None = None) -> str:
    """pre / intraday / post / closed。

    00:00-07:30 归为 closed：这时候生成「盘前研判」没有意义（新闻还没出），
    前端会回退到规则速览，等 7:30 后再出正式早报。
    """
    now = now or datetime.now()
    if now.weekday() >= 5:
        return "closed"
    t = now.time()
    h, m = t.hour, t.minute
    minutes = h * 60 + m
    if minutes < 7 * 60 + 30:
        return "closed"
    if minutes < 9 * 60 + 30:
        return "pre"
    if minutes < 15 * 60:
        return "intraday"
    return "post"


def _key(phase: str, now: datetime | None = None) -> str:
    now = now or datetime.now()
    return f"{now:%Y-%m-%d}|{phase}"


# --------------------------------------------------------------------------
# 存储
# --------------------------------------------------------------------------

def _load() -> dict[str, Any]:
    try:
        if BRIEF_FILE.exists():
            with open(BRIEF_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning("读取研判缓存失败: %s", e)
    return {}


def _save(store: dict[str, Any]) -> None:
    try:
        # 按生成时间倒序保留最近 KEEP_DAYS*4 条（每天最多 4 个阶段键），避免文件无限增长
        items = [(k, v) for k, v in store.items() if isinstance(v, dict)]
        items.sort(key=lambda kv: kv[1].get("_at", 0), reverse=True)
        keep = dict(items[:KEEP_DAYS * 4])

        BRIEF_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(BRIEF_FILE, "w", encoding="utf-8") as f:
            json.dump(keep, f, ensure_ascii=False, indent=1)
    except Exception as e:
        logger.warning("写入研判缓存失败: %s", e)


# --------------------------------------------------------------------------
# 取数（全部带兜底，任一失败不影响整体）
# --------------------------------------------------------------------------

def _indexes() -> list[dict[str, Any]]:
    try:
        from config import MARKET_INDEXES
        from data_sources.quotes import fetch_quotes
        quotes = fetch_quotes([c for c, _n in MARKET_INDEXES])
        out = []
        for code, name in MARKET_INDEXES:
            q = quotes.get(code.lower()) or {}
            if q.get("price"):
                out.append({
                    "code": code, "name": name,
                    "price": q.get("price"),
                    "change_pct": q.get("change_percent"),
                })
        return out
    except Exception as e:
        logger.debug("研判取指数失败: %s", e)
        return []


def _global_indexes() -> list[dict[str, Any]]:
    try:
        from data_sources.global_indexes import fetch_global_indexes
        rows = fetch_global_indexes() or []
        return [r for r in rows if r.get("price")][:6]
    except Exception as e:
        logger.debug("研判取外盘失败: %s", e)
        return []


def _news(limit: int = 12) -> list[dict[str, Any]]:
    try:
        from data_sources.news import fetch_all_news
        rows = fetch_all_news(max_items_per_source=limit) or []
        return [{
            "time": r.get("time") or "",
            "source": r.get("source") or "",
            "title": (r.get("title") or "").strip(),
            "content": (r.get("content") or "").strip(),
        } for r in rows[:limit] if (r.get("title") or r.get("content"))]
    except Exception as e:
        logger.debug("研判取新闻失败: %s", e)
        return []


def _wait_board(timeout: float = 45.0) -> dict[str, Any]:
    """等机会榜首次扫描完成（后台线程），最多 timeout 秒。"""
    from services.opportunities import get_opportunities

    deadline = time.time() + timeout
    data = get_opportunities(days=3, limit=60)
    while time.time() < deadline:
        if not data.get("warming"):
            break
        time.sleep(3)
        data = get_opportunities(days=3, limit=60)
    return data


def _emotion() -> dict[str, Any]:
    try:
        from services.market_emotion import get_emotion
        return get_emotion() or {}
    except Exception as e:
        logger.debug("研判取情绪失败: %s", e)
        return {}


# --------------------------------------------------------------------------
# 规则摘要（不依赖模型）
# --------------------------------------------------------------------------

def _fmt_pct(v: Any) -> str:
    try:
        return f"{float(v):+.2f}%"
    except (TypeError, ValueError):
        return "--"


def _rule_summary(phase: str, facts: dict[str, Any]) -> tuple[str, list[str], list[str]]:
    """返回 (headline, points, actions)。全部来自真实数据。"""
    idx = facts.get("indexes") or []
    opp = facts.get("opportunities") or {}
    counts = opp.get("counts") or {}
    movers = opp.get("movers") or {}
    news = facts.get("news") or []
    gidx = facts.get("global") or []

    main_idx = idx[0] if idx else None
    buys = (opp.get("groups") or {}).get("bs_buy") or []
    kline = (opp.get("groups") or {}).get("kline") or []
    volume = (opp.get("groups") or {}).get("volume") or []

    points: list[str] = []
    actions: list[str] = []

    if phase == "pre":
        # 标题用定性判断，要点里放具体数字，避免同一句话出现两遍
        if gidx:
            ups = sum(1 for r in gidx if float(r.get("change_percent") or 0) > 0)
            mood = "外盘偏强" if ups >= len(gidx) / 2 else "外盘偏弱"
            points.append("隔夜：" + "；".join(
                f"{r.get('name')} {_fmt_pct(r.get('change_percent'))}" for r in gidx[:3]))
            headline = f"盘前：{mood}，看开盘资金能否延续"
        elif main_idx:
            chg = float(main_idx.get("change_pct") or 0)
            points.append(f"上一交易日 {main_idx.get('name')} {_fmt_pct(chg)}")
            headline = f"盘前：昨日{'收涨' if chg >= 0 else '收跌'}，看今日资金能否延续"
        else:
            headline = "盘前：等待开盘数据"

        if buys:
            b = buys[0]
            points.append(f"近期买点：{b.get('name')}（{b.get('date', '')[5:]}，{b.get('detail', '')}）")
        if kline:
            k = kline[0]
            points.append(f"K线做多：{k.get('name')} 等 {len(kline)} 只")
        if movers.get("flow_text"):
            points.append(movers["flow_text"])
        if news:
            points.append(f"头条：{news[0].get('title', '')[:42]}")
        if buys:
            actions.append(f"开盘重点盯 {buys[0].get('name')} 的资金是否延续")
        if kline:
            actions.append(f"{kline[0].get('name')} 已站上 MA50，看能否守住")

    elif phase == "intraday":
        chg = main_idx.get("change_pct") if main_idx else None
        head = f"{main_idx.get('name')} {_fmt_pct(chg)}" if main_idx else "盘面"
        total = (counts.get("bs_buy") or 0) + (counts.get("kline") or 0) + (counts.get("volume") or 0)
        headline = f"{head}，{total} 个多头信号" if total else f"{head}，暂无新信号"

        for b in buys[:2]:
            points.append(f"B 买点：{b.get('name')} {_fmt_pct(b.get('main_ratio')).replace('%', '')}% 净占比")
        for k in kline[:2]:
            points.append(f"K线做多：{k.get('name')}（{k.get('time') or '今日'}）")
        for v in volume[:2]:
            points.append(f"{v.get('label')}：{v.get('name')} {v.get('detail', '')}")
        if movers.get("flow_text"):
            points.append(movers["flow_text"])
        if buys:
            actions.append(f"{buys[0].get('name')} 是当前最强的资金共振买点")
        if kline:
            actions.append(f"{kline[0].get('name')} 趋势成立，回踩 MA50 是观察点")

    else:  # post
        up = movers.get("up_count")
        down = movers.get("down_count")
        chg = main_idx.get("change_pct") if main_idx else None
        headline = (f"盘后复盘：{main_idx.get('name')} {_fmt_pct(chg)}"
                    if main_idx else "盘后复盘")

        if up is not None:
            points.append(f"ETF 涨跌家数 {up} / {down}")
        points.append(f"今日信号：B {counts.get('bs_buy', 0)} · K线 {counts.get('kline', 0)} · 放量 {counts.get('volume', 0)} · S {counts.get('bs_sell', 0)}")
        sellers = (opp.get("groups") or {}).get("bs_sell") or []
        if sellers:
            points.append(f"资金撤离：{sellers[0].get('name')} 等 {len(sellers)} 只")
        if movers.get("flow_text"):
            points.append(movers["flow_text"])

        if buys:
            actions.append(f"明日关注 {buys[0].get('name')} 资金能否延续")
        if kline:
            actions.append(f"明日关注 {kline[0].get('name')} 的 MA50 支撑")

    return headline, points[:5], actions[:3]


def _digest(phase: str, facts: dict[str, Any]) -> str:
    """把事实压成一段紧凑文本塞进提示词，减少模型重复取数。"""
    lines: list[str] = [f"【数据快照 · {PHASE_LABEL.get(phase, phase)}】"]

    idx = facts.get("indexes") or []
    if idx:
        lines.append("A股指数：" + "；".join(
            f"{r['name']} {r.get('price')} {_fmt_pct(r.get('change_pct'))}" for r in idx[:5]))
    gidx = facts.get("global") or []
    if gidx:
        lines.append("外盘：" + "；".join(
            f"{r.get('name')} {_fmt_pct(r.get('change_percent'))}" for r in gidx[:5]))

    opp = facts.get("opportunities") or {}
    counts = opp.get("counts") or {}
    lines.append(f"机会扫描：覆盖 {opp.get('scanned', 0)} 只，"
                 f"B买点 {counts.get('bs_buy', 0)}、K线做多 {counts.get('kline', 0)}、"
                 f"5分钟放量 {counts.get('volume', 0)}、S卖点 {counts.get('bs_sell', 0)}")

    groups = opp.get("groups") or {}
    for key, title in (("bs_buy", "B 买点"), ("kline", "K线做多"),
                       ("volume", "放量"), ("bs_sell", "S 卖点")):
        rows = groups.get(key) or []
        if rows:
            lines.append(f"{title}：" + "；".join(
                f"{r.get('name')}({r.get('code')}) {r.get('date', '')[5:]} {r.get('detail', '')}"
                for r in rows[:4]))

    movers = opp.get("movers") or {}
    gainers = movers.get("gainers") or []
    if gainers:
        lines.append("今日涨幅榜：" + "；".join(
            f"{r.get('name')} {_fmt_pct(r.get('change_pct'))} 主力{r.get('main_net_yi')}亿"
            for r in gainers[:5]))
    if movers.get("flow_text"):
        lines.append("资金方向：" + str(movers["flow_text"]))

    emo = facts.get("emotion") or {}
    if emo.get("score") is not None:
        lines.append(f"市场情绪：{emo.get('score')} 分（{emo.get('level', '')}）")

    prev = facts.get("prev") or {}
    if prev:
        lines.append(f"上一交易日研判：{prev.get('headline', '')}")
        if prev.get("actions"):
            lines.append("当时给出的关注：" + "；".join(prev["actions"]))
        if prev.get("narrative"):
            lines.append("（上期正文摘要）" + str(prev["narrative"])[:160])

    news = facts.get("news") or []
    if news:
        lines.append("最新快讯：")
        for n in news[:6]:
            lines.append(f"- [{n.get('time')}] {n.get('title') or n.get('content', '')[:60]}")

    return "\n".join(lines)


# 前端「展开全文」用 miniMd 渲染，只处理加粗与换行：模型若输出 **、#、- 、1)
# 用户会看到裸露的符号。统一在此约束成自然段落（三个时段共用）。
STYLE_RULE = (
    "\n\n输出要求：用自然段落写，不要 Markdown 标记（**、#）、"
    "不要编号、不要列表符号、不要小标题。"
)

PHASE_PROMPT = {
    "pre": (
        "现在是盘前。基于下面的数据快照，给我一份开盘前研判：\n"
        "1) 隔夜外盘和消息面对今天 A 股的影响（1 句话结论）；\n"
        "2) 今天开盘最该盯的 2-3 个方向或标的，说明理由（资金/信号依据）；\n"
        "3) 一条明确的风险提示。\n"
        "结论先行，不要复述数据，不要罗列所有标的。控制在 220 字以内。"
    ),
    "intraday": (
        "现在是盘中。基于下面的数据快照，告诉我：\n"
        "1) 当前盘面最值得做的一件事（或最该回避的一件事），1 句话结论；\n"
        "2) 具体标的与依据（B 买点 / K线做多 / 放量，最多 3 个）；\n"
        "3) 资金是在进攻还是在撤，哪个方向出现背离。\n"
        "只讲现在能执行的，不要泛泛而谈。控制在 220 字以内。"
    ),
    "post": (
        "现在是盘后。基于下面的数据快照做复盘：\n"
        "1) 今天盘面一句话总结（指数、涨跌家数、资金方向）；\n"
        "2) 今天出现了哪些值得记住的信号，哪些是假信号；\n"
        "3) 如果快照里有「上一交易日研判」，先用一句话说明昨天关注的方向今天兑现了没有，再给明天的计划；\n"
        "4) 明天重点关注的 2-3 个标的或方向，以及触发条件。\n"
        "结论先行，控制在 260 字以内。"
    ),
}


# --------------------------------------------------------------------------
# 生成
# --------------------------------------------------------------------------

def _prev_brief(days: int = 5) -> dict[str, Any]:
    """上一个交易日的盘后研判，用于复盘时对照「昨天说的今天兑现没有」。"""
    store = _load()
    for i in range(1, days + 1):
        d = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
        entry = store.get(f"{d}|post")
        if entry and entry.get("headline"):
            return entry
    return {}


def _collect(phase: str) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "indexes": _indexes(),
        "opportunities": _wait_board(),
        "news": _news(12) if phase in ("pre", "post", "intraday") else [],
    }
    if phase == "pre":
        facts["global"] = _global_indexes()
    if phase == "post":
        facts["emotion"] = _emotion()
        facts["prev"] = _prev_brief()
    return facts


def _generate(phase: str) -> None:
    key = _key(phase)
    started = time.time()
    entry: dict[str, Any]
    try:
        facts = _collect(phase)
        headline, points, actions = _rule_summary(phase, facts)

        narrative = ""
        llm_used = False
        try:
            from agent.brain import chat as agent_chat
            from agent.orchestrator import clear_session

            prompt = PHASE_PROMPT.get(phase, "") + STYLE_RULE + "\n\n" + _digest(phase, facts)
            sid = f"brief:{key}"
            res = agent_chat(prompt, sid, {"page": "home"})
            narrative = (res.get("answer") or "").strip()
            llm_used = bool(res.get("llm_used")) and bool(narrative)
            clear_session(sid)
        except Exception as e:
            logger.warning("研判生成（LLM）失败，仅用规则摘要: %s", e)

        if not llm_used:
            # 模型不可用时不要给用户看工具原始明细，用规则结论拼一段通顺的复盘
            parts = [headline + "。"]
            if points:
                parts.append("；".join(points) + "。")
            if actions:
                parts.append("下一步：" + "；".join(actions) + "。")
            narrative = "".join(parts)

        opp = facts.get("opportunities") or {}
        entry = {
            "status": "ready",
            "phase": phase,
            "phase_label": PHASE_LABEL.get(phase, phase),
            "date": datetime.now().strftime("%Y-%m-%d"),
            "generated_at": datetime.now().strftime("%H:%M"),
            "headline": headline,
            "points": points,
            "actions": actions,
            "narrative": narrative,
            "llm_used": llm_used,
            "news": (facts.get("news") or [])[:6],
            "counts": opp.get("counts") or {},
            "movers": {
                "flow_text": (opp.get("movers") or {}).get("flow_text", ""),
                "gainers": ((opp.get("movers") or {}).get("gainers") or [])[:5],
            },
            "indexes": facts.get("indexes") or [],
            "scanned": opp.get("scanned") or 0,
            "_at": time.time(),
        }
        logger.info("研判生成完成（%s，%s，%.1fs，llm=%s）",
                    key, len(narrative), time.time() - started, llm_used)

        # 研判账本：把「今天说了什么」落账，供事后归因（不阻塞、失败不影响主流程）
        try:
            from services.predictions import record_prediction

            # 盘前研判有明确方向预期（外盘/昨日方向 → 今日开盘方向），用于自动归因
            expected_direction = ""
            if phase == "pre":
                gidx = facts.get("global") or []
                if gidx:
                    ups = sum(1 for r in gidx if float(r.get("change_percent") or 0) > 0)
                    expected_direction = "up" if ups >= len(gidx) / 2 else "down"
                elif (facts.get("indexes") or []):
                    chg = float(facts["indexes"][0].get("change_pct") or 0)
                    expected_direction = "up" if chg >= 0 else "down"

            record_prediction({
                "key": f"brief:{key}",
                "kind": "daily_brief",
                "phase": phase,
                "date": entry["date"],
                "headline": headline,
                "actions": actions,
                "digest": narrative[:200],
                "expected_direction": expected_direction,
                "reference_code": "sh000001",
                "reference_date": entry["date"],
            })
        except Exception as e:
            logger.debug("研判落账失败: %s", e)
    except Exception as e:
        logger.warning("研判生成异常: %s", e)
        entry = {
            "status": "ready", "phase": phase, "phase_label": PHASE_LABEL.get(phase, phase),
            "date": datetime.now().strftime("%Y-%m-%d"),
            "generated_at": datetime.now().strftime("%H:%M"),
            "headline": "暂时无法生成研判", "points": [], "actions": [], "narrative": "",
            "llm_used": False, "news": [], "counts": {}, "movers": {}, "indexes": [],
            "scanned": 0, "_at": time.time(),
        }

    # 先落盘再释放生成锁，避免并发请求在空档期又起一个线程
    try:
        store = _load()
        store[key] = entry
        _save(store)
    finally:
        with _lock:
            _generating.discard(key)


def _kick(key: str, phase: str) -> None:
    with _lock:
        if key in _generating:
            return
        _generating.add(key)
    threading.Thread(target=_generate, args=(phase,), daemon=True, name="agent-brief").start()


def _latest(store: dict[str, Any]) -> dict[str, Any] | None:
    rows = [v for v in store.values() if isinstance(v, dict) and v.get("narrative") is not None]
    if not rows:
        return None
    return max(rows, key=lambda v: v.get("_at", 0))


def get_brief(force: bool = False) -> dict[str, Any]:
    """取当前阶段的研判。立即返回，必要时在后台生成。"""
    phase = current_phase()
    now = datetime.now()
    key = _key(phase)

    store = _load()
    entry = store.get(key)
    ttl = TTL.get(phase, 3600)
    fresh = bool(entry) and (now.timestamp() - float(entry.get("_at") or 0) < ttl)

    if fresh and not force:
        # 后台正在刷新时先报 refreshing：否则前端拿到旧内容就停止轮询，
        # 用户点「刷新」要等 TTL 过期（盘中 45 分钟）才看得到新研判。
        if key in _generating:
            return {**entry, "status": "refreshing"}
        return {**entry, "status": "ready"}

    if phase == "closed":
        last = entry or _latest(store)
        if last:
            return {**last, "status": "stale", "phase": phase,
                    "phase_label": PHASE_LABEL.get(phase, phase)}
        return {"status": "idle", "phase": phase, "phase_label": PHASE_LABEL["closed"],
                "date": now.strftime("%Y-%m-%d"), "headline": "", "points": [],
                "actions": [], "narrative": "", "news": [], "counts": {}, "movers": {},
                "indexes": [], "generated_at": ""}

    _kick(key, phase)

    if entry:
        return {**entry, "status": "refreshing"}
    return {"status": "generating", "phase": phase, "phase_label": PHASE_LABEL.get(phase, phase),
            "date": now.strftime("%Y-%m-%d"), "headline": "", "points": [], "actions": [],
            "narrative": "", "news": [], "counts": {}, "movers": {}, "indexes": [],
            "generated_at": ""}


def tick() -> None:
    """调度器每分钟调用一次：该出研判的阶段没内容就补一份。"""
    try:
        phase = current_phase()
        if phase == "closed":
            return
        get_brief()
    except Exception as e:
        logger.debug("研判 tick 异常: %s", e)
