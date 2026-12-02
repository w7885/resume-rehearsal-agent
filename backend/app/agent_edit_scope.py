"""Conservative, server-resolved project limits for chat suggestions and acceptance."""
import re

from app.repository import RepositoryError
from app.resume_structure import DATE, ENTRY_DATE, PROJECT, block_kinds, section_kinds, SECTION_TYPES, heading, inline_kind, dated_entry_header

NUMBERS = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}
ORDINAL = r'(?:第\s*([0-9一二两三四五六七八九十]+)\s*(?:个|项)?\s*项目|项目\s*([0-9一二两三四五六七八九十]+))'
REQUEST = re.compile(r'(?:(?:只|仅)(?:对|把)?(?:优化|修改|改写|调整|润色|精简|改)?\s*|(?:优化|修改|改写|调整|润色|精简|改)\s*)' + ORDINAL)
SECTION_NAMES = tuple(sorted((s for s in SECTION_TYPES if not s.isascii()), key=len, reverse=True))


def named_sections(text):
    """Only explicit section-edit requests; ordinary biography is not authority."""
    if re.search(r'如果|假如|是否|例如|比如|他说|她说|不要|别|[“”「」"?？]', text):
        return []
    for name in SECTION_NAMES:
        if text.startswith(name) and re.match(r'^(?:部分|这一节|这节|的)?(?:请|再|先|帮我)?(?:修改|改写|改|调整|润色|精简|压缩|简短|简洁|更正式|太冗余|太口语|太随意)', text[len(name):]):
            return [name]
    if not re.match(r'^(?:请|帮我|我想|这次|现在|接下来|只|仅|优化|修改|改写|调整|润色|精简|整理|检查|完善|改)', text):
        return [text] if text in SECTION_NAMES else []
    if not re.search(r'优化|修改|改写|调整|润色|精简|整理|检查|完善|排版|改', text):
        return []
    return list(dict.fromkeys(s for s in SECTION_NAMES if s in text))


def whole_resume_request(text):
    return text.strip() in {'都改', '整体', '全部', '整体改', '全部改', '都改改', '都改一下'} or bool(re.match(r'^(?:请|帮我|现在|接下来|我想|这次|\s)*(?:检查|优化|整理|完善|修改|改写)\s*(?:整份简历|全文|所有部分|全部章节)', text))


def project_blocks(repo, context):
    draft = repo.get_draft(context)
    result = []
    with repo._operation(context) as (connection, _):
        texts = []
        for block in draft['blocks']:
            original = connection.execute('SELECT markdown FROM draft_blocks WHERE session_id=? AND block_id=? ORDER BY block_revision LIMIT 1', (context.session_id, block['blockId'])).fetchone()
            texts.append(original[0] if original else block['markdown'])
        for block, text, kind in zip(draft['blocks'], texts, block_kinds(texts)):
            # Dated entries in 实习/工作 are work, not projects.
            if kind != 'project':
                continue
            lines = [heading(line) for line in text.splitlines() if line.strip()]
            if lines and (PROJECT.fullmatch(lines[0]) or inline_kind(lines[0]) == 'project' or DATE.match(lines[0]) or ENTRY_DATE.match(lines[0]) or dated_entry_header(lines[0]) or
                          (len(lines) > 1 and dated_entry_header(lines[0] + ' ' + lines[1])) or
                          (lines[0] in {'项目经历', '项目经验', 'Projects', '项目'} and len(lines) > 1) or
                          (text.lstrip().startswith('#') and re.search(r'系统|平台|工具|助手|App|应用', lines[0]))):
                result.append(block)
    return result


