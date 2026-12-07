# -*- coding: utf-8 -*-
"""
每日行情总结 — 自媒体文章生成（专业活泼风格）。
数据采集：全球指数 + A股指数技术面（MA/量能）+ 近几日新闻分类 + 主力资金动向。
生成：LLM 按自媒体专栏风格成文；未配置 Key 时规则模板兜底。
参考风格：《利文斯顿》类财经自媒体 —— 短句标题、市场段子导语、本文看点、分节论述、观点结论、互动收尾。
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any

from data_sources.global_indexes import fetch_global_indexes
from data_sources.hot_money import get_hot_money_summary
from data_sources.kline import compute_ma, fetch_klines
from data_sources.news import fetch_all_news
logger = logging.getLogger(__name__)

# A股主要指数（新浪格式代码 → 显示名）
A_INDEXES: list[tuple[str, str]] = [
    ("sh000001", "上证指数"),
    ("sz399001", "深证成指"),
    ("sz399006", "创业板指"),
    ("sh000300", "沪深300"),
    ("sh000688", "科创50"),
]

# 新闻时间桶
def _bucket_news(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """按时间把新闻分为 今天 / 昨天 / 近几天。"""
    now = datetime.now()
    today = now.strftime("%m-%d")
    yesterday = (now - timedelta(days=1)).strftime("%m-%d")
    buckets: dict[str, list[dict[str, Any]]] = {"today": [], "yesterday": [], "recent": []}
    for it in items:
        t = str(it.get("time", ""))[:5]
        if t == today:
            buckets["today"].append(it)
        elif t == yesterday:
            buckets["yesterday"].append(it)
        else:
            buckets["recent"].append(it)
    return buckets


def _fallback_funds(top: int = 8) -> list[dict[str, Any]]:
    """东财资金失败时，用同花顺个股资金流（ggzjl）兜底，字段对齐东财结构。"""
    try:
        from data_sources.data_center import fetch_module
        r = fetch_module("ggzjl")
        rows = r.get("rows", []) or []
        result = []
        for row in rows[:top]:
            code = str(row.get("代码") or row.get("股票代码") or "").strip()
            name = str(row.get("名称") or row.get("股票简称") or row.get("简称") or "").strip()
            if not code:
                continue
            result.append({
                "code": code,
                "name": name,
                "price": row.get("最新价") or row.get("现价") or "--",
                "change_percent": _to_float(row.get("涨跌幅")),
                "main_net_flow": _to_float(row.get("净额") or row.get("净流入") or row.get("主力净流入")),
                "main_flow_ratio": _to_float(row.get("净占比") or row.get("主力净占比")),
            })
        return result
    except Exception as e:
        logger.warning("同花顺资金流兜底失败: %s", e)
        return []


def _to_float(v: Any) -> float:
    try:
        if v is None or v == "" or v == "--":
            return 0.0
        return float(str(v).replace("%", "").replace("亿", "").replace("万", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _fmt_flow(v: Any) -> str:
    """资金额格式化：元 → 亿/万。"""
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        return "--"
    if abs(v) >= 1e8:
        return f"{v / 1e8:.2f}亿"
    if abs(v) >= 1e4:
        return f"{v / 1e4:.0f}万"
    return f"{v:.0f}"


def _collect_index_tech(sina_symbol: str, name: str) -> dict[str, Any]:
    """单指数日K技术面：MA5/10/20/60、日/5日/20日涨跌幅、量比。"""
    try:
        rows = fetch_klines("", scale=240, limit=90, sina_symbol=sina_symbol)
        if len(rows) < 25:
            return {"name": name, "ok": False}
        closes = [r["close"] for r in rows]
        last = rows[-1]
        ma5, ma10, ma20, ma60 = (
            compute_ma(closes, 5)[-1], compute_ma(closes, 10)[-1],
            compute_ma(closes, 20)[-1], compute_ma(closes, 60)[-1],
        )
        chg_day = (last["close"] / last["open"] - 1) * 100 if last["open"] else 0
        chg5 = (closes[-1] / closes[-6] - 1) * 100 if len(closes) >= 6 else 0
        chg20 = (closes[-1] / closes[-21] - 1) * 100 if len(closes) >= 21 else 0
        vol_ratio = last["volume"] / rows[-2]["volume"] if rows[-2]["volume"] > 0 else 0
        return {
            "name": name, "ok": True, "close": last["close"], "date": last["timestamp"],
            "chg_day": chg_day, "chg5": chg5, "chg20": chg20,
            "ma5": ma5, "ma10": ma10, "ma20": ma20, "ma60": ma60, "vol_ratio": vol_ratio,
        }
    except Exception as e:
        logger.warning("指数技术面失败 %s: %s", name, e)
        return {"name": name, "ok": False}


def collect_context() -> dict[str, Any]:
    """采集每日行情总结所需的全部上下文。"""
    # 1. 全球指数
    try:
        indexes = fetch_global_indexes()
    except Exception as e:
        logger.warning("全球指数采集失败: %s", e)
        indexes = []

    # 2. A股指数技术面
    tech = [_collect_index_tech(sym, name) for sym, name in A_INDEXES]
    tech_ok = [t for t in tech if t.get("ok")]

    # 3. 新闻分类
    try:
        news_items = fetch_all_news(40)
    except Exception as e:
        logger.warning("新闻采集失败: %s", e)
        news_items = []
    news_buckets = _bucket_news(news_items)

    # 4. 资金面（东财优先；失败时用同花顺个股资金流兜底）
    hm_updated = ""
    try:
        hm = get_hot_money_summary(10, 8)
        hm_updated = hm.get("updated_at", "")
        if not hm.get("stocks") and not hm.get("etfs"):
            hm = {"stocks": _fallback_funds(), "etfs": [], "updated_at": hm_updated}
    except Exception as e:
        logger.warning("资金采集失败: %s", e)
        hm = {"stocks": _fallback_funds(), "etfs": [], "updated_at": ""}

    # 5. 龙虎榜（游资情绪，可选，失败不影响主流程）
    longhu: dict[str, Any] = {"rows": []}
    try:
        from data_sources.data_center import fetch_module
        longhu = fetch_module("longhu")
    except Exception as e:
        logger.warning("龙虎榜采集失败: %s", e)

    return {
        "indexes": indexes,
        "tech": tech_ok,
        "news": news_buckets,
        "hot_stocks": hm.get("stocks", []),
        "hot_etfs": hm.get("etfs", []),
        "longhu": longhu.get("rows", []),
        "hm_updated_at": hm_updated,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "today": datetime.now().strftime("%m月%d日"),
        "weekday": "周" + "一二三四五六日"[datetime.now().weekday()],
    }


# ---------- 上下文格式化 ----------

def _fmt_indexes(ctx: dict[str, Any]) -> str:
    lines = []
    grouped: dict[str, list[str]] = {}
    for q in ctx["indexes"]:
        mkt = q.get("market", "其他")
        sign = "+" if (q.get("change_percent") or 0) >= 0 else ""
        grouped.setdefault(mkt, []).append(
            f"{q.get('name')} {q.get('price')} {sign}{q.get('change_percent')}%"
        )
    for mkt in ["A股", "港股", "韩股", "美股"]:
        if mkt in grouped:
            lines.append(f"- {mkt}: " + "、".join(grouped[mkt]))
    return "\n".join(lines) or "（无数据）"


def _fmt_tech(ctx: dict[str, Any]) -> str:
    lines = []
    for t in ctx["tech"]:
        if not t.get("ok"):
            continue
        if t["ma5"] > t["ma10"] > t["ma20"]:
            pos = "多头排列（短线最强）"
        elif t["ma5"] < t["ma10"] < t["ma20"]:
            pos = "空头排列（趋势偏弱）"
        else:
            pos = "均线纠缠（方向未明）"
        vs_ma20 = "站上20日线" if t["close"] > t["ma20"] else "跌破20日线"
        lines.append(
            f"- {t['name']} 收{t['close']:.2f}（{t['date']}）日涨幅{t['chg_day']:+.2f}% / "
            f"5日{t['chg5']:+.2f}% / 20日{t['chg20']:+.2f}% | MA5={t['ma5']:.0f} MA10={t['ma10']:.0f} "
            f"MA20={t['ma20']:.0f} MA60={t['ma60']:.0f} | {pos}、{vs_ma20} | 量比{t['vol_ratio']:.2f}"
        )
    return "\n".join(lines) or "（无数据）"


def _fmt_news_bucket(items: list[dict[str, Any]], label: str, limit: int = 12) -> str:
    if not items:
        return ""
    lines = [f"【{label}】"]
    for it in items[:limit]:
        body = (it.get("content") or it.get("title") or "").strip()
        subj = f"（话题:{it.get('subjects')}）" if it.get("subjects") else ""
        lines.append(f"- [{it.get('time')} {it.get('source')}] {body[:150]}{subj}")
    return "\n".join(lines)


def _fmt_news(ctx: dict[str, Any]) -> str:
    parts = []
    today = _fmt_news_bucket(ctx["news"].get("today", []), "今天（重点）", 15)
    if today:
        parts.append(today)
    yesterday = _fmt_news_bucket(ctx["news"].get("yesterday", []), "昨天", 8)
    if yesterday:
        parts.append(yesterday)
    recent = _fmt_news_bucket(ctx["news"].get("recent", []), "近几天", 8)
    if recent:
        parts.append(recent)
    return "\n".join(parts) or "（无新闻数据）"


def _fmt_hot_money(ctx: dict[str, Any]) -> str:
    lines = []
    stocks = ctx["hot_stocks"][:8]
    if stocks:
        lines.append("【个股主力净流入 TOP】")
        for s in stocks:
            sign = "+" if (s.get("main_net_flow") or 0) >= 0 else ""
            lines.append(
                f"- {s.get('name')}({s.get('code')}) 主力净流入{sign}{_fmt_flow(s.get('main_net_flow'))}"
                f" 涨{(s.get('change_percent') or 0):+.2f}%"
            )
    etfs = ctx["hot_etfs"][:6]
    if etfs:
        lines.append("【ETF 主力净流入 TOP】")
        for s in etfs:
            sign = "+" if (s.get("main_net_flow") or 0) >= 0 else ""
            lines.append(
                f"- {s.get('name')}({s.get('code')}) 净流入{sign}{_fmt_flow(s.get('main_net_flow'))}"
                f" 涨{(s.get('change_percent') or 0):+.2f}%"
            )
    if ctx.get("hm_updated_at"):
        lines.append(f"（资金数据时间：{ctx['hm_updated_at']}）")
    if not stocks and not etfs:
        lines.append("（东财资金接口暂不可用，本次无资金榜数据）")
    return "\n".join(lines)


def _fmt_longhu(ctx: dict[str, Any]) -> str:
    rows = ctx.get("longhu", [])[:8]
    if not rows:
        return ""
    # 兼容不同列名
    def pick(row, *names):
        for n in names:
            if n in row and str(row[n]).strip():
                return str(row[n]).strip()
        return ""
    lines = ["【今日龙虎榜（游资/机构席位）】"]
    for r in rows:
        code = pick(r, "代码", "股票代码")
        name = pick(r, "名称", "股票简称", "简称")
        chg = pick(r, "涨跌幅")
        net = pick(r, "净买入额", "龙虎榜净买额", "净额")
        if not name and not code:
            continue
        lines.append(f"- {name}({code}) 涨跌幅{chg} 净买入{net}")
    return "\n".join(lines) or ""


def _fmt_context(ctx: dict[str, Any]) -> str:
    """全部上下文 → LLM 输入文本。"""
    return f"""今天是 {ctx['today']}（{ctx['weekday']}），数据采集于 {ctx['updated_at']}。

