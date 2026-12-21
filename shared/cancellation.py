"""Thread-safe cancellation signal for in-flight model requests."""

from __future__ import annotations

from threading import Event, Lock, Thread
from typing import Callable


class CancellationToken:
    """Signals cancellation and closes any registered active network response."""

    def __init__(self) -> None:
        self._event = Event()
        self._lock = Lock()
        self._closers: set[Callable[[], object]] = set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout: float) -> bool:
        """Return as soon as cancellation is requested, or False on timeout."""
        return self._event.wait(timeout)

    def register_closer(self, closer: Callable[[], object]) -> None:
        """Register a response.close callback, closing it immediately if already cancelled."""
        with self._lock:
            close_now = self._event.is_set()
            if not close_now:
                self._closers.add(closer)
        if close_now:
            self._close_safely(closer)

    def unregister_closer(self, closer: Callable[[], object]) -> None:
        with self._lock:
            self._closers.discard(closer)

    def cancel(self, *, background: bool = False) -> None:
        """Signal immediately and optionally close responses off the caller thread."""
        self._event.set()
        with self._lock:
            closers = tuple(self._closers)
            self._closers.clear()
        if background and closers:
            Thread(target=self._close_responses, args=(closers,), daemon=True).start()
        else:
            self._close_responses(closers)

    def _close_responses(self, closers: tuple[Callable[[], object], ...]) -> None:
        for closer in closers:
            self._close_safely(closer)

    @staticmethod
    def _close_safely(closer: Callable[[], object]) -> None:
        try:
            closer()
        except Exception:
            # Cancellation is best-effort; a response may already be closed.
            pass
