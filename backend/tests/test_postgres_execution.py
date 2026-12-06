"""Real isolated PostgreSQL execution ownership; no model or cloud calls."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from app.db import database, transaction, initialize_database
from app.main import create_app
from app.postgres_execution_owner import (
    CURRENT_EXECUTION, PostgresExecutionOwner, execution_scope, check_dispatch,
)
from app.repository import RepositoryError, RequestContext
from test_api import request_asgi
from test_postgres import URL, isolated_database
from test_db import temporary_directory


@unittest.skipUnless(URL, 'Execution ownership requires isolated real PostgreSQL.')
class PostgresExecutionTests(unittest.TestCase):
    def setUp(self):
        self.path = isolated_database()

    def terminate_owner(self, app):
        # Only the lock session created by this test, never arbitrary users/PIDs.
        owner = app.state.execution_owner
        self.assertEqual(owner.target, URL)
        with database(self.path) as c:
            self.assertTrue(c.execute('SELECT pg_terminate_backend(?)', (owner.pid,)).fetchone()[0])

    def assert_fenced(self, call):
        with self.assertRaises(RepositoryError) as caught:
            call()
        self.assertEqual(caught.exception.code, 'execution_unavailable')

    async def runtime(self, app, *, start=True):
        response = await request_asgi(app, 'POST', '/api/chat/sessions', data={'requestId':'new-chat'})
        self.assertEqual(response['status'], 201, response)
        session = response['json']['data']
        sid = session['sessionId']
        response = await request_asgi(app, 'POST', f'/api/sessions/{sid}/chat/messages', data={
            'requestId':'message','expectedStateRevision':session['stateRevision'],
            'content':'构造材料，整理了反馈。','attachmentIds':[],
        })
        self.assertEqual(response['status'], 201, response)
        message = response['json']['data']['message']
        host = app.state.agent_host
        host.client_factory = lambda *args: None
        revision = host.repo.get_session(RequestContext(sid))['stateRevision']
        if not start:
            return sid, message['messageId'], revision
        row, _ = host.start(sid, {'requestId':'analyze','userMessageId':message['messageId'],'expectedStateRevision':revision})
        return host.active[(sid, row['request_id'])]

    def test_duplicate_start_preserves_running_task_and_budget(self):
        async def exercise():
            first = create_app(self.path)
            async with first.router.lifespan_context(first):
                with database(self.path) as c:
                    c.execute("INSERT INTO sessions(session_id,direction,status) VALUES ('s','synthetic','running')")
                    c.execute("INSERT INTO runs(run_id,session_id,generation,input_state_revision,resume_generation,status) VALUES ('r','s',1,1,1,'running')")
                    c.execute("INSERT INTO model_budget_reservations(reservation_id,run_id,reserved_cents,status) VALUES ('cost','r',5,'reserved')")
                second = create_app(self.path)
                with self.assertRaises(RuntimeError):
                    async with second.router.lifespan_context(second):
                        pass
                with database(self.path) as c:
                    self.assertEqual(c.execute("SELECT status FROM runs WHERE run_id='r'").fetchone()[0], 'running')
                    self.assertEqual(c.execute("SELECT status FROM model_budget_reservations WHERE reservation_id='cost'").fetchone()[0], 'reserved')
        asyncio.run(exercise())

    def test_lock_loss_fences_runtime_and_budget_before_heartbeat_and_after_takeover(self):
        async def exercise():
            app = create_app(self.path)
            async with app.router.lifespan_context(app):
                runtime = await self.runtime(app)
                runtime._emit('progress', {'message':'synthetic progress'})
                budget = app.state.agent_host.budget(runtime.context.run_id)
                self.assertTrue(await budget.reserve(5))
                self.terminate_owner(app)
                self.assertFalse(app.state.execution_owner.lost, 'test must beat heartbeat')
                self.assert_fenced(lambda: runtime._emit('progress', {'message':'late'}))
                self.assert_fenced(lambda: runtime._reply('late reply'))
                self.assert_fenced(lambda: runtime.finish('done', 'completed', check=False))
                self.assert_fenced(lambda: runtime._continue())
                from app.agent_state import GuardedStateStore
                self.assert_fenced(lambda: GuardedStateStore(runtime).put(runtime.sid, 'session', 'late-state', {'value':1}, None))
                self.assert_fenced(lambda: budget.reserve_request('late-cost', 5))
                self.assert_fenced(lambda: app.state.business_service.create_chat_session({'requestId':'late-session'}))
                await budget.close_unknown()
                self.assertEqual(budget.pending, [])
                with database(self.path) as c:
                    self.assertEqual(c.execute('SELECT status FROM model_budget_reservations').fetchone()[0], 'reserved')
                    count = c.execute('SELECT count(*) FROM agent_stream_events').fetchone()[0]
                    self.assertEqual(count, 1)
                other = create_app(self.path)
                async with other.router.lifespan_context(other):
                    self.assertGreater(other.state.execution_owner.binding.token.epoch, runtime.execution_binding.token.epoch)
                    self.assert_fenced(lambda: runtime.finish('failed', 'late', check=False))
                    self.assert_fenced(lambda: budget.settle_request('late-cost', 0))
                    with database(self.path) as c:
                        self.assertEqual(tuple(c.execute('SELECT status,actual_cents FROM model_budget_reservations').fetchone()), ('unknown',5))
                        self.assertEqual(c.execute("SELECT spent_cents FROM model_budget_accounts").fetchone()[0], 5)
                again = create_app(self.path)
                async with again.router.lifespan_context(again):
                    with database(self.path) as c:
                        self.assertEqual(c.execute('SELECT spent_cents FROM model_budget_accounts').fetchone()[0], 5)
        asyncio.run(exercise())

    def test_recovery_failure_rolls_back_epoch_and_releases_lock(self):
        async def exercise():
            app = create_app(self.path)
            with patch('app.agent_host.AgentHost.recover', side_effect=RuntimeError('synthetic recovery failure')):
                with self.assertRaisesRegex(RuntimeError, 'synthetic recovery failure'):
                    async with app.router.lifespan_context(app):
                        pass
            with database(self.path) as c:
                self.assertEqual(c.execute('SELECT count(*) FROM execution_owner').fetchone()[0], 0)
            good = create_app(self.path)
            async with good.router.lifespan_context(good):
                self.assertEqual(good.state.execution_owner.binding.token.epoch, 1)
                with self.assertRaises(RuntimeError):
                    good.state.execution_owner.claim(lambda connection: None)
        asyncio.run(exercise())

    def test_init_failure_releases_session_and_normal_restart_advances_epoch(self):
        async def exercise():
            broken = create_app(self.path)
            with patch('app.main.initialize_database', side_effect=RuntimeError('synthetic initialization failure')):
                with self.assertRaisesRegex(RuntimeError, 'synthetic initialization failure'):
                    async with broken.router.lifespan_context(broken):
                        pass
            app = create_app(self.path)
            async with app.router.lifespan_context(app):
                token = app.state.execution_owner.binding.token
                repo = app.state.business_service.repository
            with repo._connection_scope() as c:
                self.assertEqual(c.execute('SELECT count(*) FROM execution_owner').fetchone()[0], 1)
            self.assert_fenced(lambda: app.state.business_service.create_chat_session({'requestId':'closed'}))
            again = create_app(self.path)
            async with again.router.lifespan_context(again):
                self.assertGreater(again.state.execution_owner.binding.token.epoch, token.epoch)
        asyncio.run(exercise())

    def test_threads_inherit_token_and_unsafe_autocommit_or_wrong_target_are_rejected(self):
        async def exercise():
            app = create_app(self.path)
            async with app.router.lifespan_context(app):
                binding = app.state.execution_owner.binding
                with execution_scope(binding):
                    self.assertIs(await asyncio.to_thread(CURRENT_EXECUTION.get), binding)
                    with database(self.path) as c:
                        self.assert_fenced(lambda: c.execute("INSERT INTO sessions(session_id,direction) VALUES ('bad','bad')"))
                    with database(self.path+'?application_name=wrong-target') as c:
                        with self.assertRaises(RepositoryError):
                            with transaction(c):
                                pass
                # A bound service cannot become a maintenance writer merely
                # because a direct call was made without an HTTP ContextVar.
                self.terminate_owner(app)
                self.assertIsNone(CURRENT_EXECUTION.get())
                self.assert_fenced(lambda: app.state.business_service.create_chat_session({'requestId':'missing-context'}))
        asyncio.run(exercise())

    def test_heartbeat_cancels_active_tasks_and_http_returns_503(self):
        async def exercise():
            from types import SimpleNamespace
            app = create_app(self.path)
            async with app.router.lifespan_context(app):
                started = asyncio.Event()
                async def work():
                    started.set()
                    await asyncio.Event().wait()
                task = asyncio.create_task(work())
                runtime = SimpleNamespace(task=task, cancel_reason=None)
                app.state.agent_host.active['synthetic'] = runtime
                await started.wait()
                self.terminate_owner(app)
                await asyncio.wait_for(app.state.execution_owner.watch(app.state.agent_host, interval=0.001), 5)
                await asyncio.gather(task, return_exceptions=True)
                self.assertTrue(task.cancelled())
                self.assertEqual(runtime.cancel_reason, 'execution_unavailable')
                health = await request_asgi(app, 'GET', '/api/health')
                self.assertEqual(health['status'], 503)
                self.assertEqual(health['json']['error']['code'], 'execution_unavailable')
        asyncio.run(exercise())

    def test_model_dispatch_after_lock_loss_does_not_call_transport(self):
        async def exercise():
            from app.agent.llm import DeepSeekClient, LLMSettings
            from unittest.mock import AsyncMock
            app = create_app(self.path)
            async with app.router.lifespan_context(app):
                transport = AsyncMock()
                client = DeepSeekClient(LLMSettings(api_key='synthetic'), client=transport)
                self.terminate_owner(app)
                with execution_scope(app.state.execution_owner.binding):
                    with self.assertRaises(RepositoryError):
                        await client._post({})
                transport.post.assert_not_called()
        asyncio.run(exercise())

    def test_lost_execution_does_not_block_verified_account_or_history_reads(self):
        async def exercise():
            from test_auth import SETTINGS, IDENTITY_A, IDENTITY_B
            with patch('app.auth.RemoteSettings.from_environment', return_value=SETTINGS):
                app = create_app(self.path)
            async with app.router.lifespan_context(app):
                async def request(method, path, *, data=None, identity=IDENTITY_A):
                    with patch('app.auth.verify_user', return_value=identity):
                        return await request_asgi(app, method, path, data=data, headers={
                            'host': SETTINGS.public_host, 'authorization':'Bearer synthetic',
                        })
                created = await request('POST', '/api/chat/sessions', data={'requestId':'verified-history'})
                self.assertEqual(created['status'], 201, created)
                sid = created['json']['data']['sessionId']
                self.terminate_owner(app)
                app.state.execution_owner.lost = True
                profile = await request('GET', '/api/me')
                self.assertEqual(profile['status'], 200, profile)
                self.assertEqual(profile['json']['id'], IDENTITY_A.id)
                history = await request('GET', '/api/sessions')
                self.assertEqual(history['status'], 200, history)
                self.assertIn(sid, [r['sessionId'] for r in history['json']['data']])
                other = await request('GET', '/api/sessions', identity=IDENTITY_B)
                self.assertEqual(other['status'], 200, other)
                self.assertEqual(other['json']['data'], [])
                denied = await request_asgi(app, 'GET', '/api/me', headers={'host':SETTINGS.public_host})
                self.assertEqual(denied['status'], 401)
                invalid = await request('GET', '/api/me', identity=None)
                self.assertEqual(invalid['status'], 401)
                mutation = await request('POST', '/api/chat/sessions', data={'requestId':'must-not-create'})
                self.assertEqual(mutation['status'], 503, mutation)
                self.assertEqual(mutation['json']['error']['code'], 'execution_unavailable')
                budget = await request('GET', f'/api/sessions/{sid}/budget')
                self.assertEqual(budget['status'], 503, budget)
                health = await request_asgi(app, 'GET', '/api/health', headers={'host':SETTINGS.public_host})
                self.assertEqual(health['status'], 503)
        asyncio.run(exercise())

    def test_lost_owner_stream_has_terminal_identity_without_saving_stale_events(self):
        async def exercise():
            from app.agent_host import Runtime
            from test_agent_integration import FakeClient
            app = create_app(self.path)
            async with app.router.lifespan_context(app):
                sid, mid, revision = await self.runtime(app, start=False)
                app.state.agent_host.client_factory = lambda runtime, budget: FakeClient(runtime)
                started, release = asyncio.Event(), asyncio.Event()
                async def paused(runtime, turn):
                    started.set()
                    await release.wait()
                    return False
                with patch.object(Runtime, '_materials', paused):
                    request = asyncio.create_task(request_asgi(app, 'POST', f'/api/sessions/{sid}/runs', data={
                        'requestId':'stream-loss','userMessageId':mid,'expectedStateRevision':revision,
                    }))
                    try:
                        await asyncio.wait_for(started.wait(), 5)
                        self.terminate_owner(app)
                    finally:
                        release.set()
                    response = await asyncio.wait_for(request, 5)
                self.assertEqual(response['status'], 200)
                events = [json.loads(p.split('data: ',1)[1]) for p in response['body'].decode().split('\n\n') if 'data: ' in p]
                self.assertEqual([e['type'] for e in events[-2:]], ['error','done'])
                self.assertEqual(events[-2]['payload']['code'], 'execution_unavailable')
                self.assertEqual(events[-1]['payload']['outcome'], 'interrupted')
                last = 0
                for event in events:
                    self.assertEqual((event['sessionId'],event['requestId']), (sid,'stream-loss'))
                    self.assertIsInstance(event['runId'], str)
                    self.assertGreater(event['generation'], 0)
                    self.assertGreater(event['sequence'], last)
                    last = event['sequence']
                with database(self.path) as c:
                    self.assertEqual(c.execute("SELECT count(*) FROM agent_stream_events WHERE payload_json LIKE '%execution_unavailable%'").fetchone()[0], 0)
                self.assertFalse(app.state.agent_host.active)
        asyncio.run(exercise())

    def test_process_crash_releases_dedicated_session_for_takeover(self):
        script = '''
import sys
from pathlib import Path
from app.postgres_execution_owner import PostgresExecutionOwner
with PostgresExecutionOwner(sys.argv[1]) as owner:
    owner.claim(lambda connection: None)
    Path(sys.argv[2]).write_text(str(owner.pid), encoding='utf-8')
    sys.stdin.read()
'''
        with temporary_directory() as root:
            ready = root / 'owner-ready'
            child = subprocess.Popen(
                [sys.executable,'-c',script,self.path,str(ready)],
                cwd=Path(__file__).resolve().parents[1],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
            )
            try:
                deadline = time.monotonic()+10
                while not ready.exists() and child.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(ready.exists(), 'owner child did not become ready')
                pid = int(ready.read_text(encoding='utf-8'))
                with self.assertRaises(RuntimeError):
                    with PostgresExecutionOwner(self.path):
                        pass
                child.kill()
                child.wait(timeout=5)
                deadline = time.monotonic()+5
                while time.monotonic() < deadline:
                    with database(self.path) as c:
                        alive = c.execute("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE pid=? AND locktype='advisory')", (pid,)).fetchone()[0]
                    if not alive:
                        break
                    time.sleep(0.01)
                self.assertFalse(alive, 'crashed owner still holds a lock')
                with PostgresExecutionOwner(self.path) as replacement:
                    replacement.claim(lambda connection: None)
            finally:
                if child.poll() is None:
                    child.kill()
                child.communicate(timeout=5)

    def test_v19_upgrade_preserves_data_and_keeps_owner_table_private(self):
        from app import postgres_schema
        with database(self.path) as c:
            c.execute('DROP SCHEMA resume_app CASCADE')
            with patch.object(postgres_schema, 'POSTGRES_MIGRATIONS', postgres_schema.POSTGRES_MIGRATIONS[:-1]):
                self.assertEqual(initialize_database(c)['schemaVersion'], 19)
            c.execute("INSERT INTO sessions(session_id,direction) VALUES ('legacy','synthetic')")
            self.assertEqual(initialize_database(c)['schemaVersion'], 20)
            self.assertEqual(initialize_database(c)['schemaVersion'], 20)
            self.assertEqual(c.execute("SELECT direction FROM sessions WHERE session_id='legacy'").fetchone()[0], 'synthetic')
            self.assertTrue(c.execute("SELECT relrowsecurity FROM pg_class WHERE oid='resume_app.execution_owner'::regclass").fetchone()[0])
            self.assertEqual(c.execute("SELECT count(*) FROM information_schema.role_table_grants WHERE table_schema='resume_app' AND table_name='execution_owner' AND grantee='PUBLIC'").fetchone()[0], 0)

    def test_old_write_transaction_commits_before_replacement_claim(self):
        async def exercise():
            app = create_app(self.path)
            async with app.router.lifespan_context(app):
                binding = app.state.execution_owner.binding
                entered, release, claiming = threading.Event(), threading.Event(), threading.Event()
                with database(self.path) as c:
                    c.execute("INSERT INTO sessions(session_id,direction) VALUES ('s','before')")
                def old_write():
                    with execution_scope(binding), database(self.path) as c, transaction(c):
                        entered.set()
                        if not release.wait(5):
                            raise AssertionError('test did not release transaction')
                        c.execute("UPDATE sessions SET direction='committed' WHERE session_id='s'")
                def replace():
                    with PostgresExecutionOwner(self.path) as owner:
                        claiming.set()
                        owner.claim(lambda c: None)
                        return owner.binding.token.epoch
                with ThreadPoolExecutor(2) as pool:
                    writing = pool.submit(old_write)
                    try:
                        self.assertTrue(entered.wait(5))
                        self.terminate_owner(app)
                        takeover = pool.submit(replace)
                        self.assertTrue(claiming.wait(5))
                        from app.postgres import WRITE_LOCK
                        deadline = time.monotonic()+3
                        blocked = False
                        while time.monotonic() < deadline:
                            with database(self.path) as c:
                                blocked = c.execute("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND classid=? AND objid=? AND NOT granted)", (WRITE_LOCK >> 32, WRITE_LOCK & 0xffffffff)).fetchone()[0]
                            if blocked:
                                break
                            time.sleep(0.01)
                        self.assertTrue(blocked, 'takeover must wait for old write transaction')
                    finally:
                        release.set()
                    writing.result(timeout=5)
                    self.assertGreater(takeover.result(timeout=5), binding.token.epoch)
                with database(self.path) as c:
                    self.assertEqual(c.execute("SELECT direction FROM sessions WHERE session_id='s'").fetchone()[0], 'committed')
                with execution_scope(binding):
                    self.assert_fenced(check_dispatch)
        asyncio.run(exercise())
