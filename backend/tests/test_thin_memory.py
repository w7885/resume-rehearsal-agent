"""Doc-level wrappers: quotes, coverage, gaps, and the effect state machine."""
import unittest

from app.agent.memory import (
    ExperienceDoc, Fact, Question, effect_state, judge_fact, slot_covered,
    slot_gaps, slot_only_thin, thin_fact,
)
from app.agent.ports import SourceRef


def doc(*facts, questions=(), raw='参与接口测试。', supplement=None):
    value = ExperienceDoc(
        experience_id='p1', seq=1, kind='project', title='构造项目',
        raw_text=raw, block_id='p1', block_revision=1,
        supplement_quotes=supplement or {},
    )
    value.facts.extend(facts)
    value.questions.extend(questions)
    return value


def fact(slot, statement, refs=(), message_id=None, fid='f1'):
    return Fact(id=fid, slot=slot, statement=statement,
                source_refs=list(refs), message_id=message_id,
                created_at='2026-01-01T00:00:00Z')


class QuoteTests(unittest.TestCase):
    def test_answer_quote_rescues_a_thin_fact(self):
        question = Question(id='q1', slot='effect', text='变化？', fingerprint='q1',
                            outcome='answered', answer_message_id='m1',
                            answer_quote='销售额从月报80万做到110万')
        value = doc(fact('effect', '销售额提升40%', message_id='m1'), questions=[question])
        self.assertFalse(thin_fact(value, value.facts[0]))
        self.assertEqual(judge_fact(value, value.facts[0]).verdict, 'thick')
        self.assertEqual(judge_fact(value, value.facts[0]).source, 'quote')

    def test_resume_verbatim_quote_is_excluded(self):
        ref = SourceRef(source_id='resume', quote='销售额提升40%')
        value = doc(fact('effect', '销售额提升40%', refs=[ref]), raw='销售额提升40%。')
        self.assertTrue(thin_fact(value, value.facts[0]))

    def test_external_ref_is_excluded(self):
        ref = SourceRef(source_id='external-1', quote='销售额从80万到110万')
        value = doc(fact('effect', '销售额提升40%', refs=[ref]))
        self.assertTrue(thin_fact(value, value.facts[0]))


class CoverageTests(unittest.TestCase):
    def test_thick_fact_covers(self):
        value = doc(fact('responsibility', '负责问卷发放'))
        self.assertTrue(slot_covered(value, 'responsibility'))

    def test_thin_fact_does_not_cover(self):
        value = doc(fact('responsibility', '负责工作'))
        self.assertFalse(slot_covered(value, 'responsibility'))
        self.assertTrue(slot_only_thin(value, 'responsibility'))
        self.assertEqual(slot_gaps(value, 'responsibility')[0], 'SCOPE')

    def test_band_is_pending_only_after_review(self):
        value = doc(fact('responsibility', '负责整体协调'))
        self.assertTrue(slot_covered(value, 'responsibility'))
        self.assertFalse(slot_covered(value, 'responsibility', overlay={'f1': 'thin'}))
        self.assertTrue(slot_only_thin(value, 'responsibility', {'f1': 'thin'}))
        self.assertEqual(slot_gaps(value, 'responsibility', overlay={'f1': 'thin'})[0],
                         'SCOPE')

    def test_effect_ignores_raw_text_coverage(self):
        value = doc(raw='销售额提升40%。')
        self.assertFalse(slot_covered(value, 'effect'))

    def test_auxiliary_accepts_supported_raw_text(self):
        value = doc(raw='我使用Python实现姓名模糊查询。')
        self.assertTrue(slot_covered(
            value, 'action',
            source_texts={'resume': value.raw_text},
            source_kinds={'resume': 'resume'}))

    def test_overlay_downgrades_band_only(self):
        value = doc(fact('responsibility', '负责整体协调'))
        self.assertTrue(slot_covered(value, 'responsibility'))
        self.assertFalse(slot_covered(value, 'responsibility', overlay={'f1': 'thin'}))
        self.assertTrue(slot_covered(value, 'responsibility', overlay={'f1': 'thick'}))


class EffectStateTests(unittest.TestCase):
    def effect_question(self, index, outcome='answered'):
        return Question(id=f'q{index}', slot='effect', text='变化？',
                        fingerprint=f'q{index}', outcome=outcome)

    def test_thin_fact_without_questions_is_missing(self):
        value = doc(fact('effect', '销售额提升40%'))
        self.assertEqual(effect_state(value), 'missing')

    def test_thin_fact_after_one_answer_is_followup(self):
        value = doc(fact('effect', '销售额提升40%'),
                    questions=[self.effect_question(1)])
        self.assertEqual(effect_state(value), 'followup')

    def test_thin_fact_after_two_answers_is_absent(self):
        value = doc(fact('effect', '销售额提升40%'),
                    questions=[self.effect_question(1), self.effect_question(2)])
        self.assertEqual(effect_state(value), 'absent')

    def test_thick_fact_is_confirmed(self):
        value = doc(fact('effect', '销售额从月报80万做到110万'))
        self.assertEqual(effect_state(value), 'confirmed')

    def test_stop_branch_requires_a_thick_fact(self):
        denial = Question(id='q1', slot='effect', text='变化？', fingerprint='q1',
                          outcome='answered', answer_kind='absent',
                          answered_at='2026-01-02T00:00:00+00:00')
        thin = Fact(id='f1', slot='effect', statement='销售额提升40%',
                    created_at='2026-01-03T00:00:00+00:00',
                    source_refs=[SourceRef(source_id='m1', quote='销售额提升40%')])
        value = doc(thin, questions=[denial])
        self.assertEqual(effect_state(value), 'absent')


if __name__ == '__main__':
    unittest.main()
