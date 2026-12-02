"""Deterministic thickness judgment for interview facts.

Ceiling: string and word-list heuristics, no semantic parsing. A thick
statement judged thin costs one extra bounded question; a thin statement
judged thick keeps the current behavior. The phase-two band review is the
only path that can downgrade a judgment, and only band -> thin.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

Verdict = Literal["thin", "thick", "band"]
Source = Literal["fact", "quote", "none"]
Element = str

_ELEMENT_ORDER = {
    "responsibility": ("SCOPE", "SCALE"),
    "action": ("METHOD", "STEP", "OBJECT", "QUANTITY"),
    "effect": ("BASELINE", "DELTA", "OBSERVABLE"),
    "context": ("PROBLEM",),
    "evidence": ("MATERIAL", "OBJECT"),
    "tech": ("TOOL",),
    "result": ("DELIVERY", "OBJECT"),
}

_GENERIC = (
    "负责", "参与", "协助", "跟进", "配合", "处理", "相关", "一些", "部分", "其他",
    "工作", "事情", "工具", "软件", "系统", "方法", "技术", "平台", "框架", "流程",
    "项目", "等",
)
_VAGUE = (
    "整体", "相关", "部分", "一些", "其他", "协调", "协助", "配合", "跟进", "工作",
    "内容", "一下", "方式", "之类", "进行", "方面", "各种", "若干", "基本", "大概",
)

_OWNERSHIP = re.compile(r"(?:我(?:本人)?|本人|独立|亲自|主导|负责|牵头|带领|担任|组织|主持)")
_SCOPE_WORD = re.compile(r"(?:全部|整个|全过程|端到端|全量)")
_METHOD = re.compile(r"(?:通过|使用|用了|采用|基于|借助|按照|依据|靠|用)")
_STEP = re.compile(r"(?:先|然后|最后|分[一二三四五六七八九十百两\d]+步)")
_PROBLEM = re.compile(
    r"(?:因为|由于|为了|面对|针对|需求|问题|目标|背景"
    r"|为[^，。；]{0,8}(?:解决|设计|完成|处理))"
)
_MATERIAL = re.compile(r"(?:问卷|记录|报告|名单|统计|截图|文档|实验|调查)")
_DELIVERY = re.compile(r"(?:交付|上线|验收|通过|发布|提交|运行|采用)")
_BASELINE = re.compile(
    r"(?:[从由][^，。；]{1,16}?(?:到|至|变为|改成|做到)"
    r"|相比|对比|同比|环比|基线|改造前|原来)"
)
_FEEDBACK = re.compile(r"(?:反馈|反映|表示|提到|说)([^，。；]{0,20})")
_NUMBER = re.compile(
    r"\d+(?:\.\d+)?\s*"
    r"(?:%|％|倍|成|个|项|条|次|份|人|位|名|步|天|小时|分钟|秒|万|千|百|元|篇|页|台|年|月)?"
)
_CN_QUANTITY = re.compile(
    r"[一二三四五六七八九十百千万两]+"
    r"(?:个|项|条|次|份|人|位|名|步|天|页|年|分钟|小时|秒|倍|成|万|千)"
)
_PUNCT = re.compile(r"[\s，。；：、,.!?！？\"'“”‘’（）()]")


@dataclass
class Judgment:
    verdict: Verdict
    missing: set[Element] = field(default_factory=set)
    anchors: list[tuple[Element, str, Source]] = field(default_factory=list)
    source: Source = "none"


def elements_for(slot: str) -> tuple[Element, ...]:
    return _ELEMENT_ORDER.get(slot, ())


def _clean(text: str) -> str:
    return _PUNCT.sub("", text or "")


def _strip(text: str, words) -> str:
    for word in words:
        text = text.replace(word, "")
    return _clean(text)


def _quantity(text: str):
    return _NUMBER.search(text) or _CN_QUANTITY.search(text)


def _tail_verdict(tail: str) -> Verdict:
    if len(_strip(tail, _GENERIC)) < 2:
        return "thin"
    if len(_strip(tail, _GENERIC + _VAGUE)) < 2:
        return "band"
    return "thick"


def _analyze_ownership(text: str, slot: str) -> tuple[Verdict, set[Element], list[tuple[Element, str]]]:
    elements = elements_for(slot)
    anchors: list[tuple[Element, str]] = []
    if slot == "responsibility":
        matches = list(_OWNERSHIP.finditer(text))
        verdict = _tail_verdict(text[matches[-1].end():]) if matches else "thin"
        if verdict == "thick":
            anchors.append(("SCOPE", text[matches[-1].end():].strip("，。； ")))
        scope = _SCOPE_WORD.search(text)
        if scope is not None and _tail_verdict(text[scope.end():]) != "thin":
            verdict = "thick"
            anchors.append(("SCOPE", text[scope.end():].strip("，。； ")))
        number = _quantity(text)
        if number is not None:
            verdict = "thick"
            anchors.append(("SCALE", number.group()))
    else:
        method = list(_METHOD.finditer(text))
        verdict = _tail_verdict(text[method[-1].end():]) if method else "thin"
        if verdict == "thick":
            anchors.append(("METHOD", text[method[-1].end():].strip("，。； ")))
        step = _STEP.search(text)
        if step is not None:
            verdict = "thick"
            anchors.append(("STEP", step.group()))
        number = _quantity(text)
        if number is not None:
            verdict = "thick"
            anchors.append(("QUANTITY", number.group()))
    if verdict != "thick":
        anchors = []
    missing = set(elements) if verdict == "thin" else set(elements) - {e for e, _ in anchors}
    return verdict, missing, anchors


def _analyze_effect(text: str) -> tuple[Verdict, set[Element], list[tuple[Element, str]]]:
    elements = elements_for("effect")
    baseline = _BASELINE.search(text)
    feedback = _FEEDBACK.search(text)
    observable = feedback is not None and len(_strip(feedback.group(1), _VAGUE)) >= 2
    number = _quantity(text)
    if not ((baseline is not None and number is not None) or observable):
        return "thin", set(elements), []
    anchors: list[tuple[Element, str]] = []
    if baseline is not None:
        anchors.append(("BASELINE", baseline.group()))
    if number is not None:
        anchors.append(("DELTA", number.group()))
    if observable:
        anchors.append(("OBSERVABLE", feedback.group().strip()))
    missing = set(elements) - {element for element, _ in anchors}
    return "thick", missing, anchors


def _analyze_other(text: str, slot: str) -> tuple[Verdict, set[Element], list[tuple[Element, str]]]:
    elements = elements_for(slot)
    anchors: list[tuple[Element, str]] = []
    if slot == "context":
        match = _PROBLEM.search(text)
        thick = match is not None and len(_strip(text[match.end():], _GENERIC)) >= 2
        if thick:
            anchors.append(("PROBLEM", match.group()))
    elif slot == "evidence":
        match = _MATERIAL.search(text)
        rest = _strip(text.replace(match.group(), "", 1), _GENERIC) if match else ""
        thick = match is not None and (_quantity(text) is not None or len(rest) >= 2)
        if thick:
            anchors.append(("MATERIAL", match.group()))
    elif slot == "tech":
        thick = len(_strip(text, _GENERIC)) >= 4
        if thick:
            anchors.append(("TOOL", text.strip()))
    else:  # result
        matches = list(_DELIVERY.finditer(text))
        thick = bool(matches) and len(_strip(text[matches[-1].end():], _GENERIC)) >= 2
        if thick:
            anchors.append(("DELIVERY", matches[-1].group()))
    verdict = "thick" if thick else "thin"
    missing = set(elements) if not thick else set(elements) - {e for e, _ in anchors}
    return verdict, missing, anchors


def _analyze(statement: str, slot: str) -> tuple[Verdict, set[Element], list[tuple[Element, str]]]:
    text = _clean(statement)
    if slot in ("details", "strength", "preference", "confirm"):
        return "thick", set(), []
    if not text:
        return "thin", set(elements_for(slot)), []
    if slot in ("responsibility", "action"):
        return _analyze_ownership(text, slot)
    if slot == "effect":
        return _analyze_effect(text)
    if slot in _ELEMENT_ORDER:
        return _analyze_other(text, slot)
    return "thick", set(), []


def judge(statement: str, slot: str, quotes: list[str] | None = None) -> Judgment:
    items = [("fact", statement or "")]
    items += [("quote", quote) for quote in (quotes or []) if (quote or "").strip()]
    analyzed = [(source, _analyze(text, slot)) for source, text in items]
    missing: set[Element] = set()
    for _, (_, gaps, _) in analyzed:
        missing |= gaps
    fact_verdict, _, fact_anchors = analyzed[0][1]
    if fact_verdict == "thick":
        return Judgment("thick", missing,
                        [(e, s, "fact") for e, s in fact_anchors], "fact")
    for source, (verdict, _, anchors) in analyzed[1:]:
        if verdict == "thick":
            return Judgment("thick", missing,
                            [(e, s, source) for e, s in anchors], "quote")
    if any(verdict == "band" for _, (verdict, _, _) in analyzed):
        return Judgment("band", missing, [], "none")
    return Judgment("thin", missing, [], "none")


def effective(judgment: Judgment, fact_id: str, overlay: dict[str, str] | None = None) -> Verdict:
    if judgment.verdict == "thin":
        return "thin"
    if judgment.verdict == "band":
        return "thin" if (overlay or {}).get(fact_id) == "thin" else "thick"
    return "thick"


def _review_prompt(items: list[dict]) -> str:
    from app.agent.prompts import build_thickness_review_prompt
    lines = [build_thickness_review_prompt(), "", "## 待复核"]
    for item in items:
        lines.append(f"fact_id={item['fact_id']} slot={item['slot']} "
                     f"statement={item['statement']}")
        for quote in item.get("quotes") or []:
            lines.append(f"<quote>{quote}</quote>")
    return "\n".join(lines)


async def review_band(items: list[dict], llm_call) -> dict[str, str]:
    """One-way review: every submitted band fact gets thin or thick.

    A thick verdict survives only with a span found verbatim in the fact or its
    quotes. Malformed payloads fail closed to thin; transport errors propagate
    so the caller can warn and cache the fallback.
    """
    if not items:
        return {}
    completion = await llm_call(
        system=_review_prompt(items), user="", run_id="thickness-review",
        max_tokens=600,
    )
    data = getattr(completion, "data", completion)
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return {item["fact_id"]: "thin" for item in items}
    by_id = {item["fact_id"]: item for item in items}
    overlay: dict[str, str] = {}
    for row in results:
        if not isinstance(row, dict):
            continue
        fact_id = row.get("fact_id")
        item = by_id.get(fact_id)
        if item is None:
            continue
        span = row.get("span")
        corpus = item.get("statement", "") + "\n" + "\n".join(item.get("quotes") or [])
        verified = (row.get("verdict") == "thick"
                    and isinstance(span, str) and span.strip() and span in corpus)
        overlay[fact_id] = "thick" if verified else "thin"
    for item in items:
        overlay.setdefault(item["fact_id"], "thin")
    return overlay
