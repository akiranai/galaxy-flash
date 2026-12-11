"""Keeps the app alive while odin4 flashes.

odin4 runs in its own session and writes to a file (odin.py), so it survives the app; this
guard keeps the app alive too, so it can report how the flash ended. While held, SIGINT and
SIGTERM are deferred (the app quits cleanly once odin4 has exited) and SIGHUP (a closed
terminal) is ignored. Python only lets the main thread install handlers; elsewhere hold()
does nothing and says so.
"""

from __future__ import annotations

import signal
import threading

DEFERRED = (signal.SIGINT, signal.SIGTERM)
IGNORED = (signal.SIGHUP,)


class SignalGuard:
    def __init__(self) -> None:
        self._previous: dict[int, object] = {}
        self.received: list[int] = []  # every signal caught while held, in order

    @property
    def held(self) -> bool:
        return bool(self._previous)

    def _caught(self, signum: int, _frame) -> None:
        self.received.append(signum)

    def hold(self) -> bool:
        if self.held:
            return True
        if threading.current_thread() is not threading.main_thread():
            return False
        self.received = []
        for sig in DEFERRED + IGNORED:
            self._previous[sig] = signal.getsignal(sig)
            signal.signal(sig, self._caught)
        return True

    def release(self) -> list[int]:
        """Restore the earlier handlers; returns the deferred signals (SIGINT/SIGTERM) caught."""
        for sig, previous in self._previous.items():
            signal.signal(sig, previous if previous is not None else signal.SIG_DFL)
        self._previous = {}
        return [s for s in self.received if s in DEFERRED]
