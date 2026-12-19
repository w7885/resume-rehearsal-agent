"""Focused beta unit tests: conservative budget and feedback redaction."""
import unittest

from app import db
from app.agent_budget import ProjectBudget
from app.feedback_privacy import redact
from test_db import temporary_directory


class BetaBudgetUnitTests(unittest.TestCase):
    def setUp(self):
        self.directory = temporary_directory()
        self.root = self.directory.__enter__()
        self.addCleanup(self.directory.__exit__, None, None, None)
        self.path = self.root / 'beta-budget.sqlite'
        with db.database(self.path) as connection:
            connection.executescript('''
                CREATE TABLE agent_state(
                    session_id TEXT, scope TEXT, key TEXT, doc_json TEXT
                );
                CREATE TABLE model_budget_accounts(
                    budget_id TEXT PRIMARY KEY,
                    limit_cents INTEGER NOT NULL,
                    spent_cents INTEGER NOT NULL DEFAULT 0,
                    imported_legacy_cents INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE model_budget_reservations(
                    reservation_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    reserved_cents INTEGER NOT NULL,
                    actual_cents INTEGER,
                    status TEXT NOT NULL
                );
            ''')

    def test_unknown_cost_charges_reserved_upper_bound_once(self):
        budget = ProjectBudget(self.path, 'run-unknown', 100)
        self.assertTrue(budget.reserve_request('web-request-1', 30))

        first = budget.settle_request('web-request-1', None)
        again = budget.settle_request('web-request-1', None)

        self.assertEqual(first, {
            'reservationId': 'web-request-1',
            'status': 'unknown',
            'chargedCents': 30,
        })
        self.assertEqual(again, first)
        status = budget.status()
        self.assertEqual(
            (status['spentCents'], status['reservedCents'], status['remainingCents']),
            (30, 0, 70),
        )

    def test_reservation_is_rejected_when_upper_bound_exceeds_remaining(self):
        budget = ProjectBudget(self.path, 'run-limit', 100)
        self.assertTrue(budget.reserve_request('web-request-1', 70))
        self.assertFalse(budget.reserve_request('web-request-2', 31))
        self.assertTrue(budget.reserve_request('web-request-3', 30))
        self.assertEqual(budget.status()['reservedCents'], 100)


class FeedbackRedactionUnitTests(unittest.TestCase):
    def test_masks_multiple_identifiers_and_keeps_ordinary_feedback(self):
        text = ('邮箱 a.b+c@example.com，手机 +86 13900139000，备用 13800138000，'
                '身份证 11010120000101123X，订单号 12345678。')
        expected = ('邮箱 [邮箱]，手机 [手机号]，备用 [手机号]，'
                    '身份证 [身份证号]，订单号 12345678。')
        self.assertEqual(redact(text), expected)
        self.assertEqual(redact(expected), expected)

    def test_does_not_mask_short_numbers_or_landline(self):
        text = '整理了 8 条反馈，订单 12345678，座机 010-12345678。'
        self.assertEqual(redact(text), text)


if __name__ == '__main__':
    unittest.main()
