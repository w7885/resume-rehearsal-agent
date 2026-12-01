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


if __name__ == '__main__':
    unittest.main()
