"""Conversation attachment reads: bounded queries and unchanged response contract."""
import unittest

from app import db
from app.auth import current_user
from app.chat_service import message_view
from app.repository import Repository, RepositoryError, RequestContext
import test_chat
import test_assistant_replies


class CountingConnection:
    def __init__(self, connection):
        self.connection = connection
        self.statements = []

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def execute(self, sql, *args):
        self.statements.append(sql)
        return self.connection.execute(sql, *args)


class ConversationBatchTests(unittest.TestCase):
    setUp = test_chat.ChatTests.setUp
    request = test_chat.ChatTests.request
    version = test_chat.ChatTests.version
    material = test_chat.ChatTests.material
    chat = test_chat.ChatTests.chat
    send = test_chat.ChatTests.send

    def read_counted(self, session):
        with db.database(self.path, read_only=True) as connection:
            connection.execute('BEGIN')
            counted = CountingConnection(connection)
            try:
                result = Repository(self.path, _connection=counted).get_conversation(
                    RequestContext(session['sessionId']))
                statements = list(counted.statements)
            finally:
                connection.rollback()
        return result, statements

    def assert_attachment_queries(self, statements, expected):
        queries = [sql for sql in statements if 'FROM chat_message_attachments' in sql]
        total = sum(sql.lstrip().upper().startswith('SELECT') for sql in statements)
        print(f'attachment queries={len(queries)}, reader SELECTs={total}', flush=True)
        self.assertEqual(len(queries), expected)

    def test_fifty_text_messages_use_one_attachment_lookup(self):
        session = self.chat()
        with db.database(self.path) as connection, db.transaction(connection):
            for index in range(50):
                connection.execute("""INSERT INTO messages(message_id,session_id,role,content,input_channel)
                    VALUES (?,?,'user',?,'chat')""",
                    (f'batch-{index}', session['sessionId'], f'原话 {index}'))
        result, statements = self.read_counted(session)
        self.assertEqual([m['content'] for m in result['messages']], [f'原话 {i}' for i in range(50)])
        self.assertEqual([m['sequence'] for m in result['messages']], list(range(1, 51)))
        self.assertTrue(all(m['attachments'] == [] for m in result['messages']))
        self.assert_attachment_queries(statements, 1)

    def test_empty_conversation_needs_no_attachment_lookup(self):
        result, statements = self.read_counted(self.chat())
        self.assertEqual(result['messages'], [])
        self.assertEqual(result['materials'], [])
        self.assert_attachment_queries(statements, 0)

    def test_order_reuse_history_and_single_message_contract(self):
        session = self.chat()
        first = self.material(session, text='第一份', role='unknown', request_id='a')['json']['data']['material']
        second = self.material(session, text='第二份', role='unknown', request_id='b')['json']['data']['material']
        with db.database(self.path) as connection, db.transaction(connection):
            connection.execute('UPDATE attachments SET parse_report_json=? WHERE attachment_id=?',
                               ('{"warnings": ["构造解析提示"]}', first['materialId']))
        ids = [second['materialId'], first['materialId']]
        saved = self.send(session, '附件顺序', ids)['json']['data']['message']
        self.send(session, '重复引用', [first['materialId']], request_id='second')
        result, statements = self.read_counted(session)
        self.assertEqual(result['messages'][0], saved)
        self.assertEqual([a['materialId'] for a in result['messages'][0]['attachments']], ids)
        # Response objects must remain independent for repeated attachments.
        result['messages'][0]['attachments'][1]['name'] = '仅修改本处'
        result['messages'][0]['attachments'][1]['parseReport']['warnings'].append('仅修改本处')
        self.assertNotEqual(result['messages'][1]['attachments'][0]['name'], '仅修改本处')
        self.assertEqual(result['messages'][1]['attachments'][0]['parseReport']['warnings'], ['构造解析提示'])
        self.assertTrue(all(a['name'] != '仅修改本处' for a in result['materials']))
        self.assert_attachment_queries(statements, 1)
        with db.database(self.path) as connection, db.transaction(connection):
            connection.execute("UPDATE attachments SET use_status='history' WHERE attachment_id=?", (first['materialId'],))
            connection.execute("UPDATE messages SET use_status='history' WHERE session_id=?", (session['sessionId'],))
        result, _ = self.read_counted(session)
        with db.database(self.path, read_only=True) as connection:
            connection.execute('BEGIN')
            try:
                repo = Repository(self.path, _connection=connection)
                current = connection.execute('SELECT * FROM sessions WHERE session_id=?', (session['sessionId'],)).fetchone()
                legacy = [message_view(repo, connection, row, current, index) for index, row in enumerate(
                    connection.execute('SELECT * FROM messages WHERE session_id=? ORDER BY rowid', (session['sessionId'],)), 1)]
                self.assertEqual(result['messages'], legacy)
            finally:
                connection.rollback()
        self.assertTrue(result['messages'][0]['historical'])
        self.assertFalse(result['messages'][1]['attachments'][0]['current'])
        self.assertNotIn('originalData', result['materials'][0])

    def test_other_session_and_account_cannot_leak_attachments(self):
        first, second = self.chat('first'), self.chat('second')
        attachment = self.material(second, role='unknown')['json']['data']['material']
        self.send(second, '另一会话', [attachment['materialId']])
        self.send(first, '当前会话', request_id='first-message')
        result, _ = self.read_counted(first)
        self.assertEqual(result['materials'], [])
        self.assertEqual(result['messages'][0]['attachments'], [])
        token = current_user.set('synthetic-other-account')
        try:
            with self.assertRaises(RepositoryError) as raised:
                self.read_counted(second)
            self.assertEqual(raised.exception.code, 'session_not_found')
        finally:
            current_user.reset(token)


