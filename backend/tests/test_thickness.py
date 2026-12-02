"""Element-level thickness judgment with a conservative ceiling."""
import unittest

from app.agent.thickness import effective, judge


def verdict(statement, slot, quotes=()):
    return judge(statement, slot, list(quotes)).verdict


class EffectThicknessTests(unittest.TestCase):
    def test_change_word_alone_is_thin(self):
        for text in ('销售额提升40%', '效果不错', '比之前好多了', '缩短到3分钟'):
            with self.subTest(text=text):
                self.assertEqual(verdict(text, 'effect'), 'thin')

    def test_baseline_with_value_or_feedback_is_thick(self):
        for text in ('销售额从月均80万到110万', '投诉率从5%降到2%',
                     '客户反馈说等待时间明显变短'):
            with self.subTest(text=text):
                self.assertEqual(verdict(text, 'effect'), 'thick')

    def test_effect_never_bands(self):
        self.assertEqual(verdict('效果方面有些改善', 'effect'), 'thin')


class OwnershipThicknessTests(unittest.TestCase):
    def test_responsibility_three_levels(self):
        self.assertEqual(verdict('方案设计', 'responsibility'), 'thin')
        self.assertEqual(verdict('负责部分工作', 'responsibility'), 'thin')
        self.assertEqual(verdict('负责工作', 'responsibility'), 'thin')
        self.assertEqual(verdict('负责整体协调', 'responsibility'), 'band')
        self.assertEqual(verdict('负责问卷发放', 'responsibility'), 'thick')
        self.assertEqual(verdict('独立负责问卷发放', 'responsibility'), 'thick')
        self.assertEqual(verdict('负责3个班级的排课', 'responsibility'), 'thick')

    def test_action_three_levels(self):
        self.assertEqual(verdict('设计问卷题目', 'action'), 'thin')
        self.assertEqual(verdict('写代码', 'action'), 'thin')
        self.assertEqual(verdict('使用工具', 'action'), 'thin')
        self.assertEqual(verdict('通过工具处理了一下', 'action'), 'band')
        self.assertEqual(verdict('通过问卷收集了200份反馈', 'action'), 'thick')
        self.assertEqual(verdict('先整理名单再逐个回访', 'action'), 'thick')
        self.assertEqual(verdict('回访了10位客户', 'action'), 'thick')


class AuxiliaryThicknessTests(unittest.TestCase):
    def test_context(self):
        self.assertEqual(verdict('公司项目', 'context'), 'thin')
        self.assertEqual(verdict('因为教务排课冲突而重新设计流程', 'context'), 'thick')

    def test_evidence(self):
        for text in ('有数据', '有反馈', '有问卷'):
            with self.subTest(text=text):
                self.assertEqual(verdict(text, 'evidence'), 'thin')
        for text in ('回收了50份问卷', '留存了实验记录'):
            with self.subTest(text=text):
                self.assertEqual(verdict(text, 'evidence'), 'thick')

    def test_tech(self):
        self.assertEqual(verdict('用了一些工具', 'tech'), 'thin')
        self.assertEqual(verdict('用了软件', 'tech'), 'thin')
        self.assertEqual(verdict('Python + SQLite', 'tech'), 'thick')

    def test_result(self):
        self.assertEqual(verdict('完成了', 'result'), 'thin')
        self.assertEqual(verdict('做完了', 'result'), 'thin')
        self.assertEqual(verdict('提交了最终报告', 'result'), 'thick')

    def test_non_experience_slots_stay_thick(self):
        for slot in ('details', 'strength', 'preference', 'confirm'):
            with self.subTest(slot=slot):
                self.assertEqual(verdict('随便', slot), 'thick')


class DualSourceTests(unittest.TestCase):
    def test_quote_can_make_a_thin_fact_thick(self):
        result = judge('销售额提升40%', 'effect', ['销售额从80万提高到110万'])
        self.assertEqual(result.verdict, 'thick')
        self.assertEqual(result.source, 'quote')
        self.assertIn('BASELINE', {element for element, _, _ in result.anchors})
        self.assertTrue(all(source == 'quote' for _, _, source in result.anchors))

    def test_fact_thick_wins_over_quote(self):
        result = judge('投诉率从5%降到2%', 'effect', ['效果还行'])
        self.assertEqual((result.verdict, result.source), ('thick', 'fact'))

    def test_missing_is_the_union_of_sources(self):
        result = judge('销售额提升40%', 'effect', ['效果不错'])
        self.assertIn('BASELINE', result.missing)
        self.assertIn('OBSERVABLE', result.missing)

    def test_band_only_downgrades_with_overlay(self):
        result = judge('负责整体协调', 'responsibility')
        self.assertEqual(result.verdict, 'band')
        self.assertEqual(effective(result, 'f1', {}), 'thick')
        self.assertEqual(effective(result, 'f1', {'f1': 'thin'}), 'thin')
        self.assertEqual(effective(result, 'f1', {'f1': 'thick'}), 'thick')

    def test_effective_never_upgrades_thin(self):
        result = judge('效果不错', 'effect')
        self.assertEqual(effective(result, 'f1', {'f1': 'thick'}), 'thin')


if __name__ == '__main__':
    unittest.main()
