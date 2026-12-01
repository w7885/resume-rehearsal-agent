"""The narrow review can only downgrade band facts, and only with a verified span."""
import asyncio
import unittest

from app.agent.thickness import review_band


class FakeCompletion:
    def __init__(self, data):
        self.data = data


def run(items, data):
    async def call(**kwargs):
        return FakeCompletion(data)
    return asyncio.run(review_band(items, call))


ITEMS = [
    {"fact_id": "f1", "slot": "responsibility",
     "statement": "负责整体协调", "quotes": ["我负责协调各方"]},
    {"fact_id": "f2", "slot": "action",
     "statement": "通过工具处理了一下", "quotes": []},
]


class ReviewBandTests(unittest.TestCase):
    def test_verified_span_keeps_thick(self):
        overlay = run(ITEMS, {"results": [
            {"fact_id": "f1", "verdict": "thick", "span": "协调各方"},
            {"fact_id": "f2", "verdict": "thin", "span": None},
        ]})
        self.assertEqual(overlay, {"f1": "thick", "f2": "thin"})

    def test_unverified_span_becomes_thin(self):
        overlay = run(ITEMS, {"results": [
            {"fact_id": "f1", "verdict": "thick", "span": "设计问卷"},
        ]})
        self.assertEqual(overlay, {"f1": "thin", "f2": "thin"})

    def test_malformed_payload_makes_everything_thin(self):
        self.assertEqual(run(ITEMS, {"results": "nope"}),
                         {"f1": "thin", "f2": "thin"})

    def test_missing_rows_are_treated_as_thin(self):
        self.assertEqual(run(ITEMS, {"results": []}),
                         {"f1": "thin", "f2": "thin"})

    def test_transport_error_propagates(self):
        async def boom(**kwargs):
            raise RuntimeError("timeout")
        with self.assertRaises(RuntimeError):
            asyncio.run(review_band(ITEMS, boom))


from app.agent.loop import run_loop
from app.agent.memory import ExperienceDoc, Fact, Question, save_experience
from app.agent.store import InMemoryStateStore
from app.agent.ports import DraftBlock, SourceText
from app.agent.llm import LLMError
from fakes import FakeRepo

SESSION = 's_review'


class ReviewLLM:
    def __init__(self):
        self.decide_calls = 0

    async def decide(self, **kwargs):
        self.decide_calls += 1
        return type('C', (), {'data': {'action': 'propose_change', 'tool': 'propose_change',
                                       'args': {}}, 'prompt_tokens': 1,
                              'completion_tokens': 1, 'cost_cents': 1})

    async def complete_json(self, **kwargs):
        raise LLMError('llm_unavailable', 'timeout', True)


class ReviewWiringTests(unittest.TestCase):
    def test_failed_review_warns_once_and_still_asks(self):
        repo = FakeRepo(session_id=SESSION, experience_order=['p1'],
                        current_focus_id='p1',
                        sources=[SourceText(source_id='resume', kind='resume',
                                            text='参与接口测试。')],
                        draft_blocks=[DraftBlock(block_id='p1', experience_id='p1',
                                                 markdown='参与接口测试。')])
        store = InMemoryStateStore()
        doc = ExperienceDoc(experience_id='p1', seq=1, kind='project',
                            title='构造项目', raw_text='参与接口测试。',
                            block_id='p1', block_revision=1)
        doc.questions.append(Question(id='q1', slot='responsibility',
                                      text='你负责哪部分？', fingerprint='q1',
                                      outcome='answered'))
        doc.facts.append(Fact(id='f1', slot='responsibility',
                              statement='负责整体协调',
                              created_at='2026-01-01T00:00:00Z'))
        save_experience(store, SESSION, doc, None)
        llm = ReviewLLM()
        result = asyncio.run(run_loop(
            run_id='r', session_id=SESSION, repo=repo, store=store,
            llm=llm, focus_experience_id='p1'))
        warnings = [e for e in result.events
                    if e.type == 'warning' and e.payload.get('code') == 'thickness_review_failed']
        self.assertEqual(len(warnings), 1)
        self.assertIn(result.outcome, {'waiting_user', 'limited'})


if __name__ == '__main__':
    unittest.main()