class AssistantBatchTests(unittest.TestCase):
    setUp = test_assistant_replies.AssistantReplyTests.setUp
    request = test_assistant_replies.AssistantReplyTests.request
    version = test_assistant_replies.AssistantReplyTests.version
    material = test_assistant_replies.AssistantReplyTests.material
    chat = test_assistant_replies.AssistantReplyTests.chat
    send = test_assistant_replies.AssistantReplyTests.send
    run_context = test_assistant_replies.AssistantReplyTests.run_context
    setup_case = test_assistant_replies.AssistantReplyTests.setup_case
    save = test_assistant_replies.AssistantReplyTests.save
    read_counted = ConversationBatchTests.read_counted

    def compare_single_reads(self, session, result):
        with db.database(self.path, read_only=True) as connection:
            connection.execute('BEGIN')
            counted = CountingConnection(connection)
            try:
                repo = Repository(self.path, _connection=counted)
                current = connection.execute('SELECT * FROM sessions WHERE session_id=?', (session['sessionId'],)).fetchone()
                expected = [message_view(repo, counted, row, current, index) for index, row in enumerate(
                    connection.execute('SELECT * FROM messages WHERE session_id=? ORDER BY rowid', (session['sessionId'],)), 1)]
                self.assertEqual(result['messages'], expected)
                return counted.statements
            finally:
                connection.rollback()

    def test_fifty_assistant_replies_batch_display_lookups(self):
        session, user, context, _ = self.setup_case()
        for index in range(50):
            self.save(context, user, request_id=f'reply-{index}')
        result, statements = self.read_counted(session)
        previous = self.compare_single_reads(session, result)
        metadata = lambda queries: sum('SELECT * FROM assistant_messages WHERE' in sql for sql in queries)
        citations = lambda queries: sum('JOIN assistant_external_references' in sql for sql in queries)
        self.assertEqual((metadata(previous), citations(previous)), (50, 50))
        self.assertEqual((metadata(statements), citations(statements)), (1, 1))
        print('50 assistant replies: metadata/citation lookups 100 -> 2', flush=True)

    def test_question_state_remains_equal_after_reply_and_generation_change(self):
        session, user, context, _ = self.setup_case()
        self.save(context, user, kind='question')
        result, _ = self.read_counted(session)
        self.compare_single_reads(session, result)
        self.assertEqual(result['messages'][-1]['assistant']['questionState'], 'awaiting_reply')
        self.send(session, '补充本轮回答', request_id='answer')
        result, _ = self.read_counted(session)
        self.compare_single_reads(session, result)
        self.assertEqual(result['messages'][-2]['assistant']['questionState'], 'reply_saved')
        with db.database(self.path) as connection, db.transaction(connection):
            connection.execute('UPDATE sessions SET current_resume_generation=current_resume_generation+1 WHERE session_id=?',
                               (session['sessionId'],))
        result, _ = self.read_counted(session)
        self.compare_single_reads(session, result)
        self.assertEqual(result['messages'][-2]['assistant']['questionState'], 'history')

    def test_missing_metadata_stays_none_and_other_session_is_not_loaded(self):
        session, user, context, _ = self.setup_case()
        self.save(context, user)
        other = self.chat('other')
        with db.database(self.path) as connection, db.transaction(connection):
            connection.execute("INSERT INTO messages(message_id,session_id,role,content) VALUES ('legacy-reply',?,'assistant','旧回复')",
                               (other['sessionId'],))
        result, statements = self.read_counted(other)
        self.compare_single_reads(other, result)
        self.assertIsNone(result['messages'][0]['assistant'])
        self.assertFalse(any('JOIN assistant_external_references' in sql for sql in statements))
