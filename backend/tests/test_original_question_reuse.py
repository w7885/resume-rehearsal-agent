"""Original personal facts suppress broad repeats without authorizing new claims."""
import unittest
from app.agent.guard import check
from app.agent.memory import ExperienceDoc, Fact, effect_state, supported_experience_slots
from app.agent.schemas import AskStep
import test_segment_guard


class OriginalQuestionReuseTests(unittest.TestCase):
    def doc(self, text):
        return ExperienceDoc(experience_id='p1',seq=1,kind='project',raw_text=text)

    def test_first_person_implementation_supports_responsibility_and_action(self):
        doc=self.doc('我用Python和sqlite3实现增删改查。没有可确认的实际效果。')
        self.assertTrue({'responsibility','action'} <= supported_experience_slots(doc))

    def test_explicit_original_absence_stops_effect_questions_but_is_not_a_positive_fact(self):
        doc=self.doc('负责查询模块，完成姓名检索。没有可确认的实际效果。')
        self.assertEqual(effect_state(doc),'absent')
        self.assertEqual(doc.facts,[])
        self.assertNotIn('effect',supported_experience_slots(doc))

    def test_numbers_conditions_and_contradictory_effects_still_require_confirmation(self):
        for text in ['查询耗时从10分钟缩短到3分钟。','如果没有可确认的实际效果，就不写。',
                     '团队没有可确认的实际效果。','查询耗时缩短了10分钟。没有可确认的实际效果。']:
            with self.subTest(text=text): self.assertEqual(effect_state(self.doc(text)),'missing')

    def test_new_confirmed_effect_can_follow_original_absence(self):
        doc=self.doc('没有可确认的实际效果。')
        doc.facts.append(Fact(id='f',slot='effect',statement='后来录入操作从3步减少到2步'))
        self.assertEqual(effect_state(doc),'confirmed')

    def test_vague_effect_does_not_override_original_absence(self):
        doc=self.doc('没有可确认的实际效果。')
        doc.facts.append(Fact(id='f',slot='effect',statement='后来实际减少一步'))
        self.assertEqual(effect_state(doc),'absent')

    def test_only_broad_known_responsibility_and_explicit_absence_are_blocked(self):
        state=test_segment_guard.state()
        state.focus_doc.raw_text='负责 React 前端开发，完成 3 个页面；整理 8 条反馈，归纳为 5 项需求。没有可确认的实际效果。'
        self.assertIn('action', supported_experience_slots(state.focus_doc))
        for slot,text in [('responsibility','这段项目里，你本人主要负责哪部分？'),('action','在这个项目中，你亲手处理了哪个小任务？'),('effect','这段经历带来了什么实际变化？')]:
            with self.subTest(slot=slot):
                result=check(AskStep(action='ask_user',slot=slot,message=text),state)
                self.assertEqual(result.violation.code,'question_declined' if slot == 'effect' else 'question_known')
        self.assertIsNone(check(AskStep(action='ask_user',slot='action',message='页面校验具体如何实现？'),state).violation)

    def test_hypothetical_or_collective_implementation_is_not_personal_responsibility(self):
        for text in ['如果我用Python实现查询，就能改进流程。','团队使用Python实现查询。','我没有用Python实现查询。']:
            self.assertNotIn('responsibility',supported_experience_slots(self.doc(text)))
