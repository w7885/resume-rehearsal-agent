"""Gap-driven fallback candidates, one question mark and no digits."""
import unittest

from app.agent.guard import MAX_ROUNDS, GuardState
from app.agent.loop import _fallback_ask
from app.agent.memory import ExperienceDoc, Fact, Question
from app.agent.ports import SessionContext, SessionInfo
from app.agent.questions import gap_template, question_candidates


def doc(*facts, questions=()):
    value = ExperienceDoc(
        experience_id='p1', seq=1, kind='project', title='构造项目',
        raw_text='参与接口测试。', block_id='p1', block_revision=1)
    value.facts.extend(facts)
    value.questions.extend(questions)
    return value


def fact(slot, statement, fid='f1'):
    return Fact(id=fid, slot=slot, statement=statement,
                created_at='2026-01-01T00:00:00Z')


class TemplateTests(unittest.TestCase):
    def test_every_template_is_one_short_question_without_digits(self):
        cases = [
            ('responsibility', 'SCOPE'), ('responsibility', 'SCALE'),
            ('action', 'METHOD'), ('action', 'STEP'), ('action', 'OBJECT'),
            ('action', 'QUANTITY'), ('effect', 'BASELINE'), ('effect', 'DELTA'),
            ('effect', 'OBSERVABLE'), ('context', 'PROBLEM'),
            ('evidence', 'MATERIAL'), ('evidence', 'OBJECT'),
            ('tech', 'TOOL'), ('result', 'DELIVERY'), ('result', 'OBJECT'),
        ]
        for slot, element in cases:
            with self.subTest(slot=slot, element=element):
                text = gap_template(slot, element)
                self.assertEqual(text.count('？'), 1)
                self.assertLessEqual(len(text), 120)
                self.assertFalse(any(ch.isdigit() for ch in text))


class CandidateTests(unittest.TestCase):
    def test_thin_core_fact_uses_gap_template(self):
        candidates = question_candidates(doc(fact('responsibility', '负责工作')))
        self.assertEqual(candidates[0], (gap_template('responsibility', 'SCOPE'),
                                         'responsibility'))

    def test_band_uses_gap_template_only_after_review(self):
        band = doc(fact('responsibility', '负责整体协调'))
        self.assertNotIn('responsibility',
                         [slot for _, slot in question_candidates(band)])
        reviewed = question_candidates(band, overlay={'f1': 'thin'})
        self.assertEqual(reviewed[0], (gap_template('responsibility', 'SCOPE'),
                                       'responsibility'))

    def test_thin_effect_fact_asks_baseline_first(self):
        candidates = question_candidates(doc(fact('effect', '销售额提升40%')))
        effect = next(item for item in candidates if item[1] == 'effect')
        self.assertEqual(effect[0], gap_template('effect', 'BASELINE'))

    def test_no_fact_slot_keeps_guided_question(self):
        candidates = question_candidates(doc())
        self.assertEqual(candidates[0][1], 'responsibility')
        self.assertIn('没参与的不用补充', candidates[0][0])

    def test_thin_auxiliary_fact_keeps_guided_question(self):
        candidates = question_candidates(doc(fact('evidence', '有数据')))
        evidence = next(item for item in candidates if item[1] == 'evidence')
        self.assertIn('可供核对的材料', evidence[0])

    def test_answered_core_slot_is_revisited_only_when_thin(self):
        answered = Question(id='q1', slot='responsibility', text='你负责哪部分？',
                            fingerprint='q1', outcome='answered')
        thin = doc(fact('responsibility', '负责工作'), questions=[answered])
        self.assertEqual(question_candidates(thin)[0][1], 'responsibility')
        thick = doc(fact('responsibility', '负责问卷发放'), questions=[answered])
        self.assertNotEqual(
            next(iter(question_candidates(thick)), (None, None))[1],
            'responsibility')

    def test_followup_cap_removes_core_slot(self):
        questions = [
            Question(id=f'q{i}', slot='responsibility', text=f'问{i}',
                     fingerprint=f'q{i}', outcome='answered')
            for i in range(3)
        ]
        thin = doc(fact('responsibility', '负责工作'), questions=questions)
        self.assertNotIn('responsibility',
                         [slot for _, slot in question_candidates(thin)])


def guard_state(value):
    return GuardState(
        session=SessionContext(session=SessionInfo(session_id='test',
                                                   experience_order=['p1'])),
        focus_doc=value, anchor_text=value.raw_text,
        source_texts={'resume': value.raw_text}, source_kinds={'resume': 'resume'},
    )


class FallbackIterationTests(unittest.TestCase):
    def test_duplicate_first_candidate_falls_through_to_the_next(self):
        duplicate = gap_template('responsibility', 'SCOPE')
        value = doc(
            fact('responsibility', '负责工作'),
            questions=[Question(id='q1', slot='responsibility', text=duplicate,
                                fingerprint='dup', outcome='answered')],
        )
        text, slot, _, _, violations = _fallback_ask(value, [], guard_state(value))
        self.assertIsNotNone(text)
        self.assertEqual(slot, 'action')
        self.assertEqual(violations[0].code, 'question_repeat')

    def test_no_candidate_returns_none_with_violations(self):
        value = doc(fact('responsibility', '负责工作'))
        value.declined = ['responsibility', 'action', 'effect', 'context',
                          'evidence', 'tech']
        text, slot, _, _, _ = _fallback_ask(value, [], guard_state(value))
        self.assertIsNone(text)
        self.assertIsNone(slot)

    def test_round_limit_returns_none(self):
        value = doc(fact('responsibility', '负责工作'))
        value.round = MAX_ROUNDS
        text, slot, _, _, _ = _fallback_ask(value, [], guard_state(value))
        self.assertIsNone(text)


if __name__ == '__main__':
    unittest.main()
