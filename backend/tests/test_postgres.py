"""Real PostgreSQL regression, opt in with an isolated local test database.

Run: python -m unittest discover -s tests -p test_postgres.py -v
RESUME_TEST_POSTGRES_URL must point at a disposable resume_test_* database.
The runner truncates ONLY that database's resume_app schema between cases.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
import sqlite3
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from app import db
from app.agent_budget import ProjectBudget
from app.repository import Repository, RequestContext
from app.material_tools import MaterialTools
from test_db import seed_fixture, temporary_directory


URL = os.environ.get('RESUME_TEST_POSTGRES_URL', '')


def isolated_database():
    parsed = urlsplit(URL)
    if parsed.scheme not in {'postgres', 'postgresql'} or parsed.hostname not in {'127.0.0.1', 'localhost'} or not parsed.path.startswith('/resume_test_') or parsed.query:
        raise RuntimeError('PostgreSQL tests require an explicitly isolated local resume_test_* database.')
    with db.database(URL) as c:
        db.initialize_database(c)
        with db.transaction(c):
            names = db.check_database(c)['tables']
            names = [name for name in names if name != 'schema_version']
            c.execute('TRUNCATE ' + ','.join('"'+name+'"' for name in names) + ' RESTART IDENTITY CASCADE')
    return URL


def setup_repository(self):
    self.directory = temporary_directory()
    self.root = self.directory.__enter__()
    self.addCleanup(self.directory.__exit__, None, None, None)
    self.path = isolated_database()
    with db.database(self.path) as c:
        self.session_id = seed_fixture(c)
    self.repo = Repository(self.path)
    self.context = RequestContext(self.session_id)
    self.tools = MaterialTools(self.repo, self.context)


def setup_api(self):
    from app.main import create_app
    self.temp = temporary_directory()
    self.root = self.temp.__enter__()
    self.addCleanup(self.temp.__exit__, None, None, None)
    self.path = isolated_database()
    self.runner = asyncio.Runner()
    self.addCleanup(self.runner.close)
    self.app = create_app(self.path)
    self.lifecycle = self.app.router.lifespan_context(self.app)
    self.runner.run(self.lifecycle.__aenter__())
    self.addCleanup(lambda: self.runner.run(self.lifecycle.__aexit__(None, None, None)))
    self.sequence = 0


def setup_web(self):
    from app.business_service import BusinessService
    self.path = isolated_database()
    with db.database(self.path) as c:
        self.sid = seed_fixture(c)
    self.repo = Repository(self.path)
    self.service = BusinessService(self.repo)
    self.user = RequestContext(self.sid)


def install_failure_trigger(test, table):
    """PostgreSQL equivalent of SQLite RAISE(ABORT), only in the test DB."""
    if test.path != URL or table not in {'suggestion_sources', 'request_log'}:
        raise AssertionError('Failure injection must stay inside the isolated test database.')
    def cleanup():
        with db.database(test.path) as connection, db.transaction(connection):
            connection.execute('DROP TRIGGER app_test_failure ON ' + table)
            connection.execute('DROP FUNCTION app_test_failure()')
    with db.database(test.path) as connection, db.transaction(connection):
        connection.execute("""CREATE FUNCTION app_test_failure() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'do-not-expose-private-sql' USING ERRCODE='23514'; END;
            $$""")
        connection.execute('CREATE TRIGGER app_test_failure BEFORE INSERT ON ' + table +
                           ' FOR EACH ROW EXECUTE FUNCTION app_test_failure()')
    test.addCleanup(cleanup)


def repository_sql(self, statement, parameters=()):
    if statement.startswith('CREATE TRIGGER fail_reference '):
        install_failure_trigger(self, 'suggestion_sources')
        return []
    import test_repository
    return test_repository.RepositoryTests.sql(self, statement, parameters)


def request_log_failure(self):
    session = self.new_session()
    install_failure_trigger(self, 'request_log')
    result = self.message(session, '不应部分保存')
    self.assert_error(result, 503, 'storage_failed')
    self.assertNotIn(b'do-not-expose', result['body'])
    self.assertEqual(self.count('messages'), 0)
    self.assertEqual(self.count('source_blocks'), 0)
    self.assertEqual(self.version(session['sessionId']), 1)


@unittest.skipUnless(URL, 'Real PostgreSQL requires RESUME_TEST_POSTGRES_URL; SQLite is not a substitute.')
class PostgresProtectionTests(unittest.TestCase):
    def setUp(self):
        self.path = isolated_database()

    def test_account_profile_upgrade_preserves_existing_owner_and_supports_uuid_upsert(self):
        from app import postgres_schema
        from app.main import create_app
        from test_api import request_asgi
        from test_auth import IDENTITY_A, IDENTITY_B, SETTINGS, USER_A

        # isolated_database() restricts this to a disposable local test DB.
        with db.database(self.path) as c:
            c.execute('DROP SCHEMA resume_app CASCADE')
            with patch.object(postgres_schema, 'POSTGRES_MIGRATIONS', postgres_schema.POSTGRES_MIGRATIONS[:16]):
                self.assertEqual(db.initialize_database(c)['schemaVersion'], 16)
            c.execute("INSERT INTO sessions(session_id,direction,owner_user_id) VALUES ('legacy','old',?)", (USER_A,))
            with patch.object(postgres_schema, 'POSTGRES_MIGRATIONS', postgres_schema.POSTGRES_MIGRATIONS[:17]):
                self.assertEqual(db.initialize_database(c)['schemaVersion'], 17)
            self.assertEqual(db.initialize_database(c)['schemaVersion'], postgres_schema.POSTGRES_MIGRATIONS[-1][0])
            self.assertEqual(db.initialize_database(c)['schemaVersion'], postgres_schema.POSTGRES_MIGRATIONS[-1][0])
            self.assertEqual(c.execute("SELECT owner_user_id FROM sessions WHERE session_id='legacy'").fetchone()[0], USER_A)

        async def exercise():
            with patch('app.auth.RemoteSettings.from_environment', return_value=SETTINGS):
                app = create_app(self.path)
            async with app.router.lifespan_context(app):
                async def request(method, *, identity=IDENTITY_A, data=None):
                    with patch('app.auth.verify_user', return_value=identity):
                        response = await request_asgi(app, method, '/api/me', headers={
                            'host': SETTINGS.public_host, 'authorization': 'Bearer synthetic',
                        }, data=data)
                    self.assertEqual(response['status'], 200, response)
                    return response['json']
                self.assertEqual((await request('GET'))['displayName'], '')
                await request('PATCH', data={'displayName': '第一次'})
                await request('PATCH', data={'displayName': '第二次'})
                self.assertEqual((await request('GET'))['displayName'], '第二次')
                self.assertEqual((await request('GET', identity=IDENTITY_B))['displayName'], '')
        asyncio.run(exercise())

    def test_feedback_submission_privacy_and_atomic_history(self):
        from uuid import uuid4
        from app.main import create_app
        from test_api import request_asgi
        from test_auth import IDENTITY_A, IDENTITY_B, SETTINGS

        async def exercise():
            with patch('app.auth.RemoteSettings.from_environment', return_value=SETTINGS):
                app = create_app(self.path)
            async with app.router.lifespan_context(app):
                async def request(method, path, *, identity=IDENTITY_A, data=None):
                    with patch('app.auth.verify_user', return_value=identity):
                        return await request_asgi(app, method, path, headers={
                            'host': SETTINGS.public_host, 'authorization': 'Bearer synthetic',
                        }, data=data)

                feedback_id = str(uuid4())
                item = {'submissionId': feedback_id, 'category': 'bug', 'description': '测试反馈'}
                listing = '/api/admin/feedback?category=bug&status=pending'
                path = '/api/admin/feedback/' + feedback_id
                change = {'status': 'resolved', 'note': '已核对', 'revision': 0}
                self.assertEqual((await request('POST', '/api/feedback', identity=IDENTITY_B,
                                                data={**item, 'submitterId': IDENTITY_A.id}))['status'], 422)
                self.assertEqual((await request('POST', '/api/feedback', identity=IDENTITY_B, data=item))['status'], 201)
                self.assertEqual((await request('POST', '/api/feedback', identity=IDENTITY_B, data=item))['status'], 201)
                self.assertEqual((await request('POST', '/api/feedback', data=item))['status'], 409)
                self.assertEqual((await request('GET', listing, identity=IDENTITY_B))['status'], 403)
                self.assertEqual((await request('GET', path, identity=IDENTITY_B))['status'], 403)
                self.assertEqual((await request('PATCH', path, identity=IDENTITY_B, data=change))['status'], 403)
                rows = (await request('GET', listing))['json']['items']
                self.assertEqual([row['id'] for row in rows], [feedback_id])
                self.assertNotIn('submitterEmail', rows[0])
                self.assertEqual((await request('GET', path))['json']['submitterEmail'], '[邮箱]')

                with db.database(self.path) as c:
                    c.execute('ALTER TABLE feedback_history ADD CONSTRAINT reject_test_note CHECK (note <> \'已核对\')')
                try:
                    self.assertEqual((await request('PATCH', path, data=change))['status'], 503)
                    after_failure = (await request('GET', path))['json']
                    self.assertEqual((after_failure['status'], after_failure['note'], after_failure['history']),
                                     ('pending', '', []))
                finally:
                    with db.database(self.path) as c:
                        c.execute('ALTER TABLE feedback_history DROP CONSTRAINT reject_test_note')
                saved = (await request('PATCH', path, data=change))['json']
                self.assertEqual(saved['status'], 'resolved')
                self.assertEqual(saved['history'][0]['actorId'], IDENTITY_A.id)
                self.assertTrue(saved['history'][0]['changedAt'])
                self.assertEqual((await request('PATCH', path, data=change))['status'], 409)
                self.assertEqual((await request('GET', listing))['json']['items'], [])
                reopened = await request('PATCH', path, data={**change, 'status': 'pending', 'revision': 1})
                self.assertEqual(reopened['json']['status'], 'pending')

        asyncio.run(exercise())

    def test_message_feedback_retry_snapshot_and_account_isolation(self):
        from uuid import uuid4
        from app.main import create_app
        from test_api import request_asgi
        from test_auth import IDENTITY_A, IDENTITY_B, SETTINGS

        async def exercise():
            with patch('app.auth.RemoteSettings.from_environment', return_value=SETTINGS):
                app = create_app(self.path)
            async with app.router.lifespan_context(app):
                async def request(method, path, *, identity=IDENTITY_B, data=None):
                    with patch('app.auth.verify_user', return_value=identity):
                        return await request_asgi(app, method, path, headers={
                            'host': SETTINGS.public_host, 'authorization': 'Bearer synthetic',
                        }, data=data)

                session = (await request('POST', '/api/chat/sessions', data={'requestId': 'feedback-session'}))['json']['data']
                sid = session['sessionId']
                with db.database(self.path) as connection, db.transaction(connection):
                    connection.execute("INSERT INTO messages(message_id,session_id,role,content) VALUES ('feedback-reply',?,'assistant','构造回复全文')", (sid,))
                item = {'submissionId': str(uuid4()), 'category': 'suggestion', 'description': '需要说明限制',
                        'messageContext': {'sessionId': sid, 'messageId': 'feedback-reply', 'rating': 'bad', 'excerpt': '回复全文'}}
                self.assertEqual((await request('POST', '/api/feedback', identity=IDENTITY_A, data=item))['status'], 404)
                self.assertEqual((await request('POST', '/api/feedback', data=item))['status'], 201)
                self.assertEqual((await request('POST', '/api/feedback', data=item))['status'], 201)
                self.assertEqual((await request('POST', '/api/feedback', data={**item, 'description': '不同说明'}))['status'], 409)
                path = '/api/admin/feedback/' + item['submissionId']
                self.assertEqual((await request('GET', path))['status'], 403)
                deleted = await request('DELETE', '/api/sessions/' + sid, data={
                    'requestId': 'delete-feedback-session', 'expectedStateRevision': session['stateRevision'], 'confirmed': True})
                self.assertEqual(deleted['status'], 200, deleted)
                self.assertEqual((await request('POST', '/api/feedback', data=item))['status'], 201)
                saved = (await request('GET', path, identity=IDENTITY_A))['json']
                self.assertEqual(saved['messageContext']['content'], '回复全文')
                from datetime import datetime, timedelta, timezone
                now = datetime.now(timezone.utc)
                with db.database(self.path) as connection:
                    connection.execute('UPDATE user_feedback SET created_at=? WHERE id=?', (now-timedelta(days=30), item['submissionId']))
                    connection.execute("INSERT INTO feedback_history(feedback_id,revision,actor_id,old_status,new_status,note) VALUES (?,1,?,'pending','resolved','旧记录')",
                                       (item['submissionId'], IDENTITY_A.id))
                with patch('app.feedback.cutoff', return_value=now-timedelta(days=30)):
                    with db.database(self.path) as connection:
                        connection.execute('UPDATE user_feedback SET created_at=? WHERE id=?', (now-timedelta(days=30)+timedelta(microseconds=1), item['submissionId']))
                    self.assertEqual((await request('GET', path, identity=IDENTITY_A))['status'], 200)
                    with db.database(self.path) as connection:
                        connection.execute('UPDATE user_feedback SET created_at=? WHERE id=?', (now-timedelta(days=30), item['submissionId']))
                    self.assertEqual((await request('GET', path, identity=IDENTITY_A))['status'], 404)
                    self.assertEqual((await request('PATCH', path, identity=IDENTITY_A,
                                                   data={'status':'resolved','note':'不应更新','revision':0}))['status'], 404)
                    self.assertEqual((await request('GET', '/api/admin/feedback', identity=IDENTITY_A))['json']['items'], [])
                second = (await request('POST', '/api/chat/sessions', data={'requestId':'second-feedback-session'}))['json']['data']
                with db.database(self.path) as connection:
                    connection.execute("INSERT INTO messages(message_id,session_id,role,content) VALUES ('second-feedback-reply',?,'assistant','联系 a@example.test，13800138000')", (second['sessionId'],))
                second_item = {**item, 'submissionId':str(uuid4()), 'description':'联系 13800138000',
                               'messageContext':{'sessionId':second['sessionId'],'messageId':'second-feedback-reply','rating':'good','excerpt':'联系 [邮箱]，[手机号]'}}
                self.assertEqual((await request('POST','/api/feedback',data=second_item))['status'], 201)
                forged = {**second_item, 'submissionId':str(uuid4()), 'messageContext':{**second_item['messageContext'],'excerpt':'伪造片段'}}
                self.assertEqual((await request('POST','/api/feedback',data=forged))['status'], 422)
                with db.database(self.path, read_only=True) as connection:
                    row = connection.execute('SELECT description,message_context_json FROM user_feedback WHERE id=?', (second_item['submissionId'],)).fetchone()
                    self.assertEqual(row['description'], '联系 [手机号]')
                    self.assertNotIn('13800138000', row['message_context_json'])
                    self.assertNotIn('a@example.test', row['message_context_json'])
                deletion = {'requestId':'delete-linked-feedback','expectedStateRevision':second['stateRevision'],'confirmed':True,'deleteFeedback':True}
                self.assertEqual((await request('DELETE','/api/sessions/'+second['sessionId'],identity=IDENTITY_A,data=deletion))['status'], 404)
                with db.database(self.path) as connection:
                    connection.execute("ALTER TABLE request_log ADD CONSTRAINT feedback_delete_rollback CHECK (request_id <> 'delete-linked-feedback')")
                try:
                    self.assertEqual((await request('DELETE','/api/sessions/'+second['sessionId'],data=deletion))['status'], 503)
                    with db.database(self.path, read_only=True) as connection:
                        self.assertEqual(connection.execute('SELECT count(*) FROM user_feedback WHERE id=?',(second_item['submissionId'],)).fetchone()[0],1)
                        self.assertEqual(connection.execute('SELECT count(*) FROM sessions WHERE session_id=?',(second['sessionId'],)).fetchone()[0],1)
                finally:
                    with db.database(self.path) as connection:
                        connection.execute('ALTER TABLE request_log DROP CONSTRAINT feedback_delete_rollback')
                self.assertEqual((await request('DELETE','/api/sessions/'+second['sessionId'],data=deletion))['status'], 200)
                self.assertEqual((await request('DELETE','/api/sessions/'+second['sessionId'],data=deletion))['status'], 200)
                with db.database(self.path) as connection:
                    self.assertEqual(connection.execute('SELECT count(*) FROM user_feedback WHERE id=?',(second_item['submissionId'],)).fetchone()[0],0)
                    connection.execute('DELETE FROM user_feedback WHERE created_at<=?', (now-timedelta(days=30),))
                    self.assertEqual(connection.execute('SELECT count(*) FROM feedback_history').fetchone()[0],0)
                with db.database(self.path, read_only=True) as connection:
                    self.assertEqual(connection.execute('SELECT count(*) FROM user_feedback').fetchone()[0], 0)
                    self.assertEqual(connection.execute('SELECT count(*) FROM messages WHERE session_id=?', (sid,)).fetchone()[0], 0)
        asyncio.run(exercise())

    def test_admin_overview_and_account_lookup(self):
        from datetime import date
        from uuid import uuid4
        from app.main import create_app
        from test_api import request_asgi
        from test_auth import IDENTITY_A, IDENTITY_B, SETTINGS

        async def exercise():
            with patch('app.auth.RemoteSettings.from_environment', return_value=SETTINGS):
                app = create_app(self.path)
            async with app.router.lifespan_context(app):
                async def request(method, path, *, identity=IDENTITY_A, data=None):
                    with patch('app.auth.verify_user', return_value=identity):
                        return await request_asgi(app, method, path, headers={
                            'host': SETTINGS.public_host, 'authorization': 'Bearer synthetic',
                        }, data=data)

                overview = '/api/admin/overview'
                lookup = '/api/admin/accounts/lookup'
                self.assertEqual((await request('GET', overview, identity=IDENTITY_B))['status'], 403)
                self.assertEqual((await request('POST', lookup, identity=IDENTITY_B,
                                                data={'email': 'verified@example.test'}))['status'], 403)
                self.assertEqual((await request('POST', lookup, data={'email': 'verified@example.test'}))['status'], 503)
                with db.database(self.path) as c:
                    c.execute('CREATE SCHEMA auth')
                try:
                    with db.database(self.path) as c:
                        c.execute('CREATE TABLE auth.users (email TEXT, created_at TIMESTAMPTZ, email_confirmed_at TIMESTAMPTZ)')
                        for email, created, verified in [
                            ('older@example.test', '2026-10-29T15:59:59Z', None),
                            ('previous@example.test', '2026-10-29T16:00:00Z', None),
                            ('lastprevious@example.test', '2026-11-05T15:59:59Z', None),
                            ('verified@example.test', '2026-11-05T16:00:00Z', '2026-11-13T00:00:00Z'),
                            ('unverified@example.test', '2026-11-12T15:59:59Z', None),
                            ('today@example.test', '2026-11-12T16:00:00Z', None),
                        ]:
                            c.execute('INSERT INTO auth.users VALUES (?, ?, ?)', (email, created, verified))
                    hit = await request('POST', lookup, data={'email': ' VERIFIED@EXAMPLE.TEST '})
                    self.assertEqual(hit['status'], 200)
                    self.assertEqual(set(hit['json']), {'email', 'createdAt', 'emailVerified'})
                    self.assertTrue(hit['json']['emailVerified'])
                    unverified = await request('POST', lookup, data={'email': 'unverified@example.test'})
                    self.assertFalse(unverified['json']['emailVerified'])
                    self.assertEqual((await request('POST', lookup, data={'email': 'missing@example.test'}))['status'], 404)
                    self.assertEqual((await request('POST', lookup, data={'email': 'verified'}))['status'], 422)

                    item_id = str(uuid4())
                    with db.database(self.path) as c:
                        c.execute('''INSERT INTO user_feedback (id, submitter_id, submitter_email, category, description, created_at)
                                     VALUES (?, ?, ?, 'bug', 'Old feedback', CURRENT_TIMESTAMP)''',
                                  (item_id, IDENTITY_B.id, IDENTITY_B.email))
                    with patch('app.admin.beijing_today', return_value=date(2026, 11, 13)):
                        payload = (await request('GET', overview))['json']
                        self.assertEqual(payload['totalRegistrations'], 6)
                        self.assertEqual(payload['recentRegistrations'], 2)
                        self.assertEqual(payload['emailVerification'], {'verified': 1, 'unverified': 1})
                        for name, first in [('recent', '2026-11-06'), ('previous', '2026-10-30')]:
                            days = payload['registrations'][name]
                            self.assertEqual(days[0]['date'], first)
                            self.assertEqual([day['count'] for day in days], [1, 0, 0, 0, 0, 0, 1])
                        self.assertEqual(payload['feedback'], {'pending': 1, 'in_progress': 0, 'resolved': 0})
                        self.assertEqual((await request('PATCH', '/api/admin/feedback/' + item_id,
                                                        data={'status': 'resolved', 'note': '', 'revision': 0}))['status'], 200)
                        updated = (await request('GET', overview))['json']
                        self.assertEqual(updated['feedback'], {'pending': 0, 'in_progress': 0, 'resolved': 1})
                        self.assertEqual((await request('GET', '/api/admin/feedback?status=pending'))['json']['items'], [])
                    with patch('app.admin.beijing_today', return_value=date(2026, 12, 1)):
                        payload = (await request('GET', overview))['json']
                        self.assertEqual(payload['recentRegistrations'], 0)
                        self.assertEqual(payload['emailVerification'], {'verified': 0, 'unverified': 0})
                        self.assertEqual(payload['feedback']['resolved'], 1)
                finally:
                    with db.database(self.path) as c:
                        c.execute('DROP TABLE IF EXISTS auth.users')
                        c.execute('DROP SCHEMA auth')

        asyncio.run(exercise())

    def test_budget_concurrency_and_idempotent_unknown_settlement(self):
        def reserve(index):
            return ProjectBudget(self.path, 'run', 100).reserve_request('cost-'+str(index), 60)
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(reserve, range(6)))
        self.assertEqual(sum(results), 1)
        budget = ProjectBudget(self.path, 'run', 100)
        rid = 'cost-'+str(results.index(True))
        self.assertEqual(budget.settle_request(rid)['chargedCents'], 60)
        self.assertEqual(budget.settle_request(rid, 0)['chargedCents'], 60)
        self.assertEqual(budget.status()['spentCents'], 60)
        self.assertEqual(budget.status()['reservedCents'], 0)

    def test_state_store_uses_same_transaction_and_revision_contract(self):
        from app.agent.state_sqlite import SqliteStateStore
        from app.agent.store import StaleState
        sid = Repository(self.path).create_session('构造岗位')['sessionId']
        store = SqliteStateStore(self.path)
        self.assertEqual(store.put(sid, 'session', 'key', {'value': 1}, None), 1)
        with self.assertRaises(StaleState):
            store.put(sid, 'session', 'key', {'value': 2}, None)
        self.assertEqual(store.put(sid, 'session', 'key', {'value': 2}, 1), 2)
        self.assertEqual(store.get(sid, 'session', 'key').doc, {'value': 2})

    def test_read_only_connection_rejects_write(self):
        with db.database(self.path, read_only=True) as c:
            with self.assertRaises(sqlite3.Error):
                c.execute("INSERT INTO sessions(session_id,direction) VALUES ('forbidden','test')")

    def test_constraint_drift_refused_and_transaction_rolls_back(self):
        with db.database(self.path) as c:
            with self.assertRaises(db.SchemaError), db.transaction(c):
                c.execute('ALTER TABLE source_blocks DISABLE TRIGGER sources_immutable')
                db.check_database(c)
            from app.postgres_schema import POSTGRES_MIGRATIONS
            self.assertEqual(db.check_database(c)['schemaVersion'], POSTGRES_MIGRATIONS[-1][0])

    def test_deferred_fk_failure_rolls_back_all_writes(self):
        with db.database(self.path) as c:
            with self.assertRaises(sqlite3.IntegrityError), db.transaction(c):
                c.execute("INSERT INTO sessions(session_id,direction) VALUES ('rollback','test')")
                c.execute("""INSERT INTO source_blocks(source_id,source_revision,session_id,message_id,role,text,origin_json)
                    VALUES ('missing-ref',1,'rollback','missing','supplement','test','{}')""")
            self.assertEqual(c.execute('SELECT count(*) FROM sessions').fetchone()[0], 0)


def load_tests(loader, tests, pattern):
    import test_stream_keepalive
    import test_route_nonblocking
    import test_start_nonblocking
    import test_conversation_batch
    import test_award_supplement
    if not URL:
        return tests
    import test_repository, test_api, test_proposal_snapshot, test_web_storage, test_agent_integration, test_auth
    # Preserve existing business assertions. SQLite-only trigger syntax gets
    # native PostgreSQL failure injection; local-file/SQLite-upgrade cases stay
    # in the SQLite suite, rather than being counted as PostgreSQL coverage.
    cases = [
        (test_repository.RepositoryTests, setup_repository, {'test_storage_failure_is_not_a_successful_empty_result'}),
        (test_api.ApiTests, setup_api, set()),
        (test_proposal_snapshot.SnapshotPersistenceTests, setup_api, set()),
        (test_web_storage.WebStorageTests, setup_web, {'test_v12_upgrade_defaults_old_sessions_off_and_preserves_all_business_rows'}),
        (test_agent_integration.BudgetIntegrationTests, setup_api, set()),
        (test_stream_keepalive.StreamKeepaliveTests, setup_api, set()),
        (test_route_nonblocking.RouteReadTests, setup_api, set()),
        (test_start_nonblocking.StartPreparationTests, setup_api, set()),
        (test_conversation_batch.ConversationBatchTests, setup_api, set()),
        (test_conversation_batch.AssistantBatchTests, setup_api, set()),
        (test_award_supplement.AwardHostTests, setup_api, set()),
    ]
    for base, setup, exclude in cases:
        overrides = {'setUp': setup}
        if base is test_repository.RepositoryTests:
            overrides['sql'] = repository_sql
        elif base is test_api.ApiTests:
            overrides['test_request_log_failure_rolls_back_message_source_and_revision'] = request_log_failure
        cls = type('Postgres'+base.__name__, (base,), overrides)
        for name in loader.getTestCaseNames(cls):
            if name not in exclude:
                tests.addTest(cls(name))
    auth_cls = type('PostgresAuthenticationTests', (test_auth.AuthenticationTests,),
                    {'database_path': lambda self, root: isolated_database()})
    tests.addTests(loader.loadTestsFromTestCase(auth_cls))
    return tests
