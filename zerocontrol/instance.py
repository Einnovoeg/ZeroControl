"""Single-instance lock so only one ZeroControl daemon owns the keyboard.

The ZeroControl app entry in APPLaunch runs the same command as the background
service. Without a lock, opening that entry while the service is running starts
a second daemon. The second daemon creates another virtual keyboard, replaces
the launcher link and drop-in, and restarts APPLaunch, which also kills the app
child and can leave APPLaunch pointed at a dead event node.

The wrapper's old ``INVOCATION_ID`` check did not stop this: APPLaunch runs as
a systemd user service, so systemd gives it an ``INVOCATION_ID`` and every app
it starts inherits that variable. A lock that belongs to the process, not the
environment, is the reliable guard.

The lock is an advisory ``flock`` on a file in the user's home. The kernel
releases it when the holding process exits, including after a crash, so a
stale lock file can never block the next start.
"""
from __future__ import annotations

import fcntl
import os

HOME = os.path.expanduser("~")
#: Lock file shared by the service and every manual or launcher start.
LOCK = os.path.join(HOME, ".local", "share", "zerocontrol", "zerocontrol.lock")


class InstanceLock:
    """Exclusive non-blocking lock: ``acquire()`` is False when one is held."""

    def __init__(self, path: str | None = None):
        self.path = LOCK if path is None else path
        self._fd: int | None = None

    @property
    def held(self) -> bool:
        """True while this object owns the lock."""
        return self._fd is not None

    def acquire(self) -> bool:
        """Take the lock, or return False when another daemon holds it.

        The file is created beside the launcher link, so it lives in the same
        per-user directory and needs no root permission.
        """
        if self._fd is not None:
            return True
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self._fd = fd
        # The PID is only for a human looking at the file; the lock is the
        # open file description, not the contents.
        try:
            os.ftruncate(fd, 0)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        except OSError:
            pass
        return True

    def release(self) -> None:
        """Release the lock and close the file descriptor. Safe to repeat."""
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)
