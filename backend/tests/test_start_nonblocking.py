"""Analysis preparation must yield the loop and never launch after cancellation."""
import asyncio
from contextvars import copy_context
import json
import threading
import unittest
from unittest.mock import patch

from app.db import database
from app.repository import RepositoryError, RequestContext
from test_api import request_asgi
import test_agent_integration as integration


class StartPreparationTests(unittest.TestCase):
    for _name in ('setUp','request','version','material','chat','send','count','ready'):
        locals()[_name] = getattr(integration.AgentIntegrationTests, _name)

    def payload(self, session, user, key='prepare'):
        return {'requestId':key,'userMessageId':user['messageId'],
                'expectedStateRevision':self.version(session['sessionId'])}

    def test_slow_start_keeps_health_responsive(self):
        session, user = self.ready()
        payload = self.payload(session, user)
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        original = self.host.repo._check_context
        main_thread = threading.get_ident()
        worker_threads = []
        def slow(connection, context):
            if context.expected_state_revision is not None and context.run_id is None:
                worker_threads.append(threading.get_ident())
                entered.set()
                try:
                    release.wait(2)
                finally:
                    finished.set()
            return original(connection, context)
        async def check():
            pending = asyncio.create_task(request_asgi(self.app, 'POST', f"/api/sessions/{session['sessionId']}/runs", data=payload))
            try:
                while not entered.is_set():
                    await asyncio.sleep(0.001)
                self.assertFalse(finished.is_set(), 'The loop only resumed after synchronous database work finished')
                health = await request_asgi(self.app, 'GET', '/api/health')
                self.assertEqual(health['status'], 200)
                self.assertFalse(finished.is_set(), 'Health was delayed by analysis preparation')
            finally:
                release.set()
                response = await pending
            self.assertEqual(response['status'], 200, response)
            self.assertNotIn(main_thread, worker_threads)
        with patch.object(self.host.repo, '_check_context', slow):
            self.runner.run(check())

    def test_duplicate_requests_register_one_runtime_on_main_thread(self):
        from app.agent_host import Runtime
        session, user = self.ready()
        payload = self.payload(session, user)
        main_thread = threading.get_ident()
        created_on = []
        original = Runtime.__init__
        def init(runtime, *args):
            created_on.append(threading.get_ident())
            original(runtime, *args)
        async def check():
            results = await asyncio.gather(*(self.host.start_async(session['sessionId'], payload) for _ in range(3)))
            self.assertEqual(sum(created for _,created in results), 1)
            self.assertEqual(len({row['root_run_id'] for row,_ in results}), 1)
        with patch.object(Runtime, '__init__', init):
            self.runner.run(check())
        self.assertEqual(created_on, [main_thread])
        self.assertEqual(self.count('agent_run_requests'), 1)
        self.assertEqual(self.count('model_budget_reservations'), 0)
        self.assertFalse(self.host.preparations)
        self.assertFalse(self.host.start_gates)

    def test_cancel_before_commit_rolls_back_and_never_registers_runtime(self):
        session, user = self.ready()
        payload = self.payload(session, user)
        entered, release = threading.Event(), threading.Event()
        original = self.host.repo._check_context
        before = self.count('runs')
        def slow(connection, context):
            if context.expected_state_revision is not None and context.run_id is None:
                entered.set()
                self.assertTrue(release.wait(3))
            return original(connection, context)
        async def check():
            task = asyncio.create_task(self.host.start_async(session['sessionId'], payload))
            try:
                while not entered.is_set():
                    await asyncio.sleep(0.001)
                task.cancel()
            finally:
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        with patch.object(self.host.repo, '_check_context', slow), patch.object(self.host, '_register_start') as register:
            self.runner.run(check())
        register.assert_not_called()
        self.assertEqual(self.count('runs'), before)
        self.assertEqual(self.count('agent_run_requests'), 0)
        self.assertEqual(self.count('model_budget_reservations'), 0)
        self.assertFalse(self.host.active)
        self.assertFalse(self.host.preparations)

    def test_cancel_after_commit_persists_terminal_result_and_preserves_input(self):
        session, user = self.ready()
        payload = self.payload(session, user)
        entered, release = threading.Event(), threading.Event()
        original = self.host._prepare_start
        before = {t:self.count(t) for t in ('messages','draft_blocks','source_blocks')}
        def committed(*args, **kwargs):
            prepared = original(*args, **kwargs)
            entered.set()
            self.assertTrue(release.wait(3))
            return prepared
        async def check():
            task = asyncio.create_task(self.host.start_async(session['sessionId'], payload))
            try:
                while not entered.is_set():
                    await asyncio.sleep(0.001)
                task.cancel()
                await asyncio.sleep(0)
                task.cancel()  # A second cancellation must not abandon the DB worker.
            finally:
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        with patch.object(self.host, '_prepare_start', committed), patch.object(self.host, '_register_start') as register:
            self.runner.run(check())
        register.assert_not_called()
        snapshot = self.host.snapshot(session['sessionId'], payload['requestId'])
        self.assertEqual((snapshot['status'],snapshot['outcome']), ('interrupted','client_disconnected'))
        self.assertEqual(snapshot['events'][-1]['type'], 'done')
        for table,count in before.items():
            self.assertEqual(self.count(table), count)
        self.assertFalse(self.host.active)
        self.assertFalse(self.host.preparations)
        self.assertFalse(self.host.start_gates)

    def test_changed_input_is_rechecked_before_runtime_registration(self):
        import app.agent_start as preparation
        session, user = self.ready()
        payload = self.payload(session, user)
        original = preparation._validate
        def changed(host, context):
            self.service.repository.save_message(RequestContext(context.session_id), '构造更新后的原始信息。')
            return original(host, context)
        with patch.object(preparation, '_validate', changed), patch.object(self.host, '_register_start') as register:
            with self.assertRaises(RepositoryError) as caught:
                self.runner.run(self.host.start_async(session['sessionId'], payload))
        self.assertEqual(caught.exception.code, 'stale_state')
        register.assert_not_called()
        self.assertEqual(self.host.snapshot(session['sessionId'], payload['requestId'])['outcome'], 'stale_state')
        self.assertFalse(self.host.active)
        self.assertEqual(self.count('model_budget_reservations'), 0)

    def test_worker_preserves_foreign_account_rejection(self):
        from app.auth import current_user
        session, user = self.ready()
        payload = self.payload(session, user)
        marker = current_user.set('synthetic-foreign-account')
        try:
            with self.assertRaises(RepositoryError) as caught:
                self.runner.run(self.host.start_async(session['sessionId'], payload), context=copy_context())
        finally:
            current_user.reset(marker)
        self.assertEqual(caught.exception.code, 'session_not_found')
        self.assertEqual(self.count('agent_run_requests'), 0)
        self.assertFalse(self.host.active)

    def test_http_disconnect_during_preparation_cannot_start_model(self):
        session, user = self.ready()
        payload = self.payload(session, user)
        entered, release = threading.Event(), threading.Event()
        original = self.host.repo._check_context
        body = json.dumps(payload).encode()
        scope={'type':'http','asgi':{'version':'3.0','spec_version':'2.4'},'http_version':'1.1',
               'scheme':'http','method':'POST','path':f"/api/sessions/{session['sessionId']}/runs",'query_string':b'',
               'headers':[(b'host',b'127.0.0.1:3001'),(b'content-type',b'application/json'),(b'content-length',str(len(body)).encode())]}
        def slow(connection, context):
            if context.expected_state_revision is not None and context.run_id is None:
                entered.set()
                self.assertTrue(release.wait(3))
            return original(connection, context)
        async def check():
            delivered = False
            disconnected = asyncio.Event()
            responses=[]
            async def receive():
                nonlocal delivered
                if not delivered:
                    delivered=True
                    return {'type':'http.request','body':body,'more_body':False}
                await disconnected.wait()
                return {'type':'http.disconnect'}
            async def send(message):
                responses.append(message)
            task = asyncio.create_task(self.app(scope,receive,send))
            try:
                while not entered.is_set():
                    await asyncio.sleep(0.001)
                disconnected.set()
                await asyncio.sleep(0.08)
            finally:
                release.set()
            await asyncio.wait_for(task, 3)
            status=next(r['status'] for r in responses if r['type']=='http.response.start')
            self.assertEqual(status, 409)
        with patch.object(self.host.repo, '_check_context', slow), patch.object(self.host, '_register_start') as register:
            self.runner.run(check())
        register.assert_not_called()
        self.assertEqual(self.count('agent_run_requests'), 0)
        self.assertFalse(self.host.active)

    def test_send_failure_before_stream_task_starts_closes_prepared_request(self):
        session, user = self.ready()
        body = json.dumps(self.payload(session,user)).encode()
        scope={'type':'http','asgi':{'version':'3.0','spec_version':'2.4'},'http_version':'1.1',
               'scheme':'http','method':'POST','path':f"/api/sessions/{session['sessionId']}/runs",'query_string':b'',
               'headers':[(b'host',b'127.0.0.1:3001'),(b'content-type',b'application/json'),(b'content-length',str(len(body)).encode())]}
        async def check():
            delivered=False
            async def receive():
                nonlocal delivered
                if not delivered:
                    delivered=True
                    return {'type':'http.request','body':body,'more_body':False}
                await asyncio.Event().wait()
            async def send(message):
                raise OSError('synthetic transport failed before response headers')
            with self.assertRaises(Exception):
                await self.app(scope,receive,send)
        self.runner.run(check())
        self.assertFalse(self.host.active)
        saved=self.host.snapshot(session['sessionId'],'prepare')
        self.assertEqual(saved['status'],'interrupted')
        self.assertEqual(saved['events'][-1]['type'],'done')
