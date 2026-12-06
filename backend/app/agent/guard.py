from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.agent.memory import (
    ExperienceDoc,
    effect_state,
    followup_count,
    judge_fact,
    question_fingerprint,
    question_similarity,
    requirement_reopen_allowed,
    slot_covered,
    slot_only_thin,
    supported_experience_slots,
)
from app.agent.ports import SessionContext
from app.agent.schemas import (
    AskStep,
    FinishStep,
    ProposeChangeArgs,
    StepDecision,
    ToolStep,
)
from app.agent.tools import TOOL_SPECS, parse_args
from app.agent.questions import MAX_QUESTION_LENGTH, needs_detail
from app.agent.section_policy import EXPERIENCE_KINDS
from app.agent.claim_text import claim_comparison_text

MAX_STEPS = 8
MAX_ROUNDS = 6
MAX_SLOT_FOLLOWUPS = 2
EFFECT_EXHAUSTED_TEXT = "效果已经问过两次，请基于职责、动作和方法照实改写。"
_EFFECT_CLAIMS = (
    "提升", "提高", "降低", "减少", "节省", "加快", "缩短",
    "改善", "避免", "替代", "方便", "效率",
)

_QUESTION_WORDS = re.compile(
    r"(什么|怎么|怎样|如何|为什么|哪|谁|多少|几点|几个|是否|有没有|能不能)"
)
_CONJUNCTIONS = ("并且", "以及", "同时", "还有", "而且")
_LEADING = ("是不是", "对吧", "你应该", "肯定是", "一定是", "难道")
_PRIVACY = (
    "身份证",
    "银行卡",
    "住址",
    "家庭地址",
    "薪资",
    "工资",
    "密码",
    "账号",
    "家庭成员",
    "照片",
    "手机号",
)
_JUDGMENTAL = ("太差", "很差", "不行", "你怎么连", "写得不好", "糟糕", "垃圾")
_UNANSWERABLE = ("DAU", "日活", "代码行数", "后台数据", "数据库密码", "内部数据")
_ROLE_WORDS = ("负责人", "主管", "主导", "架构师", "leader", "牵头", "经理")
_NUMBER = re.compile(r"\d+(?:\.\d+)?%?")
_CN_NUMBER = re.compile(r"[一二三四五六七八九十百千万两]+(?=[个项条次人页年月天%])")
_QUANTIFIER_TAILS = ("个", "项", "条", "页", "步", "次", "人")
# 只有经历维度能引用岗位要求引导；评价/信息段没有"经历"可对照。
_EVIDENCE_SLOTS = frozenset({'responsibility', 'action', 'effect', 'context', 'evidence', 'tech'})


def _cn_numbers(text: str):
    # 中文数量声明；"一项/一条/一步"是量词，"第一项"是序数，都不算数量。
    for match in _CN_NUMBER.finditer(text):
        token = match.group()
        tail = text[match.end() : match.end() + 1]
        prefix = text[match.start() - 1 : match.start()]
        if token == "一" and (tail in _QUANTIFIER_TAILS or prefix == "第"):
            continue
        yield token


_PROPER_NOUN = re.compile(r"[A-Za-z][A-Za-z0-9+.#-]{2,}")


