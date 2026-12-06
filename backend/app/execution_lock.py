"""Lifetime ownership for a local SQLite application's startup recovery.

The sidecar is deliberately never deleted: unlinking it could let two owners
lock different files for the same database. The OS releases ownership on crash.
This is a local-filesystem lock, not a distributed PostgreSQL lease.
"""

from contextlib import contextmanager
import os
from pathlib import Path


class ExecutionOwnerBusy(RuntimeError):
    """Another application still owns execution for this SQLite database."""


@contextmanager
def sqlite_execution_owner(path):
    # Each :memory: connection is independent; there is no shared file to own.
    if str(path) == ':memory:':
        yield
        return
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.with_name(target.name + '.host.lock').open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt
            # Windows byte-range locking requires a stable byte at offset zero.
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b'\0')
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise ExecutionOwnerBusy(
                    'Another backend owns this SQLite database; stop it before restarting.'
                ) from None
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ExecutionOwnerBusy(
                    'Another backend owns this SQLite database; stop it before restarting.'
                ) from None
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
