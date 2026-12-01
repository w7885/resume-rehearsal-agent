"""One focused question plus optional, non-presupposing answer guidance."""
import re

from app.agent.memory import supported_experience_slots, terse_answer

MAX_QUESTION_LENGTH = 120
_SLOT_ORDER = ("responsibility", "action", "effect", "context", "evidence", "tech")

_SLOT_LABELS = {
    'responsibility': '职责',
    'action': '具体做法',
    'effect': '实际变化',
    'context': '背景',
    'evidence': '核对材料',
    'tech': '方法或工具',
}


def requirement_question(quote, slot):
    return (f'岗位要求里提到「{quote}」，你有相关的{_SLOT_LABELS[slot]}经历吗？'
            '说一件最接近的就好，没有也可以。')

_GUIDES = {
    "responsibility": (
        "挑一项你实际参与过的工作说起；没参与的不用补充。",
        "说一件你亲手做过的就好；没参与的可以直接说没参与。",
    ),
    "action": (
        "可按“遇到的情况→采取的做法”讲，先说最熟悉的一件。",
        "挑一件具体的事说：说明当时遇到的情况和你的处理方式；说最熟的那件就行。",
    ),
    "context": (
        "可说原来的做法或最麻烦的一步，选一个就好。",
        "说一个之前最头疼的环节，或原来做法不方便的地方就够。",
    ),
    "effect": (
        "可从操作步骤、查找方式或实际反馈中选一项；没有观察到也可以说没有。",
        "说一项能看见的变化就行，比如少一步、来去更快或收到反馈；没变化照实说。",
    ),
    "evidence": (
        "可说文档、记录或作品等任一项；没有也可以。",
        "有文档、记录或作品等任一项就说一项，没有也没关系。",
    ),
    "tech": (
        "先说最关键的一种，没用过的不用补充。",
        "挑一个你实际用上的工具或方法说，没用过的不必提。",
    ),
}

_EFFECT_FOLLOWUP = "除了使用情况，实际带来了什么变化？"
_EFFECT_FOLLOWUP_GUIDES = (
    "可说少做的一步或一条实际反馈；没有就说没有。",
    "举一个具体变化，比如少做一步或收到一条反馈；没有就照实说。",
)
_EFFECT_DETAIL = ("收到反馈后，你具体改了什么？"
                  "比如改了哪一步或删掉了什么；没有改动也可以照实说。")
_TECH_DETAIL_GUIDE = "说清它对应哪项工作或环节，不用展开细节。"

_GAP_TEMPLATES = {
    ("responsibility", "SCOPE"): "这段里你本人具体负责哪一部分？说清范围就行。",
    ("responsibility", "SCALE"): "这部分大概涉及多大范围，比如多少人参与？",
    ("action", "METHOD"): "你具体是怎么做的？说一下步骤或用的方法。",
    ("action", "STEP"): "你具体是怎么做的？说一下步骤或用的方法。",
    ("action", "OBJECT"): "当时处理的具体是什么内容？",
    ("action", "QUANTITY"): "这个环节大概涉及多少量？",
    ("effect", "BASELINE"): "这个变化是和之前什么情况相比得出的？",
    ("effect", "DELTA"): "具体变化到什么程度？",
    ("effect", "OBSERVABLE"): "有没有能观察到的变化，比如数量或反馈？",
    ("context", "PROBLEM"): "这件事是为了解决什么问题或完成什么目标？",
    ("evidence", "MATERIAL"): "这个结论有材料能对上吗，比如问卷、记录或报告？",
    ("evidence", "OBJECT"): "这个结论对应的具体对象或数量是什么？",
    ("tech", "TOOL"): "你用的具体是什么工具或方法？",
    ("result", "DELIVERY"): "最后交付到了哪一步，是完成、提交还是已经上线？",
    ("result", "OBJECT"): "最后交付的具体是什么？",
}


def gap_template(slot, element):
    return _GAP_TEMPLATES.get((slot, element))


def question_candidates(doc, *, overlay=None, source_texts=None, source_kinds=None):
    """Ordered (text, slot) fallbacks; callers try them until the guard passes."""
    from app.agent.guard import MAX_SLOT_FOLLOWUPS
    from app.agent.memory import (
        effect_state, followup_count, judge_fact, slot_covered, slot_gaps,
        slot_only_thin,
    )

    candidates = []
    slot = detail_slot(doc)
    if slot:
        candidates.append((detail_question(doc, slot), slot))

    effect = effect_state(doc)
    thin_effect = any(
        f.slot == "effect" and f.status == "active" and judge_fact(doc, f).verdict == "thin"
        for f in doc.facts
    )
    if effect == "followup":
        gaps = slot_gaps(doc, "effect", overlay=overlay) if thin_effect else []
        if gaps and gap_template("effect", gaps[0]):
            candidates.append((gap_template("effect", gaps[0]), "effect"))
        candidates.append((guided_question(
            doc, "effect", effect_followup=True,
            variant=next_guide_variant(doc, "effect")), "effect"))

    answered_slots = {
        q.slot for q in doc.questions if q.outcome in {"answered", "declined"}
    }
    for slot in _SLOT_ORDER:
        if slot in doc.declined:
            continue
        if slot == "effect":
            if effect in {"absent", "confirmed"}:
                continue
            if effect == "followup":
                continue  # 已经放在最前面
            gaps = slot_gaps(doc, "effect", overlay=overlay) if thin_effect else []
            if gaps and gap_template("effect", gaps[0]):
                candidates.append((gap_template("effect", gaps[0]), "effect"))
            else:
                candidates.append((guided_question(
                    doc, "effect", variant=next_guide_variant(doc, "effect")), "effect"))
            continue
        if slot_covered(doc, slot, overlay=overlay,
                        source_texts=source_texts, source_kinds=source_kinds):
            continue
        if slot in {"responsibility", "action"}:
            if followup_count(doc, slot) >= MAX_SLOT_FOLLOWUPS:
                continue
            thin_only = slot_only_thin(doc, slot, overlay)
            if slot in answered_slots and not thin_only:
                continue
            if thin_only:
                gaps = slot_gaps(doc, slot, overlay=overlay)
                if gaps and gap_template(slot, gaps[0]):
                    candidates.append((gap_template(slot, gaps[0]), slot))
                    continue
        elif slot in answered_slots:
            continue
        candidates.append((guided_question(
            doc, slot, variant=next_guide_variant(doc, slot)), slot))
    return candidates