# These checks cover identifiable credential/level claims, not arbitrary truth.
_CLAUSE = re.compile(r"[\n，,。；;！？!?]+")
_UNASSERTED = re.compile(
    r"如果|假如|假设|假定|是否|能否|可否|计划|打算|希望|想写|想要|备考|正在准备|"
    r"尚未|尚无|暂无|并未|并非|不是|没有|不具备|不具有|不持有|不拥有|不掌握|不了解|不熟|不精通|不擅长|谈不上|(?:^|\s)无|"
    r"不(?:太|很|算|怎么)(?:掌握|了解|熟悉|熟练|精通|擅长)|"
    r"未(?:取得|获得|通过|具备|具有|持有|拥有|掌握|了解|熟练|精通|熟悉)|"
    r"没(?:有|拿到|获得|取得|通过|掌握|了解|熟悉)"
)
_CREDENTIAL = re.compile(r"[A-Za-z0-9+#.\-\u4e00-\u9fff ]{1,40}?(?:资格证书|资格证|证书|驾驶证)")
_CREDENTIAL_PREFIX = re.compile(r".*(?:已取得|取得|已获得|获得|持有|拥有|通过|考取|拿到|包括|以及|和|及)")
_LEVEL = re.compile(r"熟练掌握|熟练使用|熟练运用|熟练|精通|熟悉|擅长|了解|掌握")
_SECTION_CLAIMS = ('本科', '专科', '硕士', '博士', '专家', '资深', '卓越', '极强',
                   '领导能力强', '沟通能力强', '学习能力强', '组织能力强')


def _asserted_clauses(text: str) -> list[str]:
    # A question/hypothesis cannot prove a credential, even if quoted exactly.
    text = claim_comparison_text(text)
    return [part.strip() for part in re.findall(r'[^\n，,。；;！？!?]+[！？!?]?', text)
            if part.strip() and not part.endswith(('?', '？', '吗', '么')) and not _UNASSERTED.search(part)]


def _claim_normalize(text: str) -> str:
    value = re.sub(r"\s+", "", text).lower()
    return re.sub(r"熟练(?:掌握|使用|运用)", "熟练", value)


def _credential_claims(clause: str):
    for match in _CREDENTIAL.finditer(clause):
        name = _CREDENTIAL_PREFIX.sub('', match.group()).strip()
        if name:
            yield name


def _level_claims(clause: str):
    levels = list(_LEVEL.finditer(clause))
    for index, match in enumerate(levels):
        end = levels[index + 1].start() if index + 1 < len(levels) else len(clause)
        subject = clause[match.end():end]
        subject = re.split(r"并且|并|同时|用于|完成|实现|负责", subject, maxsplit=1)[0]
        # A bullet starts a separate statement, never part of a skill name.
        subject = re.split(r'[▸▹►•●▪◆◇]', subject, maxsplit=1)[0]
        # Remove only an exact, generic list label after a technical name.
        # Docker集群部署 / Docker安全 are distinct; no prefix/fuzzy matching.
        subject = re.sub(r'(?<=[A-Za-z0-9+#.])\s*(?:等)?(?:开发|应用)?'
                         r'(?:框架|工具|技术栈)(?:和工具)?\s*$', '', subject)
        # Only distribute one explicit level across its own list. A following
        # “了解SQL” never inherits the preceding “熟练Python”.
        for skill in re.split(r"、|以及|和|与|及|/|\band\b", subject):
            skill = skill.strip(' ：:，,。；;.!！?？')
            if skill:
                yield match.group() + skill


def _skill_key(claim: str) -> str:
    level = _LEVEL.match(claim)
    return _claim_normalize(claim[level.end():]) if level else ''


