"""The per-invocation queue registry.

This module owns the only shared mutable state in the core: a registry of
invocation queues.  Each queue is keyed by the Lambda request id and is removed
after its drain, so work from invocation N cannot leak into invocation N+1.
"""

import json
import logging
import threading
import time
from collections import deque
from contextvars import Context
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, Optional, Tuple

LOG = logging.getLogger("lambda_afterwork")


@dataclass(frozen=True)
class Job:
    """One deferred call plus the context captured when defer() was called."""

    fn: Callable[..., Any]
    args: Tuple[Any, ...]
    kwargs: Dict[str, Any]
    context: Context
    lambda_context: Any
    is_coroutine: bool


@dataclass
class InvocationState:
    """Mutable state for a single invocation."""

    request_id: str
    deadline_margin_ms: int = 500
    on_dropped: Optional[Callable[[Job, str], None]] = None
    on_error: Optional[Callable[[Job, BaseException], None]] = None
    local_mode: str = "sync"
    jobs: Deque[Job] = field(default_factory=deque)
    sealed: threading.Event = field(default_factory=threading.Event)


def default_on_dropped(job: Job, reason: str) -> None:
    """Structured ERROR log for a job that never started."""
    LOG.error(
        json.dumps(
            {
                "event": "afterwork.dropped",
                "reason": reason,
                "fn": getattr(job.fn, "__name__", repr(job.fn)),
            }
        )
    )


def default_on_error(job: Job, exc: BaseException) -> None:
    """ERROR log with traceback for a job that started but failed."""
    LOG.error(
        "afterwork job failed: %s",
        getattr(job.fn, "__name__", repr(job.fn)),
        exc_info=(type(exc), exc, exc.__traceback__),
    )


class QueueRegistry:
    """Thread-safe registry; the only shared mutable object in the core."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._states: Dict[str, InvocationState] = {}
        self._registered = False

    def mark_registered(self) -> None:
        with self._lock:
            self._registered = True

    @property
    def registered(self) -> bool:
        with self._lock:
            return self._registered

    def create(
        self,
        request_id: str,
        *,
        deadline_margin_ms: int,
        on_dropped: Optional[Callable[[Job, str], None]],
        on_error: Optional[Callable[[Job, BaseException], None]],
        local_mode: str,
    ) -> InvocationState:
        with self._lock:
            if request_id in self._states:
                raise RuntimeError("duplicate lambda-afterwork invocation: " + request_id)
            state = InvocationState(
                request_id=request_id,
                deadline_margin_ms=deadline_margin_ms,
                on_dropped=on_dropped,
                on_error=on_error,
                local_mode=local_mode,
            )
            self._states[request_id] = state
            return state

    def add(self, request_id: str, job: Job) -> None:
        with self._lock:
            state = self._states.get(request_id)
            if state is None:
                raise RuntimeError("defer() called outside an active invocation")
            if state.sealed.is_set():
                raise RuntimeError("defer() called after the response was sealed")
            state.jobs.append(job)

    def seal(self, request_id: str) -> None:
        with self._lock:
            state = self._states.get(request_id)
            if state is None:
                raise RuntimeError("cannot seal an unknown invocation: " + request_id)
            state.sealed.set()

    def has(self, request_id: str) -> bool:
        with self._lock:
            return request_id in self._states

    def wait_for_state(self, request_id: str, timeout: float) -> bool:
        """Briefly allow the runtime to create a state after the INVOKE event."""
        end = time.monotonic() + timeout
        while True:
            if self.has(request_id):
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.005)

    def wait_for_seal(self, request_id: str, timeout: float) -> Optional[InvocationState]:
        end = time.monotonic() + timeout
        while True:
            with self._lock:
                state = self._states.get(request_id)
            if state is not None:
                remaining = max(0.0, end - time.monotonic())
                return state if state.sealed.wait(remaining) else None
            if time.monotonic() >= end:
                return None
            time.sleep(0.01)

    def pop(self, request_id: str) -> Optional[InvocationState]:
        with self._lock:
            return self._states.pop(request_id, None)

    def clear(self, request_id: str) -> None:
        with self._lock:
            self._states.pop(request_id, None)

    def __len__(self) -> int:
        with self._lock:
            return len(self._states)


registry = QueueRegistry()
