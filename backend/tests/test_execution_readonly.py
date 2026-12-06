"""An unavailable executor must not masquerade as an account-auth failure."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from starlette.responses import JSONResponse
from app.auth import RemoteAccessGuard, current_user
from app.postgres_execution_owner import ExecutionOwnershipMiddleware, CURRENT_EXECUTION
from test_api import request_asgi
from test_auth import SETTINGS, IDENTITY_A


class ExecutionReadonlyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.binding = object()
        self.state = SimpleNamespace(execution_owner=SimpleNamespace(lost=True, binding=self.binding))

        async def read(scope, receive, send):
            self.assertIs(CURRENT_EXECUTION.get(), self.binding)
            await JSONResponse({'verified':current_user.get() is not None})(scope, receive, send)

        self.app = RemoteAccessGuard(ExecutionOwnershipMiddleware(read, self.state), SETTINGS)

    async def request(self, method, path, *, token=True, identity=IDENTITY_A):
        headers = {'host':SETTINGS.public_host}
        if token:
            headers['authorization'] = 'Bearer synthetic'
        with patch('app.auth.verify_user', return_value=identity):
            return await request_asgi(self.app, method, path, headers=headers)

    async def test_verified_account_and_history_reads_keep_authentication(self):
        for path in ('/api/me', '/api/sessions'):
            good = await self.request('GET', path)
            self.assertEqual(good['status'], 200)
            self.assertTrue(good['json']['verified'])
            self.assertEqual((await self.request('GET', path, token=False))['status'], 401)
            self.assertEqual((await self.request('GET', path, identity=None))['status'], 401)
        self.assertIsNone(CURRENT_EXECUTION.get())

    async def test_write_and_readiness_remain_unavailable(self):
        for method, path in (('POST','/api/sessions'),('PATCH','/api/me'),('GET','/api/health')):
            response = await self.request(method, path)
            self.assertEqual(response['status'], 503)
            self.assertEqual(response['json']['error']['code'], 'execution_unavailable')

    async def test_missing_execution_credentials_do_not_open_uninitialized_app(self):
        self.state.execution_owner.binding = None
        self.assertEqual((await self.request('GET', '/api/me'))['status'], 503)