【全球指数行情】
{_fmt_indexes(ctx)}

【A股主要指数技术面（日K，MA+量能）】
{_fmt_tech(ctx)}

【财经快讯（按时间分桶）】
{_fmt_news(ctx)}

【主力资金动向】
{_fmt_hot_money(ctx)}

【龙虎榜（游资情绪）】
{_fmt_longhu(ctx) or "（今日暂无龙虎榜数据）"}
"""


# ---------- 生成 ----------

_SYSTEM_PROMPT = """你是游龙 Agent 的资深市场分析师，负责撰写每日行情总结。文风要求：专业、简练、克制、数据驱动。避免口语化、网络用语、段子、夸张修辞与情绪化表达。涨红跌绿是 A 股惯例，分析 A 股时务必遵守。面向中文投资者，输出简体中文 Markdown，结构清晰、观点明确、论据基于数据，并在文末给出风险提示。"""

_USER_PROMPT = """请根据以下今日采集的真实市场数据，撰写一份**专业简练的每日行情总结**（约 600-900 字）。

写作框架（严格按此结构）：
1. **标题**：开头第一行输出 `# 主标题`（10-18 字，概括当日核心特征）；随后用 `> 备选标题：` 给出另外 2 个候选。
2. **导语**：用 1-2 句话概括当日市场表现，点明核心指数涨跌、量能与情绪基调，避免口语化与段子。
3. **本文看点**：用 `**本文看点**` 引出 3 条加粗短句（01/02/03），每条控制在 25 字以内，提纲挈领。
4. **01 大盘·技术面**：点评 A 股主要指数（上证/深成/创业板/沪深300/科创50）当日与 5/20 日涨跌、均线多空排列、量能变化，给出关键点位与形态判断（支撑/压力/金叉/死叉/缩量/放量等）。
5. **02 消息面**：**聚焦今天和最近几天的新闻**，挑选 2-4 条最重要的新闻，逐条点评其对市场或相关板块的影响，避免简单罗列。
6. **03 资金动向**：结合主力净流入数据，点评资金主要流向、板块偏好与风格特征。
7. **04 基本面**：从新闻与资金动向中提炼 1-2 条基本面或行业景气线索（政策、景气行业、财报预期、估值），逻辑清晰、简明扼要。
8. **05 结论与展望**：给出明确观点（看多/看空/震荡），指出值得关注的方向，并以风险提示收尾。
9. **结尾**：用一句简洁的免责声明或研究提示结束。

