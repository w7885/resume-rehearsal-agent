"""Isolated feedback persistence and ownership checks; no external services."""
import json
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import patch
import unittest

from app import db, feedback
from app.auth import current_identity
from test_db import temporary_directory


class MessageFeedbackTests(unittest.TestCase):
    def setUp(self):
        self.directory = temporary_directory()
        self.root = self.directory.__enter__()
        self.addCleanup(self.directory.__exit__, None, None, None)
        self.path = self.root / 'feedback.sqlite'
        with db.database(self.path) as c:
            c.executescript('''CREATE TABLE sessions(session_id TEXT PRIMARY KEY,owner_user_id TEXT);
                CREATE TABLE messages(session_id TEXT,message_id TEXT,role TEXT,content TEXT);
                CREATE TABLE user_feedback(id TEXT PRIMARY KEY,submitter_id TEXT,submitter_email TEXT,
                    category TEXT,description TEXT,message_context_json TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
                INSERT INTO sessions VALUES ('s1','owner'),('s2','other');
                INSERT INTO messages VALUES ('s1','a1','assistant','完整助手回复'),('s2','a2','assistant','他人的回复'),('s1','u1','user','用户原话');''')
        token=current_identity.set(SimpleNamespace(id='owner',email='synthetic@example.test'))
        self.addCleanup(current_identity.reset,token)
        self.request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(active_database_path=self.path)))
        self.postgres=patch.object(feedback,'is_postgres',return_value=True)
        self.postgres.start();self.addCleanup(self.postgres.stop)

    def payload(self, **changes):
        return feedback.FeedbackInput.model_validate({'submissionId':str(uuid4()),'category':'suggestion','description':'没有说明限制',
            'messageContext':{'sessionId':'s1','messageId':'a1','rating':'bad','excerpt':'助手回复'},**changes})

    def submit(self, body):
        return feedback.submit_feedback(self.request,body)

    def test_snapshot_and_exact_retry_do_not_duplicate(self):
        body=self.payload()
        self.assertEqual(self.submit(body).status_code,201)
        self.assertEqual(self.submit(body).status_code,201)
        with db.database(self.path) as c:
            rows=c.execute('SELECT * FROM user_feedback').fetchall()
        self.assertEqual(len(rows),1)
        self.assertEqual(json.loads(rows[0]['message_context_json'])['content'],'助手回复')
        self.assertEqual(json.loads(rows[0]['message_context_json'])['storageScope'],'excerpt')
        self.assertEqual(self.submit(body.model_copy(update={'description':'不同内容'})).status_code,409)

    def test_foreign_missing_and_user_targets_are_rejected_without_write(self):
        for session,message in [('s2','a2'),('s1','missing'),('s1','u1')]:
            body=self.payload(messageContext={'sessionId':session,'messageId':message,'rating':'good'})
            self.assertEqual(self.submit(body).status_code,404)
        with db.database(self.path) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM user_feedback').fetchone()[0],0)

    def test_general_feedback_remains_compatible(self):
        body=self.payload(messageContext=None)
        self.assertEqual(self.submit(body).status_code,201)
        self.assertEqual(self.submit(body).status_code,201)

    def test_no_excerpt_does_not_snapshot_full_reply_and_forged_excerpt_is_rejected(self):
        body = self.payload(messageContext={'sessionId':'s1','messageId':'a1','rating':'bad'})
        self.assertEqual(self.submit(body).status_code, 201)
        with db.database(self.path) as c:
            row = c.execute('SELECT message_context_json FROM user_feedback').fetchone()
        self.assertEqual(json.loads(row[0])['content'], '')
        forged = self.payload(messageContext={'sessionId':'s1','messageId':'a1','rating':'bad','excerpt':'不属于原回复'})
        self.assertEqual(self.submit(forged).status_code, 422)

    def test_obvious_personal_identifiers_are_masked_before_storage(self):
        from app.feedback_privacy import redact
        self.assertEqual(redact('联系 a+b@example.test，13800138000，11010120000101123X'), '联系 [邮箱]，[手机号]，[身份证号]')
        body = self.payload(description='联系 13800138000')
        self.assertEqual(self.submit(body).status_code, 201)
        with db.database(self.path) as c:
            row = c.execute('SELECT description,submitter_email FROM user_feedback').fetchone()
        self.assertEqual(tuple(row), ('联系 [手机号]', '[邮箱]'))

    def test_legacy_unmasked_description_retries_without_duplication(self):
        body = self.payload(description='联系 13800138000')
        self.assertEqual(self.submit(body).status_code, 201)
        with db.database(self.path) as c:
            c.execute('UPDATE user_feedback SET description=? WHERE id=?', ('联系 13800138000', body.submissionId))
        self.assertEqual(self.submit(body).status_code, 201)
        with db.database(self.path) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM user_feedback').fetchone()[0], 1)

    def test_blank_description_and_forged_snapshot_are_rejected(self):
        from pydantic import ValidationError
        for changes in ({'description':'  '},{'messageContext':{'sessionId':'s1','messageId':'a1','rating':'good','content':'伪造正文'}}):
            with self.assertRaises(ValidationError):self.payload(**changes)
