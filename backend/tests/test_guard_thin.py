"""Thin core facts block rewriting and honest completion, not questions themselves."""
import unittest

from app.agent.guard import GuardState, MAX_ROUNDS, check
from app.agent.memory import ExperienceDoc, Fact, Question
from app.agent.ports import DraftBlock, SessionContext, SessionInfo
from app.agent.schemas import AskStep, FinishStep, StepDecisionAdapter

BEFORE = '参与接口测试。'
THICK_EFFECT = '接口测试耗时从每人30分钟缩短到10分钟'


def decision(after='协助完成接口测试。'):
    return StepDecisionAdapter.validate_python({'action': 'tool', 'tool': 'propose_change',
        'args': {'operation': 'replace', 'target': 'p1', 'before': BEFORE, 'after': after,
                 'reason': '梳理职责表达',
                 'source_refs': [{'source_id': 'resume', 'source_revision': 1,
                                  'quote': '接口测试'}], 'gaps': []}})


def answered(slot='responsibility', index=1):
    return Question(id=f'q{index}', slot=slot, text='问？', fingerprint=f'q{index}',
                    outcome='answered')


def state(facts=(), questions=(), overlay=None, direct=False, streak=0, round_=0):
    doc = ExperienceDoc(experience_id='p1', seq=1, kind='project', title='构造项目',
                        raw_text=BEFORE, block_id='p1', block_revision=1,
                        no_fact_streak=streak, round=round_)
    doc.facts.extend(facts)
    doc.questions.extend(questions)
    return GuardState(
        session=SessionContext(session=SessionInfo(session_id='test',
                                                   experience_order=['p1']),
                               draft_blocks=[DraftBlock(block_id='p1', markdown=BEFORE)]),
        focus_doc=doc, anchor_text=BEFORE, focus_block_markdown=BEFORE,
        source_texts={'resume': BEFORE}, source_kinds={'resume': 'resume'},
        direct_rewrite=direct, thin_review=overlay or {},
    )


def fact(slot, statement, fid='f1'):
    return Fact(id=fid, slot=slot, statement=statement,
                created_at='2026-01-01T00:00:00Z')


def effect_fact():
    return fact('effect', THICK_EFFECT, fid='f2')


def finish(outcome='completed'):
    return FinishStep(action='finish', outcome=outcome, summary='')


class ProposeTests(unittest.TestCase):
    def test_thin_responsibility_blocks_rewrite(self):
        result = check(decision(), state(
            facts=[fact('responsibility', '负责工作'), effect_fact()],
            questions=[answered()]))
        self.assertEqual(result.violation.code, 'thin_core_slot')
        self.assertTrue(result.violation.retryable)

    def test_thick_responsibility_allows_rewrite(self):
        result = check(decision(), state(
            facts=[fact('responsibility', '负责问卷发放'), effect_fact()],
            questions=[answered()]))
        self.assertIsNone(result.violation)

    def test_two_followups_release_the_rewrite(self):
        questions = [answered('responsibility', 1),
                     Question(id='q2', slot='responsibility', text='问2？',
                              fingerprint='q2', outcome='answered'),
                     Question(id='q3', slot='responsibility', text='问3？',
                              fingerprint='q3', outcome='answered')]
        result = check(decision(), state(
            facts=[fact('responsibility', '负责工作'), effect_fact()],
            questions=questions))
        self.assertIsNone(result.violation)

    def test_direct_rewrite_bypasses_thin_gate_but_not_effect(self):
        result = check(decision(), state(
            facts=[fact('responsibility', '负责工作')],
            questions=[answered()], direct=True))
        self.assertEqual(result.violation.code, 'ask_effect')

    def test_overlay_downgrades_band(self):
        result = check(decision(), state(
            facts=[fact('responsibility', '负责整体协调'), effect_fact()],
            questions=[answered()], overlay={'f1': 'thin'}))
        self.assertEqual(result.violation.code, 'thin_core_slot')

    def test_overlay_thick_releases_band(self):
        result = check(decision(), state(
            facts=[fact('responsibility', '负责整体协调'), effect_fact()],
            questions=[answered()], overlay={'f1': 'thick'}))
        self.assertIsNone(result.violation)

    def test_unreviewed_band_is_not_blocked(self):
        result = check(decision(), state(
            facts=[fact('responsibility', '负责整体协调'), effect_fact()],
            questions=[answered()]))
        self.assertIsNone(result.violation)


class FinishTests(unittest.TestCase):
    def test_completed_is_blocked_while_thin_pending(self):
        result = check(finish(), state(facts=[fact('responsibility', '负责工作')]))
        self.assertEqual(result.violation.code, 'thin_core_slot')

    def test_thin_effect_blocks_completed(self):
        result = check(finish(), state(facts=[fact('effect', '销售额提升40%')]))
        self.assertEqual(result.violation.code, 'thin_core_slot')

    def test_effect_at_cap_releases_finish(self):
        questions = [answered('effect', 1), answered('effect', 2)]
        result = check(finish(), state(facts=[fact('effect', '销售额提升40%')],
                                       questions=questions))
        self.assertIsNone(result.violation)

    def test_no_fact_streak_releases_finish(self):
        result = check(finish(), state(facts=[fact('responsibility', '负责工作')],
                                       streak=2))
        self.assertIsNone(result.violation)

    def test_round_limit_releases_finish(self):
        result = check(finish(), state(facts=[fact('responsibility', '负责工作')],
                                       round_=MAX_ROUNDS))
        self.assertIsNone(result.violation)

    def test_direct_rewrite_and_limited_are_never_blocked(self):
        self.assertIsNone(check(finish('limited'), state(
            facts=[fact('responsibility', '负责工作')])).violation)
        self.assertIsNone(check(finish(), state(
            facts=[fact('responsibility', '负责工作')], direct=True)).violation)

    def test_declined_slot_is_not_pending(self):
        guard = state(facts=[fact('responsibility', '负责工作')])
        guard.focus_doc.declined = ['responsibility']
        self.assertIsNone(check(finish(), guard).violation)


class EffectCapTests(unittest.TestCase):
    def test_third_effect_question_is_blocked_without_short_answer_exception(self):
        questions = [
            Question(id='q1', slot='effect', text='变化？', fingerprint='q1',
                     outcome='answered', answer_kind='answered', answer_quote='收到一条反馈'),
            Question(id='q2', slot='effect', text='再问？', fingerprint='q2',
                     outcome='answered', answer_kind='answered', answer_quote='收到一条反馈'),
        ]
        result = check(AskStep(action='ask_user', message='还有变化吗？', slot='effect'),
                       state(facts=[fact('effect', '销售额提升40%')], questions=questions))
        self.assertEqual(result.violation.code, 'effect_exhausted')


if __name__ == '__main__':
    unittest.main()