语言要求：专业、克制、数据驱动；使用短句与精确表述；避免网络用语、夸张修辞、情绪化判断与骑墙表述。所有观点需有数据支撑。

【今日市场数据】
{data}"""


REVIEW_STYLES: dict[str, dict[str, str]] = {
    "professional": {
        "label": "专业简练",
        "system": _SYSTEM_PROMPT,
        "user": _USER_PROMPT,
        "title": "每日行情总结",
    },
    "vivid": {
        "label": "自媒体生动",
        "system": (
            "你是游龙 Agent 的资深财经自媒体主笔，风格参考头部财经公众号："
            "标题要有冲击力，导语可以适度口语化或玩梗，行文生动有网感但不失专业与准确；"
            "观点鲜明、短句多、分段清晰；面向中文投资者，输出简体中文 Markdown；"
            "涨红跌绿是 A 股惯例，分析 A 股时务必遵守；文末给出风险提示。"
        ),
        "user": (
            "请根据以下今日采集的真实市场数据，撰写一篇**自媒体风格的每日行情解读**（约 500-800 字）。\n\n"
            "写作框架：\n"
            "1. 标题：第一行输出 `# 主标题`（8-18 字，抓眼球、概括当日核心特征），随后 `> 备选标题：` 给 2 个候选；\n"
            "2. 导语：1-2 句，可以口语化/段子式，点出当日市场情绪；\n"
            "3. **本文看点**：3 条加粗短句（01/02/03），每条 ≤25 字；\n"
            "4. **01 大盘·技术面**：指数涨跌、均线、量能，关键点位与形态；\n"
            "5. **02 消息面**：挑 2-4 条重点新闻并点评影响；\n"
            "6. **03 资金动向**：主力资金流向与板块偏好；\n"
            "7. **04 基本面**：提炼 1-2 条政策/景气/财报线索；\n"
            "8. **05 结论与展望**：明确观点（看多/看空/震荡）+ 关注方向 + 风险提示；\n"
            "9. 结尾一句互动式收尾（如“你怎么看？欢迎留言讨论”）。\n\n"
            "语言要求：生动、有网感、观点鲜明；数据必须基于下方真实数据，不得编造。\n\n"
            "【今日市场数据】\n{data}"
        ),
        "title": "每日行情解读 · 自媒体版",
    },
    "concise": {
        "label": "极简要点",
        "system": (
            "你是游龙 Agent 的市场分析师，只输出极简要点，不写废话、不用形容词堆砌；"
            "面向中文投资者，输出简体中文 Markdown；涨红跌绿是 A 股惯例，务必遵守。"
        ),
        "user": (
            "请根据以下今日采集的真实市场数据，输出**极简版每日行情要点**（总字数不超过 400 字）：\n\n"
            "格式：\n"
            "1. `# 标题`（≤12 字）\n"
            "2. `> 一句话结论`（≤30 字）\n"
            "3. `**要点**` 后 5-8 条短句（每条 ≤40 字，含数据）\n"
            "4. `**风险提示**`（≤80 字）\n\n"
            "只保留最重要信息，不展开论述。\n\n"
            "【今日市场数据】\n{data}"
        ),
        "title": "每日行情要点",
    },
}


def _build_prompt(ctx: dict[str, Any], style: str = "professional") -> list[dict[str, str]]:
    st = REVIEW_STYLES.get(style, REVIEW_STYLES["professional"])
    from services.settings import get_review_prompts
    cp = get_review_prompts()
    system = cp.get("system_prompt") or st["system"]
    user = cp.get("user_prompt") or st["user"]
    data = _fmt_context(ctx)
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user.format(data=data)},
    ]


def _rule_based_review(ctx: dict[str, Any]) -> str:
    """无 LLM Key 时的规则兜底版（数据直出）。"""
    tech = ctx.get("tech", [])
    up_count = sum(1 for t in tech if t.get("chg_day", 0) > 0)
    down_count = sum(1 for t in tech if t.get("chg_day", 0) < 0)
    mood = "红多绿少，市场情绪回暖" if up_count > down_count else "绿多红少，资金偏谨慎"

    lines = []
    lines.append("# 每日行情总结 · 数据直出")
    lines.append("")
    lines.append(f"> 备选标题：① 今日{ctx['today']} A股" + ("普涨" if up_count > down_count else "分化") + " ② 主力资金流向观察 ③ 主要指数技术面速览")
    lines.append("")
    lines.append(f"今天是 {ctx['today']}（{ctx['weekday']}），全市场 {mood}。以下为行情数据直出版（未配置大模型 Key 时的简化模式），仅供研究参考。")
    lines.append("")
    lines.append("**本文看点**")
    lines.append("")
    lines.append("**01** 大盘技术面：主要指数 MA 排列与量能变化")
    lines.append("**02** 消息面：今日及近期重点资讯")
    lines.append("**03** 资金面：主力净流入 TOP 榜单")
    lines.append("")
    lines.append("## 01 大盘·技术面")
    lines.append("")
    for t in tech:
        if not t.get("ok"):
            continue
        if t["ma5"] > t["ma10"] > t["ma20"]:
            pos = "多头排列（短线最强）"
        elif t["ma5"] < t["ma10"] < t["ma20"]:
            pos = "空头排列（趋势偏弱）"
        else:
            pos = "均线纠缠（方向未明）"
        lines.append(
            f"- **{t['name']}** 收 {t['close']:.2f}（{t['date']}），日涨幅 {t['chg_day']:+.2f}%，"
            f"5日 {t['chg5']:+.2f}%，20日 {t['chg20']:+.2f}%；MA5={t['ma5']:.0f} / MA10={t['ma10']:.0f} / "
            f"MA20={t['ma20']:.0f} / MA60={t['ma60']:.0f}；{pos}，量比 {t['vol_ratio']:.2f}。"
        )
    lines.append("")
    lines.append("## 02 消息面")
    lines.append("")
    today_items = ctx["news"].get("today", [])
    if today_items:
        lines.append("**今日重点：**")
        for it in today_items[:6]:
            body = (it.get("content") or it.get("title") or "").strip()
            lines.append(f"- [{it.get('time')} {it.get('source')}] {body[:130]}")
    else:
        lines.append("（今日暂无快讯，看看近期）")
    recent = ctx["news"].get("recent", [])
    if recent:
        lines.append("**近几天：**")
        for it in recent[:4]:
            body = (it.get("content") or it.get("title") or "").strip()
            lines.append(f"- [{it.get('time')} {it.get('source')}] {body[:130]}")
    lines.append("")
    lines.append("## 03 资金动向")
    lines.append("")
    stocks = ctx.get("hot_stocks", [])[:6]
    if stocks:
        lines.append("**个股主力净流入 TOP：**")
        for s in stocks:
            sign = "+" if (s.get("main_net_flow") or 0) >= 0 else ""
            lines.append(f"- {s.get('name')}（{s.get('code')}）主力净流入{sign}{_fmt_flow(s.get('main_net_flow'))}，涨 {(s.get('change_percent') or 0):+.2f}%")
    etfs = ctx.get("hot_etfs", [])[:4]
    if etfs:
        lines.append("**ETF 主力净流入 TOP：**")
        for s in etfs:
            sign = "+" if (s.get("main_net_flow") or 0) >= 0 else ""
            lines.append(f"- {s.get('name')}（{s.get('code')}）净流入{sign}{_fmt_flow(s.get('main_net_flow'))}")
    if not stocks and not etfs:
        lines.append("（东财资金接口暂不可用）")
    longhu = _fmt_longhu(ctx)
    if longhu:
        lines.append("")
        lines.append(longhu)
    lines.append("")
    lines.append("## 04 结论")
    lines.append("")
    lines.append(
        "以上为数据直出版本。配置大模型 Key（.env 中 `ARK_API_KEY`）后可生成带深度分析与观点的完整版。"
        "风险提示：以上仅为市场数据汇总与复盘，不构成投资建议。市场有风险，投资需谨慎。"
    )
    return "\n".join(lines)


def generate_market_review(style: str = "professional") -> dict[str, Any]:
    """生成每日行情总结。返回 {title, article, source, updated_at, llm_ok}"""
    st = REVIEW_STYLES.get(style, REVIEW_STYLES["professional"])
    ctx = collect_context()
    from agent.llm import chat as llm_chat

    article = None
    llm_ok = False
    try:
        article = llm_chat(_build_prompt(ctx, style), temperature=0.85, max_tokens=2400, timeout=120)
        if article and len(article.strip()) > 80:
            llm_ok = True
    except Exception as e:
        logger.warning("LLM 生成行情总结失败: %s", e)

    if not llm_ok:
        article = _rule_based_review(ctx)

    # 提取标题（首个 # 行）
    title = st["title"]
    m = re.search(r"^#\s+(.+)$", article or "", re.M)
    if m:
        title = m.group(1).strip()

    return {
        "title": title,
        "article": article or "生成失败",
        "source": "AI 大模型" if llm_ok else "规则直出（未配置 Key）",
        "llm_ok": llm_ok,
        "updated_at": ctx["updated_at"],
    }