def _last_settled(doc):
    return next((q for q in reversed(doc.questions)
                 if q.outcome in {"answered", "declined"}), None)


def detail_slot(doc):
    """短回答后只补问一次更具体的维度；原简历已写明的动作不再追问。"""
    last = _last_settled(doc)
    if last is None or last.outcome != "answered":
        return None
    if last.slot == "responsibility":
        # 职责回答放宽到 30 字：概括性的职责仍值得问一次技术/方法。
        if not last.answer_quote or len(last.answer_quote.strip()) > 30:
            return None
        if any(q.slot in ("tech", "action", "details")
               and q.outcome in {"answered", "declined"} for q in doc.questions):
            return None
        if any(f.slot in {"tech", "action"} and f.status == "active"
               and f.origin == "answer" for f in doc.facts):
            return None
        return "tech"
    if last.slot == "tech" and terse_answer(last):
        if any(q.slot == "action" and q.outcome in {"answered", "declined"}
               for q in doc.questions):
            return None
        if "action" in supported_experience_slots(doc):
            return None
        return "action"
    return None


def needs_detail(doc):
    return detail_slot(doc) is not None


def _tech_name(text):
    value = re.sub(r'^(?:我)?(?:使用|用了|用|采用|通过|借助|基于)\s*',
                   '', (text or '').strip())
    return value.strip('，。；; ')


def detail_question(doc, slot):
    last = _last_settled(doc)
    if slot == "action" and last is not None:
        tech = _tech_name(last.answer_quote)
        if tech:
            text = f'你实际用{tech}做了哪一步？' + _TECH_DETAIL_GUIDE
            if len(text) <= MAX_QUESTION_LENGTH:
                return text
    return guided_question(doc, slot, variant=next_guide_variant(doc, slot))


def needs_effect_detail(doc):
    """反馈类短答缺具体变化时，再问一次“改了什么”。"""
    settled = [q for q in doc.questions if q.slot == "effect"
               and q.outcome in {"answered", "declined"}]
    if not settled or len(settled) > 2:
        return False
    last = settled[-1]
    return terse_answer(last) and "反馈" in (last.answer_quote or "")


def next_guide_variant(doc, slot):
    asked = sum(1 for question in doc.questions if question.slot == slot)
    return (_SLOT_ORDER.index(slot) + asked) % 2


def _anchor(doc):
    for line in doc.raw_text.splitlines():
        if re.search(r'负责|承担|开发|搭建|实现|组织|担任|编写', line) and re.search(r'[:：]', line):
            label = re.split(r'[:：]', line, maxsplit=1)[0].strip(' ▸▹►•●▪◆◇#*')
            if label and len(label) <= 28 and label not in {'项目经历', '工作经历', '实习经历', '校园经历'}:
                return f'「{label}」'
    text = doc.raw_text + '\n' + '\n'.join(f.statement for f in doc.facts if f.status == 'active')
    for word in ('姓名模糊查询', '模糊查询', '接口测试', '文章发布', '学生信息', '个人博客', '反馈整理'):
        if word in text:
            return word
    title = re.split(r'[\t\n]', doc.title.strip())[0].strip()
    if title and len(title) <= 28 and re.search(r'项目|系统|平台|网站|活动|建模|实验|研究|课题', title):
        return f'「{title}」'
    return '这段经历'


def guided_question(doc, slot, *, effect_followup=False, variant=0):
    anchor = _anchor(doc)
    if effect_followup:
        return _EFFECT_FOLLOWUP + _EFFECT_FOLLOWUP_GUIDES[variant % 2]
    core = {
        'responsibility': f'关于{anchor}，你本人负责哪部分？',
        'action': f'在{anchor}中，你亲手处理了哪个小任务？',
        'context': f'做{anchor}之前，最想解决哪个具体问题？',
        'effect': '这段经历做完或交付后，带来了哪些实际变化？',
        'evidence': f'关于{anchor}，你保留了什么可供核对的材料？',
        'tech': f'完成{anchor}时，你实际用到了什么工具或方法？',
    }[slot]
    return core + _GUIDES[slot][variant % 2]


def with_answer_guidance(text, doc, slot):
    if doc.kind not in {'project', 'work'}:
        from app.agent.section_policy import question
        if slot not in {'details', 'strength', 'preference', 'context', 'evidence'}:
            return text
        if any(word in text for word in ('可从', '可以从', '可按', '例如', '比如', '先说', '可选', '可先', '选一项', '没有也可以')):
            return text
        guide = question(doc)[0].split('？', 1)[1]
        return text + guide if len(text + guide) <= MAX_QUESTION_LENGTH else text
    if slot not in {'responsibility', 'action', 'context', 'effect', 'tech', 'evidence'}:
        return text
    if any(word in text for word in ('可从', '可以从', '可按', '例如', '比如', '先说', '选一项', '没有也可以')):
        return text
    variant = next_guide_variant(doc, slot)
    expanded = text + _GUIDES[slot][variant]
    return expanded if len(expanded) <= MAX_QUESTION_LENGTH else text