def resolve_scope(repo, context):
    """None means unrestricted; an empty set means the requested project is ambiguous."""
    with repo._operation(context) as (connection, session):
        rows = connection.execute(
            "SELECT m.content, b.text AS provided FROM messages m LEFT JOIN source_blocks b "
            "ON b.session_id=m.session_id AND b.message_id=m.message_id AND b.use_status='active' "
            "AND b.role IN ('resume','jd','supplement') "
            "WHERE m.session_id=? AND m.role='user' AND m.use_status='active' AND m.resume_generation=? "
            "ORDER BY m.rowid DESC", (context.session_id, session['current_resume_generation'])).fetchall()
    # 聊天中粘贴并被采纳的原文（简历/JD/补充材料）不是修改指令：先剔除已采纳的正文范围。
    # 同一消息里正文之后的指令句仍然参与判断；附件来源没有 message_id，不经过这里。
    provided = {}
    for row in rows:
        provided.setdefault(row['content'], []).append(row['provided'])
    projects = None
    for message, bodies in provided.items():
        content = message
        for body in bodies:
            if body and body.strip() and body in content:
                content = content.replace(body, '\n')
        # Only line-level requests count. A resume sentence mentioning a project is not authority.
        lines = []
        for line in content.splitlines():
            if re.search(r'如果|假如|是否|例如|比如|他说|她说|[“”「」"?？]', line):
                continue
            lines.extend(re.split(r'[，,。；;！!]', line))
        for line in reversed(lines):
            text = line.strip()
            if whole_resume_request(text) or re.match(r'^(?:现在|接下来|请|帮我|我想|可以|\s)*(?:改|修改|优化|调整|重写|改写)?(?:整份简历|全部项目|所有项目|全文)', text):
                return None
            sections = named_sections(text)
            if sections:
                draft = repo.get_draft(context)['blocks']
                kinds = section_kinds([b['markdown'] for b in draft])
                hits = set()
                from app.agent.section_policy import section_title
                for name in sections:
                    exact = [b['blockId'] for b, kind in zip(draft, kinds) if kind is not None and (
                        section_title(b['markdown'], kind) == name or any(heading(line).rstrip(':：').lower() == name for line in b['markdown'].splitlines()[:2]))]
                    matches = exact or [b['blockId'] for b, kind in zip(draft, kinds) if SECTION_TYPES[name] == kind]
                    if len(matches) != 1:
                        return set()
                    hits.update(matches)
                return hits
            if re.search(r'不要|别', text):
                continue
            match = REQUEST.search(text)
            if not re.match(r'^(?:请|帮我|我想|这次|本次|现在|接下来|只|仅|要求|修改要求|操作指令|优化|修改|改写|调整|润色|精简|改)', text):
                continue
            if match is None:
                named = re.search(r'(?:只|仅)(?:对|把)?(?:优化|修改|改写|调整|润色|精简|改)\s*(.+)', text)
                if named is None:
                    continue
                projects = projects if projects is not None else project_blocks(repo, context)
                hits = []
                with repo._operation(context) as (connection, _):
                    for block in projects:
                        original = connection.execute('SELECT markdown FROM draft_blocks WHERE session_id=? AND block_id=? ORDER BY block_revision LIMIT 1', (context.session_id, block['blockId'])).fetchone()[0]
                        lines = [heading(line) for line in original.splitlines() if line.strip()]
                        names = []
                        for line in lines[:2]:
                            if DATE.match(line):
                                names.extend(re.split(r'[｜|]', line)[1:2])
                            elif PROJECT.fullmatch(line):
                                names.extend(re.split(r'[:：]', line, maxsplit=1)[1:])
                        if any(len(name.strip()) >= 2 and name.strip() in named[1] for name in names):
                            hits.append(block['blockId'])
                if hits:
                    return {hits[0]} if len(hits) == 1 else set()
                if re.search(r'项目|系统|平台|应用|助手', named[1]):
                    return set()
                if named[1].strip() not in {'一下', '文字', '措辞', '表达', '这段', '这一段', '当前段'}:
                    return set()
                continue
            values = [value for value in match.groups() if value]
            raw = values[0]
            index = int(raw) if raw.isdigit() else NUMBERS.get(raw)
            projects = projects if projects is not None else project_blocks(repo, context)
            if index is None or index < 1 or index > len(projects):
                return set()
            # A legacy block containing two project headers must never masquerade as project two.
            for block in projects:
                if sum(bool(PROJECT.fullmatch(heading(line))) for line in block['markdown'].splitlines()) > 1:
                    return set()
            return {projects[index - 1]['blockId']}
    return None


def validate_project_refs(repo, context, block_id, refs):
    """A whole-file source ID does not authorize citing another project's slice."""
    with repo._operation(context) as (connection, _):
        draft = repo.get_draft(context)['blocks']
        kind = next((k for b, k in zip(draft, section_kinds([b['markdown'] for b in draft])) if b['blockId'] == block_id), None)
        if kind in {'summary', 'skills'}:
            # Same-person current sources can support a cross-section summary;
            # ordinary _refs still checks origin, revision and exact quotes.
            return
        permitted = connection.execute('SELECT source_id,source_revision,quote FROM draft_sources WHERE session_id=? AND block_id=?', (context.session_id, block_id)).fetchall()
        for ref in refs:
            sid = ref.source_id if hasattr(ref, 'source_id') else ref['sourceId']
            revision = ref.source_revision if hasattr(ref, 'source_revision') else ref['sourceRevision']
            quote = ref.quote if hasattr(ref, 'quote') else ref['quote']
            source = repo._find_source(connection, context.session_id, sid)
            if source['role'] == 'resume' and not any(row['source_id'] == sid and revision in (0, row['source_revision']) and quote and quote in row['quote'] for row in permitted):
                raise RepositoryError('scope_violation', '引用不属于指定项目的原文范围。', False)
