"""Local execution ownership: real processes, disposable DBs, no providers."""

import asyncio
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from app.db import database
from app.execution_lock import ExecutionOwnerBusy, sqlite_execution_owner
from app.main import create_app
from test_db import temporary_directory


CHILD = '''
import sys
from app.execution_lock import ExecutionOwnerBusy, sqlite_execution_owner
try:
    with sqlite_execution_owner(sys.argv[1]):
        print('owned', flush=True)
        if len(sys.argv) > 2:
            sys.stdin.read()
except ExecutionOwnerBusy:
    print('busy', flush=True)
    sys.exit(23)
'''


class ExecutionLockTests(unittest.TestCase):
    def setUp(self):
        self.temp = temporary_directory()
        self.root = self.temp.__enter__()
        self.addCleanup(self.temp.__exit__, None, None, None)
        self.path = self.root / 'owner.sqlite'

    def child(self, *args):
        return subprocess.run(
            [sys.executable, '-c', CHILD, str(self.path), *args],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True, text=True, timeout=15,
        )

    def test_second_process_is_rejected_and_release_allows_restart(self):
        with sqlite_execution_owner(self.path):
            result = self.child()
            self.assertEqual((result.returncode, result.stdout.strip()), (23, 'busy'))
            # Same-process app lifetimes must also be mutually exclusive.
            with self.assertRaises(ExecutionOwnerBusy):
                with sqlite_execution_owner(self.path):
                    self.fail('duplicate ownership')
            # A different database remains independent.
            with sqlite_execution_owner(self.root / 'other.sqlite'):
                pass
        result = self.child()
        self.assertEqual((result.returncode, result.stdout.strip()), (0, 'owned'))
        self.assertTrue(self.path.with_name(self.path.name + '.host.lock').exists())

    def test_os_releases_ownership_after_process_is_killed(self):
        child = subprocess.Popen(
            [sys.executable, '-c', CHILD, str(self.path), 'wait'],
            cwd=Path(__file__).resolve().parents[1],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True,
        )
        try:
            # communicate in a separate thread is unnecessary: the child only
            # writes one line before waiting. A timeout bounds even failed startup.
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(1) as executor:
                ready = executor.submit(child.stdout.readline)
                try:
                    self.assertEqual(ready.result(timeout=15).strip(), 'owned')
                finally:
                    if not ready.done():
                        child.kill()
            with self.assertRaises(ExecutionOwnerBusy):
                with sqlite_execution_owner(self.path):
                    self.fail('live child owns this database')
            child.kill()
            child.wait(timeout=15)
            with sqlite_execution_owner(self.path):
                pass
        finally:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=15)

    def test_failed_duplicate_start_does_not_recover_live_work_or_budget(self):
        async def exercise():
            app = create_app(self.path)
            async with app.router.lifespan_context(app):
                with database(self.path) as c:
                    c.execute("INSERT INTO sessions(session_id,direction,status) VALUES ('s','test','running')")
                    c.execute("INSERT INTO runs(run_id,session_id,generation,input_state_revision,resume_generation,status) VALUES ('r','s',1,1,1,'running')")
                    c.execute("INSERT INTO model_budget_reservations(reservation_id,run_id,reserved_cents,status) VALUES ('cost','r',5,'reserved')")
                other = create_app(self.path)
                with patch('app.main.initialize_database') as initialize, patch('app.agent_host.AgentHost.recover') as recover:
                    with self.assertRaises(ExecutionOwnerBusy):
                        async with other.router.lifespan_context(other):
                            self.fail('duplicate application started')
                    initialize.assert_not_called()
                    recover.assert_not_called()
                with database(self.path) as c:
                    self.assertEqual(c.execute("SELECT status FROM runs WHERE run_id='r'").fetchone()[0], 'running')
                    self.assertEqual(c.execute("SELECT status FROM sessions WHERE session_id='s'").fetchone()[0], 'running')
                    self.assertEqual(tuple(c.execute("SELECT status,actual_cents FROM model_budget_reservations").fetchone()), ('reserved', None))
                # The first owner's task can still write its successful result.
                with database(self.path) as c:
                    c.execute("UPDATE runs SET status='completed' WHERE run_id='r'")
                    c.execute("UPDATE sessions SET status='idle' WHERE session_id='s'")
            async with other.router.lifespan_context(other):
                with database(self.path) as c:
                    self.assertEqual(c.execute("SELECT status FROM runs WHERE run_id='r'").fetchone()[0], 'completed')
                    self.assertEqual(c.execute("SELECT status FROM model_budget_reservations").fetchone()[0], 'unknown')
        asyncio.run(exercise())

    def test_failed_initialization_releases_owner_for_next_start(self):
        async def exercise():
            app = create_app(self.path)
            with patch('app.main.initialize_database', side_effect=RuntimeError('synthetic failure')):
                with self.assertRaisesRegex(RuntimeError, 'synthetic failure'):
                    async with app.router.lifespan_context(app):
                        self.fail('initialization should fail')
            async with app.router.lifespan_context(app):
                pass
        asyncio.run(exercise())

    def test_restart_recovers_orphan_and_charges_unknown_reservation_once(self):
        async def exercise():
            first = create_app(self.path)
            async with first.router.lifespan_context(first):
                # Synthetic rows represent a process that died before cleanup.
                with database(self.path) as c:
                    c.execute("INSERT INTO sessions(session_id,direction,status) VALUES ('s','test','running')")
                    c.execute("INSERT INTO runs(run_id,session_id,generation,input_state_revision,resume_generation,status) VALUES ('r','s',1,1,1,'running')")
                    c.execute("INSERT INTO model_budget_reservations(reservation_id,run_id,reserved_cents,status) VALUES ('cost','r',5,'reserved')")
            for _ in range(2):
                restarted = create_app(self.path)
                async with restarted.router.lifespan_context(restarted):
                    with database(self.path) as c:
                        self.assertEqual(tuple(c.execute("SELECT status,error_code FROM runs WHERE run_id='r'").fetchone()), ('interrupted', 'host_restarted'))
                        self.assertEqual(c.execute("SELECT status FROM sessions WHERE session_id='s'").fetchone()[0], 'interrupted')
                        self.assertEqual(tuple(c.execute("SELECT status,actual_cents FROM model_budget_reservations").fetchone()), ('unknown', 5))
                        self.assertEqual(c.execute("SELECT spent_cents FROM model_budget_accounts").fetchone()[0], 5)
        asyncio.run(exercise())

    def test_shutdown_waits_for_active_task_before_releasing_owner(self):
        async def exercise():
            from types import SimpleNamespace
            app = create_app(self.path)
            started = asyncio.Event()
            stopped = []

            async def work():
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    with self.assertRaises(ExecutionOwnerBusy):
                        with sqlite_execution_owner(self.path):
                            self.fail('released while task was still shutting down')
                    stopped.append(True)

            async with app.router.lifespan_context(app):
                task = asyncio.create_task(work())
                app.state.agent_host.active['synthetic'] = SimpleNamespace(task=task)
                await started.wait()
            self.assertEqual(stopped, [True])
            with sqlite_execution_owner(self.path):
                pass
        asyncio.run(exercise())
