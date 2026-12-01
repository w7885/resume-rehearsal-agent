"""Thin facts and quote anchors are visible to the decision model."""
import unittest

from app.agent.context import assemble_context
from app.agent.memory import ExperienceDoc, Fact, Question
from app.agent.ports import SessionContext, SessionInfo


def doc(*facts, questions=()):
    value = ExperienceDoc(experience_id='p1', seq=1, kind='project', title='构造项目',
                          raw_text='参与接口测试。', block_id='p1', block_revision=1)
    value.facts.extend(facts)
    value.questions.extend(questions)
    return value


def fact(slot, statement, fid='f1'):
    return Fact(id=fid, slot=slot, statement=statement,
                created_at='2026-01-01T00:00:00Z')


def context(value, overlay=None):
    return assemble_context(
        SessionContext(session=SessionInfo(session_id='s', experience_order=['p1'])),
        [value], {}, 'p1', overlay=overlay)


class FactSuffixTests(unittest.TestCase):
    def test_thin_effect_lists_the_missing_baseline(self):
        text = context(doc(fact('effect', '销售额提升40%')))
        self.assertIn('待细化：缺对比基线', text)

    def test_thin_responsibility_lists_the_missing_scope(self):
        text = context(doc(fact('responsibility', '负责整体协调')))
        self.assertIn('待细化：缺范围', text)

    def test_band_is_marked_until_reviewed(self):
        text = context(doc(fact('responsibility', '负责整体协调')))
        self.assertIn('表述笼统', text)
        reviewed = context(doc(fact('responsibility', '负责整体协调')),
                           overlay={'f1': 'thick'})
        self.assertNotIn('表述笼统', reviewed)
        downgraded = context(doc(fact('responsibility', '负责整体协调')),
                             overlay={'f1': 'thin'})
        self.assertIn('待细化', downgraded)

    def test_quote_backed_fact_keeps_its_anchor(self):
        question = Question(id='q1', slot='effect', text='变化？', fingerprint='q1',
                            outcome='answered', answer_message_id='m1',
                            answer_quote='销售额从80万提高到110万')
        value = doc(Fact(id='f1', slot='effect', statement='销售额提升40%',
                         message_id='m1', created_at='2026-01-01T00:00:00Z'),
                    questions=[question])
        text = context(value)
        self.assertIn('依据原话锚点，改写须保留', text)
        self.assertIn('原话锚点', text)
        self.assertIn('从80万', text)


class BlockTests(unittest.TestCase):
    def test_thin_block_lists_only_core_slots_with_a_template(self):
        text = context(doc(fact('effect', '销售额提升40%')))
        self.assertIn('## 待细化事实', text)
        self.assertIn('这个变化是和之前什么情况相比得出的？', text)

    def test_blocks_are_omitted_when_not_needed(self):
        text = context(doc(fact('evidence', '回收了50份问卷')))
        self.assertNotIn('## 待细化事实', text)
        self.assertNotIn('## 原话锚点', text)

    def test_followup_copy_forbids_rewriting(self):
        thin = doc(fact('effect', '销售额提升40%'),
                   questions=[Question(id='q1', slot='effect', text='变化？',
                                       fingerprint='q1', outcome='answered')])
        self.assertIn('本轮先追问一次，不能改写', context(thin))


if __name__ == '__main__':
    unittest.main()
