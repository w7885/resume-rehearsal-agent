"""One execution owner per PostgreSQL DB, with transaction-scoped fencing.

Only the lifetime connection takes the session lock. Business writes keep the
existing short global transaction lock and validate a captured, immutable token.
Context propagation never upgrades an old task to a replacement owner's epoch.
"""
import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
import inspect
import logging
import sqlite3
from uuid import uuid4

from app.repository import RepositoryError


OWNER_LOCK = 721493106312
CURRENT_EXECUTION = ContextVar('postgres_execution', default=None)


def unavailable():
    return RepositoryError('execution_unavailable', '分析服务已失去执行权，请稍后重新连接后重试。')


def _holds_lock(connection, pid):
    return bool(connection.execute('''SELECT EXISTS (
        SELECT 1 FROM pg_catalog.pg_locks
        WHERE locktype='advisory' AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
        AND pid=? AND classid=? AND objid=? AND objsubid=1 AND granted AND mode='ExclusiveLock'
    )''', (pid, OWNER_LOCK >> 32, OWNER_LOCK & 0xffffffff)).fetchone()[0])


@dataclass(frozen=True)
class ExecutionToken:
    epoch: int
    owner_id: str
    backend_pid: int


@dataclass(frozen=True, repr=False)
class ExecutionBinding:
    owner: object
    token: ExecutionToken

    def validate(self, connection):
        if self.owner.lost or connection.target != self.owner.target:
            raise unavailable()
        row = connection.execute('SELECT epoch,owner_id,backend_pid FROM execution_owner WHERE singleton=1').fetchone()
        if row is None or tuple(row) != (self.token.epoch, self.token.owner_id, self.token.backend_pid) or not _holds_lock(connection, self.token.backend_pid):
            self.owner.lost = True
            raise unavailable()


@contextmanager
def execution_scope(binding):
    if binding is None:
        yield
        return
    reset = CURRENT_EXECUTION.set(binding)
    try:
        yield
    finally:
        CURRENT_EXECUTION.reset(reset)


def bound_execution(function):
    """Capture instance ownership even for direct calls outside an HTTP scope."""
    def binding(instance):
        return getattr(instance, 'execution_binding', None) or getattr(
            getattr(instance, 'repository', None), 'execution_binding', None)

    if inspect.iscoroutinefunction(function):
        @wraps(function)
        async def async_call(self, *args, **kwargs):
            with execution_scope(binding(self)):
                return await function(self, *args, **kwargs)
        return async_call

    @wraps(function)
    def call(self, *args, **kwargs):
        with execution_scope(binding(self)):
            return function(self, *args, **kwargs)
    return call


def check_dispatch():
    binding = CURRENT_EXECUTION.get()
    if binding is not None:
        from app.db import database
        with database(binding.owner.target, read_only=True) as connection:
            binding.validate(connection)


class PostgresExecutionOwner:
    def __init__(self, target):
        self.target = target
        self.raw = None
        self.binding = None
        self.lost = False
        self.acquired = False

    def __enter__(self):
        if self.raw is not None or self.lost:
            raise RuntimeError('An execution owner cannot be reused or reconnected.')
        import psycopg
        from app.postgres import Connection, _row_factory
        try:
            # Dedicated session: never use connect(), which returns idle sessions
            # to the application's transport pool. No transaction-pool endpoint.
            from urllib.parse import urlsplit
            if urlsplit(self.target).port == 6543:
                raise RuntimeError('Execution ownership requires a session-mode database connection.')
            self.raw = psycopg.connect(self.target, autocommit=True, row_factory=_row_factory,
                                      connect_timeout=10, prepare_threshold=None)
            self.connection = Connection(self.raw, self.target)
            self.connection.execute("SET statement_timeout = '5s'")
            if not self.connection.execute('SELECT pg_try_advisory_lock(?)', (OWNER_LOCK,)).fetchone()[0]:
                raise RuntimeError('Another backend owns execution for this database; stop it before restarting.')
            self.acquired = True
            self.pid = self.connection.execute('SELECT pg_backend_pid()').fetchone()[0]
            return self
        except BaseException as error:
            self._close()
            if isinstance(error, psycopg.Error):
                raise RuntimeError('Execution ownership connection unavailable; check private configuration.') from None
            raise

    def claim(self, recover):
        if self.binding is not None or self.lost:
            raise RuntimeError('Execution credentials can only be issued once per owner.')
        from app.db import database, transaction
        with database(self.target) as connection, transaction(connection):
            if not _holds_lock(connection, self.pid):
                raise unavailable()
            row = connection.execute('''INSERT INTO execution_owner(singleton,epoch,owner_id,backend_pid)
                VALUES (1,1,?,?) ON CONFLICT (singleton) DO UPDATE
                SET epoch=execution_owner.epoch+1,owner_id=excluded.owner_id,backend_pid=excluded.backend_pid
                RETURNING epoch,owner_id,backend_pid''', (uuid4().hex, self.pid)).fetchone()
            self.binding = ExecutionBinding(self, ExecutionToken(*tuple(row)))
            with execution_scope(self.binding):
                # This transaction already holds the write lock; mark it fenced
                # before invoking any repository or recovery writes in it.
                self.binding.validate(connection)
                connection.execution_binding = self.binding
                recover(connection)
        return self.binding

    async def watch(self, host, interval=5):
        try:
            while True:
                await asyncio.sleep(interval)
                # Keep blocking driver I/O off the ASGI event loop. This task is
                # the only user of the dedicated session after startup.
                valid = not self.lost and await asyncio.to_thread(_holds_lock, self.connection, self.pid)
                if not valid:
                    raise unavailable()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self.lost = True
            logging.getLogger('uvicorn.error').warning('execution_owner_lost error_type=%s', type(error).__name__)
            host.cancel_preparations()
            from app.agent_host import cancel_runtime
            for runtime in list(host.active.values()):
                cancel_runtime(runtime, 'execution_unavailable')

    def __exit__(self, *exc):
        self._close()

    def _close(self):
        self.lost = True
        if self.raw is not None:
            try:
                # Explicit unlock also covers a session pooler's backend reuse;
                # on a dead connection the server cleans up on actual disconnect.
                if self.acquired and not self.raw.closed and not self.raw.broken:
                    self.connection.execute('SELECT pg_advisory_unlock(?)', (OWNER_LOCK,))
            except sqlite3.Error:
                pass
            finally:
                self.acquired = False
                self.raw.close()


class ExecutionOwnershipMiddleware:
    def __init__(self, app, state):
        self.app, self.state = app, state

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        owner = getattr(self.state, 'execution_owner', None)
        if owner is None:
            return await self.app(scope, receive, send)
        from app.api import error_response
        # Execution fencing is not account authentication. Keep authenticated
        # reads available while an obsolete owner is unable to execute writes.
        # GET handlers that do write (for example budget status) remain fenced
        # inside their transaction. Readiness must still fail for replacement.
        readonly = scope['method'] == 'GET' and scope['path'] != '/api/health'
        if owner.binding is None or (owner.lost and not readonly):
            return await error_response('execution_unavailable', '分析服务暂不可用，请稍后重试。', 503)(scope, receive, send)
        # Includes sync endpoints (AnyIO threads) and streaming/background tasks.
        with execution_scope(owner.binding):
            return await self.app(scope, receive, send)