def _skill_restrictions(args: ProposeChangeArgs, state: GuardState) -> dict[str, set[str]]:
    """Explicit personal corrections constrain the named skill, never all skills.

    No new positive facts come from this path. If two active corrections
    disagree, their intersection fails closed rather than selecting by order.
    """
    restrictions = {}
    # Only these four levels have an unambiguous weaker/stronger relation.
    # “掌握” and “擅长” remain exact claims rather than guessed equivalents.
    order = {'了解': 0, '熟悉': 1, '熟练': 2, '精通': 3}
    existing = {_claim_normalize(claim) for part in _personal_change_evidence_parts(args, state)
                for clause in _asserted_clauses(part) for claim in _level_claims(clause)}
    quotes = {ref.quote for ref in args.source_refs if state.source_kinds.get(ref.source_id) == 'supplement'}
    quotes.update(text for sid, text in state.source_texts.items()
                  if state.source_kinds.get(sid) == 'supplement')
    for text in quotes:
        normalized = claim_comparison_text(text)
        clauses = re.findall(r'[^\n，,。；;！？!?]+[！？!?]?', normalized)
        constrained = set()
        denied = {}
        for clause in clauses:
            if re.search(r'如果|假如|假设|计划|打算|希望|想写|是否|[?？]|吗$', clause.strip()):
                continue
            if (re.search(r'(?:不(?:是|太|很|算|怎么)?|未|没(?:有)?)\s*(?:' + _LEVEL.pattern + ')', clause)
                    or re.search(r'(?:只|仅)(?:是)?\s*(?:' + _LEVEL.pattern + ')', clause)
                    or re.search(r'更正|纠正', normalized)):
                for claim in _level_claims(clause):
                    skill = _skill_key(claim)
                    constrained.add(skill)
                    level = _LEVEL.match(claim).group()
                    if re.search(r'(?:不(?:是|太|很|算|怎么)?|未|没(?:有)?)\s*' + re.escape(level), clause):
                        denied.setdefault(skill, set()).add(_claim_normalize(level))
        affirmative = {_claim_normalize(claim) for part in _asserted_clauses(text)
                       for claim in _level_claims(part)}
        for skill in constrained:
            allowed = {claim for claim in affirmative if _skill_key(claim) == skill}
            # “不精通Docker” does not retract an existing “熟悉Docker”.
            # An explicit replacement such as “只了解” still limits the skill.
            if not allowed and denied.get(skill) and all(level in order for level in denied[skill]):
                for claim in existing:
                    level = _claim_normalize(_LEVEL.match(claim).group())
                    if (_skill_key(claim) == skill and level in order
                            and all(order[level] < order[denied_level] for denied_level in denied[skill])):
                        allowed.add(claim)
            allowed.update(_claim_normalize(_LEVEL.sub('了解', claim, count=1)) for claim in list(allowed))
            if skill in restrictions:
                restrictions[skill].intersection_update(allowed)
            else:
                restrictions[skill] = allowed
    return restrictions


