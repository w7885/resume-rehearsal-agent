"""Database-only preparation in workers; Runtime and task ownership on the loop."""
import asyncio
import json
from threading import Event

from app.db import database, transaction
from app.postgres_execution_owner import bound_execution
from app.repository import RepositoryError, RequestContext


async def _settled(task):
    # Cancelling an HTTP waiter cannot stop a Python DB thread. Drain it while
    # retaining the session gate, including a repeated transport cancellation.
    while True:
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.done():
                return task.result()


async def _ready(worker, disconnected):
    while not worker.done():
        if disconnected is not None and await disconnected():
            raise RepositoryError('cancelled', '连接已断开，本次分析不会继续启动。')
        await asyncio.wait({worker}, timeout=0.05)
    if disconnected is not None and await disconnected():
        raise RepositoryError('cancelled', '连接已断开，本次分析不会继续启动。')
    return worker.result()


@bound_execution
def _validate(host, context):
    # A short fenced transaction rechecks user, input version, run and owner
    # after preparation. No DB connection crosses the thread boundary.
    with host.repo._operation(context, write=True):
        pass


@bound_execution
def _abandon(host, row, context, reason):
    with database(host.repo.path) as connection, transaction(connection):
        current = connection.execute('SELECT * FROM agent_run_requests WHERE session_id=? AND request_id=?',
                                     (context.session_id, row['request_id'])).fetchone()
        if current is None or current['status'] != 'running' or current['current_run_id'] != context.run_id:
            return
        host.repo._check_context(connection, RequestContext(context.session_id))
        run = connection.execute('SELECT * FROM runs WHERE session_id=? AND run_id=?',
                                 (context.session_id, context.run_id)).fetchone()
        sequence = connection.execute('SELECT count(*)+1 FROM agent_stream_events WHERE session_id=? AND request_id=?',
                                      (context.session_id, row['request_id'])).fetchone()[0]
        event = {'schemaVersion':'0.1','sessionId':context.session_id,'requestId':row['request_id'],
                 'runId':context.run_id,'generation':context.generation,'sequence':sequence,'type':'done',
                 'mode':'mock' if host.client_factory else 'live','payload':{'outcome':reason}}
        connection.execute('INSERT INTO agent_stream_events VALUES (?,?,?,?,?)',
                           (context.session_id,row['request_id'],sequence,context.run_id,json.dumps(event,ensure_ascii=False)))
        connection.execute("UPDATE agent_run_requests SET status='interrupted',outcome=? WHERE session_id=? AND request_id=?",
                           (reason,context.session_id,row['request_id']))
        connection.execute("UPDATE runs SET status='interrupted',error_code=? WHERE run_id=? AND status='running'", (reason,context.run_id))
        connection.execute("""UPDATE sessions SET status='interrupted' WHERE session_id=? AND status='running'
            AND state_revision=? AND current_resume_generation=?
            AND NOT EXISTS (SELECT 1 FROM runs WHERE session_id=? AND generation>? AND status='running')""",
                           (context.session_id,run['input_state_revision'],run['resume_generation'],context.session_id,context.generation))


async def discard(host, row, context, reason):
    # Only touch this exact not-yet-launched Runtime; no queue or asyncio Task is
    # modified by the DB worker. Obsolete owners remain unable to persist cleanup.
    runtime = host.active.get((context.session_id, row['request_id']))
    if runtime is not None and runtime.context.run_id == context.run_id and runtime.task is None:
        host.active.pop((context.session_id, row['request_id']), None)
    task = asyncio.create_task(asyncio.to_thread(_abandon, host, row, context, reason))
    try:
        await _settled(task)
    except RepositoryError as error:
        if error.code not in {'execution_unavailable','session_not_found'}:
            raise


@bound_execution
async def start(host, sid, payload, *, disconnected=None):
    payload = dict(payload)
    cancelled = Event()
    caller = asyncio.current_task()
    host.preparations[caller] = cancelled
    gate = host.start_gates.setdefault(sid, [asyncio.Lock(), 0])
    gate[1] += 1
    try:
        async with gate[0]:
            prepared = None
            worker = asyncio.create_task(asyncio.to_thread(host._prepare_start, sid, payload,
                control_active=host._control_active(sid), cancelled=cancelled))
            try:
                prepared = await _ready(worker, disconnected)
                row, created, context = prepared
                if created:
                    worker = asyncio.create_task(asyncio.to_thread(_validate, host, context))
                    await _ready(worker, disconnected)
                if cancelled.is_set():
                    raise RepositoryError('cancelled', '本次分析准备已取消。')
                return host._register_start(row, created, context)
            except BaseException as error:
                cancelled.set()
                try:
                    result = await _settled(worker)
                    if prepared is None:
                        prepared = result
                except Exception as cleanup_error:
                    if cleanup_error is not error and (not isinstance(cleanup_error, RepositoryError) or cleanup_error.code not in {'cancelled','execution_unavailable','session_not_found'}):
                        import logging
                        logging.getLogger('uvicorn.error').error('agent_start_cleanup_failed error_type=%s', type(cleanup_error).__name__)
                if prepared is not None and prepared[1]:
                    try:
                        reason = error.code if isinstance(error, RepositoryError) else 'client_disconnected'
                        await discard(host, prepared[0], prepared[2], reason)
                    except Exception as cleanup_error:
                        import logging
                        logging.getLogger('uvicorn.error').error('agent_start_cleanup_failed error_type=%s', type(cleanup_error).__name__)
                raise
    finally:
        host.preparations.pop(caller, None)
        gate[1] -= 1
        if gate[1] == 0:
            host.start_gates.pop(sid, None)


async def drain(host):
    host.cancel_preparations()
    tasks = [task for task in host.preparations if task is not asyncio.current_task()]
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