def _claim_violation(args: ProposeChangeArgs, state: GuardState) -> Violation | None:
    evidence = _personal_change_evidence(args, state)
    evidence_clauses = [clause for part in _personal_change_evidence_parts(args, state)
                        for clause in _asserted_clauses(part)]
    known = [_claim_normalize(part) for part in evidence_clauses]
    known_levels = {_claim_normalize(claim) for part in evidence_clauses for claim in _level_claims(part)}
    # A weaker “了解” may retain an already supported skill. It still cannot
    # introduce a different skill, and stronger levels are not interchangeable.
    known_levels.update(_claim_normalize(_LEVEL.sub('了解', claim, count=1))
                        for part in evidence_clauses for claim in _level_claims(part))
    restrictions = _skill_restrictions(args, state)
    for clause in _asserted_clauses(args.after):
        for claim in _level_claims(clause):
            if _skill_key(claim) in restrictions and _claim_normalize(claim) not in restrictions[_skill_key(claim)]:
                return Violation('unsupported_section_claim',
                                 f'表述“{claim}”与用户对该技能的明确更正不一致，不能沿用旧等级。', True)
            if _claim_normalize(claim) not in known_levels:
                return Violation('unsupported_section_claim',
                                 f'新增表述“{claim}”缺少该技能对应等级的个人原文依据。', True)
        claims = [*_credential_claims(clause)]
        claims.extend(word for word in _SECTION_CLAIMS if word in clause)
        for claim in claims:
            if not any(_claim_normalize(claim) in part for part in known):
                return Violation('unsupported_section_claim',
                                 f'新增表述“{claim}”缺少肯定的个人原文依据，不能新增资质或升级能力等级。', True)
    # Contact facts require the same protection wherever the model puts them.
    for pattern in (r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', r'(?<!\d)1[3-9](?:[ -]?\d){9}(?!\d)'):
        normalize = lambda value: re.sub(r'[ -]', '', value).lower()
        known_contacts = {normalize(value) for value in re.findall(pattern, evidence)}
        if any(normalize(value) not in known_contacts for value in re.findall(pattern, args.after)):
            return Violation('profile_identity_changed', '新联系方式须引用用户明确提供的个人原句。', True)
    return None


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    retryable: bool = True


@dataclass
class GuardResult:
    violation: Violation | None = None
    gaps: list[str] = field(default_factory=list)


@dataclass
class GuardState:
    session: SessionContext
    focus_doc: ExperienceDoc | None = None
    step_count: int = 0
    anchor_text: str = ""
    other_titles: list[str] | None = None
    source_texts: dict[str, str] = field(default_factory=dict)
    source_kinds: dict[str, str] = field(default_factory=dict)
    focus_block_markdown: str = ""
    state_revision_changed: bool = False
    recent_calls: list[str] = field(default_factory=list)
    direct_rewrite: bool = False
    thin_review: dict[str, str] = field(default_factory=dict)


def call_signature(tool: str, args: dict) -> str:
    return f"{tool}:{json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)}"


def _evidence_text(state: GuardState) -> str:
    parts = [state.anchor_text]
    if state.focus_doc is not None:
        parts.extend(f.statement for f in state.focus_doc.facts if f.status == "active")
        parts.extend([state.focus_doc.role or "", state.focus_doc.period or ""])
    parts.extend(state.source_texts.values())
    parts.extend(state.session.session.jd_keywords)
    return "\n".join(parts)


def _personal_change_evidence(args: ProposeChangeArgs, state: GuardState) -> str:
    """Keep original draft facts, but require personal quotes for additions.

    JD describes requirements, raw chat may be a question or hypothetical, and
    model-maintained memory is not itself a new primary source.
    """
    return '\n'.join(_personal_change_evidence_parts(args, state))


def _personal_change_evidence_parts(args: ProposeChangeArgs, state: GuardState) -> list[str]:
    original = state.focus_block_markdown or (state.focus_doc.raw_text if state.focus_doc else '')
    quotes = [ref.quote for ref in args.source_refs if state.source_kinds.get(ref.source_id) in {'resume', 'supplement'}]
    return [original, *quotes]


def _no_information(before: str, after: str) -> bool:
    """改写只在“本人/负责/参与”等空壳词上有差异时，视为没有新增信息。"""
    def normalize(value: str) -> str:
        text = re.sub(r'[\s，。；：！？、,.!?;:（）()]', '', value or '')
        for word in ('本人', '负责', '参与', '开发', '工作', '该', '项目', '的', '了', '进行', '相关'):
            text = text.replace(word, '')
        return text
    # 只拦“变长且新增的只是空壳词”；纯删减（精简表达）和同长度替换（参与→负责）放行。
    return (normalize(before) == normalize(after)
            and len((after or '').strip()) > len((before or '').strip()))


def verified_evidence(step, state: GuardState) -> tuple[str, str] | tuple[None, None]:
    """只认逐字来自当前联网参考的岗位要求引用，其余标注视为普通问句。"""
    if not (step.evidence_ref and step.evidence_quote
            and step.slot in _EVIDENCE_SLOTS):
        return None, None
    requirements = (state.session.web_context or {}).get('requirements') or []
    match = next((item for item in requirements
                  if item.get('requirementId') == step.evidence_ref), None)
    quote = step.evidence_quote.strip()
    if match is not None and len(quote) >= 4 and quote in (match.get('quote') or ''):
        return step.evidence_ref, step.evidence_quote
    return None, None


def _question_violation(step: AskStep, state: GuardState) -> Violation | None:
    text = step.message.strip()
    marks = text.count("？") + text.count("?")
    if marks != 1:
        return Violation("question_shape", "问题必须恰好一个问号")
    if len(text) > MAX_QUESTION_LENGTH:
        return Violation("question_too_long", f"问题与回答提示合计不能超过 {MAX_QUESTION_LENGTH} 字")
    # 问号后的回答提示（“比如省掉哪一步”）不是第二个问题，只检查问句本身。
    question = re.split(r"[？?]", text, maxsplit=1)[0]
    if any(word in question for word in _CONJUNCTIONS):
        return Violation("question_multi", "一次只能问一个点")
    # “有没有带来什么变化”是同一个询问点；按分句计，同一分句里多个疑问词不算多问。
    if sum(bool(_QUESTION_WORDS.search(clause))
           for clause in re.split(r"[，,、；;]", question)) > 1:
        return Violation("question_multi", "一次只能问一个点")
    if re.match(r'^(?:「[^」\n]*」|【[^】\n]*】|\[[^\]\n]*\]|“[^”\n]*”)\s*', text):
        return Violation("question_prefix", "直接自然提问，不在开头添加人名、标题或原文引用标签")
    if any(word in text for word in _LEADING):
        return Violation("question_leading", "问题不能诱导或预设答案")
    if any(word in text for word in _PRIVACY):
        return Violation("question_private", "不能索取隐私信息")
    if any(word in text for word in _JUDGMENTAL):
        return Violation("question_judgmental", "不能评判或施压")
    if any(word.lower() in text.lower() for word in _UNANSWERABLE):
        return Violation("question_unanswerable", "不能要求用户查后台数据")

    # 证据标注只是可选增强：非逐字引用或残缺标注按普通问句处理，
    # 但不获得“重开已拒绝槽位”和数字豁免。
    ref, verified_quote = verified_evidence(step, state)
    evidence = (ref, verified_quote) if ref else None

    if state.focus_doc is not None:
        if needs_detail(state.focus_doc) and step.slot in {
                'effect', 'context', 'evidence', 'result'}:
            return Violation(
                'ask_detail_first',
                '职责刚确认，先追问具体做法或技术选型，再问效果。',
                True,
            )
        # 已拒绝槽位先于重复检查：同一句重问也应报“已拒绝”，而不是“重复”。
        exempt_effect_followup = (
            step.slot == "effect"
            and effect_state(state.focus_doc) == "followup"
        )
        declined_block = step.slot in state.focus_doc.declined and not exempt_effect_followup
        # 即使有证据，也只有 uncertain/legacy 的拒绝值得再引导；absent/refused 不再追问。
        if declined_block and not (evidence and requirement_reopen_allowed(
                state.focus_doc, step.slot)):
            return Violation("question_declined", "该维度已被用户拒绝")
        # 非效果槽最多追问两次（基础提问不计）；问句完全相同即使换了答法提示也算重复。
        if step.slot is not None and step.slot not in {'effect', 'confirm'}:
            if followup_count(state.focus_doc, step.slot) >= MAX_SLOT_FOLLOWUPS:
                if declined_block:
                    return Violation("question_declined", "该维度已被用户拒绝")
                return Violation("question_repeat", "该维度已追问两次")
            fingerprint = question_fingerprint(text)
            if any(
                question_fingerprint(question.text) == fingerprint
                for question in state.focus_doc.questions
                if question.slot == step.slot
            ):
                if declined_block:
                    return Violation("question_declined", "该维度已被用户拒绝")
                return Violation("question_repeat", "已经问过同样的问题")
        recent = state.focus_doc.questions[-3:]
        # 项目名等共同前缀会抬高相似度；比较前去掉，避免换角度提问被误判重复。
        titles = [t for t in [state.focus_doc.title, *(state.other_titles or [])]
                  if t and len(t) >= 2]
        def _without_titles(value):
            for title in titles:
                value = value.replace(title, '')
            return value
        # 无证据问题仍需相似度检查；要求型模板只因槽位不同而相似，跨槽不误判。
        if not evidence and any(
                question_similarity(_without_titles(q.text), _without_titles(text)) >= 0.6
                for q in recent):
            return Violation("question_repeat", "最近已经问过类似问题")
        if step.slot is not None:
            if step.slot == 'effect' and effect_state(state.focus_doc) == 'absent':
                return Violation('question_declined', '效果已明确没有、拒答或达到追问上限，按已有事实处理。', True)
            if step.slot == "confirm":
                return None

    for title in state.other_titles or []:
        if len(title) >= 2 and title in text:
            return Violation("question_cross_segment", "不能提及其他经历")

    compact = re.sub(r"\s+", "", _evidence_text(state))
    # 只有逐字核验过的岗位要求原文才豁免数字检查。
    if verified_quote:
        compact += re.sub(r"\s+", "", verified_quote)
    for number in _NUMBER.findall(text):
        if number not in compact:
            return Violation("question_new_number", "问题里不能出现事实中没有的数字")
    if state.focus_doc is not None and re.search(r'这段(?:项目|经历)|这个项目|当前段落|项目名称待确认', question):
        # Preserve concrete module/detail questions and existing rejection precedence.
        known = supported_experience_slots(state.focus_doc,
                                           source_texts=state.source_texts, source_kinds=state.source_kinds)
        if (step.slot == 'responsibility' and 'responsibility' in known
                and re.search(r'(?:你|本人).*?负责(?:哪|什么)', question)):
            return Violation('question_known', '原文已明确本人职责，不要重新泛问负责哪部分；可询问尚未说明的具体做法，或根据现有事实改写。')
        if (step.slot == 'action' and 'action' in known
                and re.search(r'(?:你|本人|亲手).*?(?:做了(?:什么|哪些)|处理了(?:什么|哪个|哪些)|完成了(?:什么|哪个|哪些))', question)):
            return Violation('question_known', '原文已有具体工作，不要重新泛问做过什么任务；如有必要只问尚未提供的实现细节，或根据现有事实改写。')
    return None


def _evidence_gate(
    args: ProposeChangeArgs, state: GuardState
) -> GuardResult:
    for ref in args.source_refs:
        source = state.source_texts.get(ref.source_id)
        if source is None or (ref.quote and ref.quote not in source):
            return GuardResult(
                violation=Violation(
                    "invalid_source_ref",
                    f"来源 {ref.source_id} 无法定位引用“{ref.quote[:20]}”",
                    True,
                )
            )

    block_text = state.focus_block_markdown
    if not block_text and state.focus_doc is not None:
        block_text = state.focus_doc.raw_text
    # before 只是模型抄写的冗余字段；服务端快照才是准，模型给错也不影响改写内容。
    if not args.after.strip():
        return GuardResult(violation=Violation("empty_after", "改文不能为空", True))
    if args.after.strip() == (block_text or '').strip():
        return GuardResult(violation=Violation("no_change", "改文与原文相同", True))
    if not args.reason.strip():
        return GuardResult(violation=Violation("missing_reason", "请填写修改理由", True))
    if not args.source_refs:
        return GuardResult(violation=Violation("missing_source", "改写必须引用来源", True))
    if state.source_kinds and not any(
        state.source_kinds.get(ref.source_id) in ("resume", "supplement")
        for ref in args.source_refs
    ):
        return GuardResult(
            violation=Violation("source_role", "必须引用简历或用户补充", True)
        )

    claim_violation = _claim_violation(args, state)
    if claim_violation is not None:
        return GuardResult(violation=claim_violation)
    evidence = _personal_change_evidence(args, state)
    compact = re.sub(r"\s+", "", evidence)
    for number in _NUMBER.findall(args.after) + list(_cn_numbers(args.after)):
        if number not in compact:
            return GuardResult(
                violation=Violation(
                    "unsupported_number", f"数字 {number} 没有依据", True
                )
            )

    lowered = evidence.lower()
    for word in _ROLE_WORDS:
        if word in args.after and word.lower() not in lowered:
            return GuardResult(
                violation=Violation(
                    "role_inflation", f"职级「{word}」没有依据", False
                )
            )

    gaps = list(args.gaps)
    # ponytail: proper nouns only warn; a glossary check can replace this later.
    for noun in _PROPER_NOUN.findall(args.after):
        alias_known = noun.lower() == "sqlite" and bool(re.search(r"\bsqlite3\b", evidence, re.I))
        if noun.lower() not in evidence.lower() and not alias_known and f"缺少依据：{noun}" not in gaps:
            gaps.append(f"缺少依据：{noun}")
    return GuardResult(gaps=gaps)


def _thin_slot(state: GuardState, slot: str) -> bool:
    doc = state.focus_doc
    return bool(
        doc is not None
        and slot_only_thin(doc, slot, state.thin_review)
        and not slot_covered(doc, slot, overlay=state.thin_review,
                             source_texts=state.source_texts,
                             source_kinds=state.source_kinds)
        and followup_count(doc, slot) < MAX_SLOT_FOLLOWUPS
        and slot not in doc.declined
    )


def _thin_pending(state: GuardState) -> bool:
    doc = state.focus_doc
    if doc is None or doc.kind not in EXPERIENCE_KINDS:
        return False
    if doc.skipped or state.direct_rewrite:
        return False
    if doc.no_fact_streak >= 2 or doc.round >= MAX_ROUNDS:
        return False  # ask 已被拦，finish 必须放行
    if any(_thin_slot(state, slot) for slot in ("responsibility", "action")):
        return True
    thin_effect = any(
        f.slot == "effect" and f.status == "active" and judge_fact(doc, f).verdict == "thin"
        for f in doc.facts
    )
    return thin_effect and effect_state(doc) in {"missing", "followup"}


def check(decision: StepDecision, state: GuardState) -> GuardResult:
    if state.state_revision_changed:
        return GuardResult(
            violation=Violation("stale_state", "会话已变化，本次结果作废", False)
        )
    if state.step_count >= MAX_STEPS:
        return GuardResult(
            violation=Violation("step_limit", "已达到步数上限", False)
        )

    if isinstance(decision, FinishStep):
        if decision.outcome == "completed" and _thin_pending(state):
            return GuardResult(violation=Violation(
                "thin_core_slot", "还有核心维度只有笼统表述，先追问一次再结束。", True))
        return GuardResult()

    if isinstance(decision, AskStep):
        if state.focus_doc is not None and state.focus_doc.kind not in EXPERIENCE_KINDS:
            if decision.slot in {'responsibility', 'action', 'effect', 'result', 'tech'} or re.search(r'上线|交付后|本人负责哪部分|具体做了哪些步骤', decision.message):
                return GuardResult(violation=Violation('section_question', '当前是信息／评价段，请问字段、偏好或优势事例，不套用经历效果采访。', True))
        if state.focus_doc is not None and state.focus_doc.no_fact_streak >= 2:
            return GuardResult(
                violation=Violation(
                    "ask_blocked",
                    "连续两轮无新增事实，本轮必须改写或结束",
                    True,
                )
            )
        if state.focus_doc is not None and state.focus_doc.round >= MAX_ROUNDS:
            return GuardResult(
                violation=Violation("round_limit", "已达到轮次上限", False)
            )
        if (state.focus_doc is not None
                and state.focus_doc.kind in EXPERIENCE_KINDS
                and decision.slot == "effect"
                and effect_state(state.focus_doc) != "confirmed"):
            effect_questions = sum(
                1
                for question in state.focus_doc.questions
                if question.slot == "effect"
            )
            if effect_questions >= 2:
                return GuardResult(
                    violation=Violation(
                        "effect_exhausted", EFFECT_EXHAUSTED_TEXT, True
                    )
                )
        violation = _question_violation(decision, state)
        return GuardResult(violation=violation)

    if not isinstance(decision, ToolStep):
        return GuardResult(
            violation=Violation("invalid_decision", "未知动作", False)
        )

    if decision.tool not in TOOL_SPECS:
        return GuardResult(
            violation=Violation(
                "tool_not_allowed", f"工具 {decision.tool} 不在白名单", True
            )
        )
    if call_signature(decision.tool, decision.args) in state.recent_calls:
        return GuardResult(
            violation=Violation("duplicate_tool", "该工具已用同样参数调用过", True)
        )

    try:
        args = parse_args(decision)
    except ValidationError as exc:
        return GuardResult(
            violation=Violation("invalid_tool_args", str(exc)[:200], True)
        )

    experience_id = getattr(args, "experience_id", None) or getattr(args, "target", None)
    if decision.tool == 'search_target_context':
        web = state.session.web_context
        if not web.get('available'):
            return GuardResult(violation=Violation('web_unavailable','当前联网未生效。',False))
        if args.target_id != web.get('targetId'):
            return GuardResult(violation=Violation('wrong_web_target','搜索目标编号与当前会话不符。',False))
    if experience_id is not None and experience_id not in state.session.session.experience_order:
        return GuardResult(
            violation=Violation(
                "scope_violation", f"{experience_id} 不属于本会话", False
            )
        )

    if (
        state.focus_doc is not None
        and state.focus_doc.round >= MAX_ROUNDS
        and decision.tool != "propose_change"
    ):
        return GuardResult(
            violation=Violation("round_limit", "轮次已满，只能改写", False)
        )

    if decision.tool == "propose_change":
        # 只在“本人负责/参与”等空壳词上做差异的改写，等于没有新增信息。
        if _no_information(state.focus_block_markdown or '', args.after):
            return GuardResult(
                violation=Violation(
                    "no_information", "改写没有新增信息，请补充具体职责、动作或结果。", True
                )
            )
        if state.focus_doc is not None:
            if getattr(args, "target", None) != state.focus_doc.experience_id:
                return GuardResult(
                    violation=Violation(
                        "wrong_target", "只能改写当前这一段，不能改其他段落。", True
                    )
                )
            if state.focus_doc.kind not in EXPERIENCE_KINDS:
                return _evidence_gate(args, state)
            answered = any(
                question.outcome in ("answered", "declined")
                and question.slot != "confirm"
                for question in state.focus_doc.questions
            )
            supported = supported_experience_slots(state.focus_doc,
                source_texts=state.source_texts, source_kinds=state.source_kinds)
            if not answered and not state.direct_rewrite and not {'responsibility', 'action'}.issubset(supported):
                return GuardResult(
                    violation=Violation(
                        "ask_first", "当前段还没有问过用户，先问一个具体的职责问题。", True
                    )
                )
            # 原文效果表述不等于用户确认；只要没有效果事实或用户回答，就仍需问一次。
            effect = effect_state(state.focus_doc)
            if effect == "followup":
                return GuardResult(
                    violation=Violation(
                        "ask_effect_followup",
                        "本轮不能改写。要继续处理，先调用 ask_user（slot=effect）追问一次具体变化。",
                        True,
                    )
                )
            if effect == "missing":
                return GuardResult(
                    violation=Violation(
                        "ask_effect",
                        "改写前必须问一次这段经历的实际变化；原文里的效果数字也要用户确认，"
                        "不能把“有人使用/上线”当成效果。",
                        True,
                    )
                )
            if effect == "absent":
                anchor = (
                    args.before
                    if args.before is not None
                    else state.focus_block_markdown
                )
                explicitly_stopped = any(q.slot == 'effect' and q.answer_kind == 'absent'
                                         and q.outcome in {'answered', 'declined'}
                                         for q in state.focus_doc.questions)
                claims = [
                    word
                    for word in _EFFECT_CLAIMS
                    if word in args.after and (word not in anchor or explicitly_stopped)
                ]
                if claims:
                    return GuardResult(
                        violation=Violation(
                            "effect_claim_without_evidence",
                            "用户已说明没有可确认的实际效果，改写只写职责、动作和方法，不要写效果结论。",
                            True,
                        )
                    )
            for slot in ("responsibility", "action"):
                if (_thin_slot(state, slot)
                        and not state.direct_rewrite):
                    return GuardResult(violation=Violation(
                        "thin_core_slot",
                        "这个维度只有笼统表述，先追问一次具体内容。",
                        True,
                    ))
        return _evidence_gate(args, state)

    return GuardResult()
