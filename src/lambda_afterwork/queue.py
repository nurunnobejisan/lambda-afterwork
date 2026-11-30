"""The per-invocation queue registry.

This module owns the only shared mutable state in the core: a registry of
invocation queues.  Each queue is keyed by the Lambda request id and is removed
after its drain, so work from invocation N cannot leak into invocation N+1.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import deque
from contextvars import Context
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

LOG = logging.getLogger("lambda_afterwork")


class AfterworkQueueFull(RuntimeError):
    """Raised by defer() when the invocation's job queue reaches max_jobs."""


def _default_max_jobs() -> int:
    raw = os.environ.get("AFTERWORK_MAX_JOBS", "100")
    try:
        return max(1, int(raw))
    except ValueError:
        return 100


def _orphan_ttl_s() -> float:
    raw = os.environ.get("AFTERWORK_ORPHAN_TTL_S", "60")
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 60.0


def _default_timeout_s() -> Optional[float]:
    raw = os.environ.get("AFTERWORK_JOB_TIMEOUT_S")
    if raw is None or raw == "":
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        return None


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
    on_timeout: Optional[Callable[[Job, float], None]] = None
    on_offload: Optional[Callable[[Job, int], None]] = None
    offload_threshold_ms: Optional[int] = None
    local_mode: str = "sync"
    inline: bool = False
    max_jobs: int = 100
    timeout_s: Optional[float] = None
    created_at: float = field(default_factory=time.monotonic)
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
        self._state_cond = threading.Condition(self._lock)
        self._states: Dict[str, InvocationState] = {}
        self._released: Dict[str, float] = {}
        self._registered = False
        self._wrapped = False

    def mark_registered(self) -> None:
        with self._lock:
            self._registered = True

    @property
    def registered(self) -> bool:
        with self._lock:
            return self._registered

    def mark_wrapped(self) -> None:
        with self._lock:
            self._wrapped = True

    @property
    def wrapped(self) -> bool:
        with self._lock:
            return self._wrapped

    def _prune_released_locked(self, now: float) -> None:
        cutoff = now - 60.0
        stale = [rid for rid, ts in self._released.items() if ts < cutoff]
        for rid in stale:
            del self._released[rid]

    def _drop_state_jobs(self, state: InvocationState, reason: str) -> None:
        hook = state.on_dropped or default_on_dropped
        for job in list(state.jobs):
            try:
                hook(job, reason)
            except Exception as exc:  # pragma: no cover - defensive
                default_on_error(job, exc)

    def reap_orphans(self, ttl_s: Optional[float] = None) -> int:
        """Remove un-drained states older than TTL and notify on_dropped."""
        ttl = _orphan_ttl_s() if ttl_s is None else max(0.0, ttl_s)
        now = time.monotonic()
        expired: List[InvocationState] = []
        with self._lock:
            self._prune_released_locked(now)
            orphan_ids = [
                rid for rid, st in self._states.items() if (now - st.created_at) > ttl
            ]
            for rid in orphan_ids:
                expired.append(self._states.pop(rid))
        for st in expired:
            LOG.warning(
                "afterwork.orphan_reaped request_id=%s dropped=%d",
                st.request_id,
                len(st.jobs),
            )
            self._drop_state_jobs(st, "orphan_ttl_expired")
        return len(expired)

    def create(
        self,
        request_id: str,
        *,
        deadline_margin_ms: int,
        on_dropped: Optional[Callable[[Job, str], None]],
        on_error: Optional[Callable[[Job, BaseException], None]],
        local_mode: str,
        max_jobs: Optional[int] = None,
        timeout_s: Optional[float] = None,
        on_timeout: Optional[Callable[[Job, float], None]] = None,
        on_offload: Optional[Callable[[Job, int], None]] = None,
        offload_threshold_ms: Optional[int] = None,
    ) -> InvocationState:
        self.reap_orphans()
        limit = _default_max_jobs() if max_jobs is None else max(1, max_jobs)
        resolved_timeout = _default_timeout_s() if timeout_s is None else max(0.0, timeout_s)
        stale: Optional[InvocationState] = None
        with self._lock:
            stale = self._states.pop(request_id, None)
            inline = self._released.pop(request_id, None) is not None
            state = InvocationState(
                request_id=request_id,
                deadline_margin_ms=deadline_margin_ms,
                on_dropped=on_dropped,
                on_error=on_error,
                on_timeout=on_timeout,
                on_offload=on_offload,
                offload_threshold_ms=offload_threshold_ms,
                local_mode=local_mode,
                inline=inline,
                max_jobs=limit,
                timeout_s=resolved_timeout,
            )
            self._states[request_id] = state
            self._state_cond.notify_all()
        if stale is not None:
            LOG.warning(
                "afterwork.stale_state_replaced request_id=%s dropped=%d",
                request_id,
                len(stale.jobs),
            )
            self._drop_state_jobs(stale, "stale_state_replaced")
        return state

    def add(self, request_id: str, job: Job) -> None:
        with self._lock:
            state = self._states.get(request_id)
            if state is None:
                raise RuntimeError("defer() called outside an active invocation")
            if state.sealed.is_set():
                raise RuntimeError("defer() called after the response was sealed")
            if len(state.jobs) >= state.max_jobs:
                raise AfterworkQueueFull(
                    "afterwork queue is full (max_jobs={0})".format(state.max_jobs)
                )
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

    def is_inline(self, request_id: str) -> bool:
        with self._lock:
            state = self._states.get(request_id)
            return state.inline if state is not None else False

    def wait_for_state(self, request_id: str, timeout: float) -> bool:
        """Wait without holding the registry lock for the handler to create a state."""
        end = time.monotonic() + max(0.0, timeout)
        with self._state_cond:
            while request_id not in self._states:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    return False
                self._state_cond.wait(remaining)
            return True

    def claim_or_release(self, request_id: str) -> bool:
        """Atomically claim an existing state for extension drain, or release it to inline."""
        with self._lock:
            if request_id in self._states:
                return True
            now = time.monotonic()
            self._prune_released_locked(now)
            self._released[request_id] = now
            return False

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

    def snapshot(self) -> Dict[str, Any]:
        """Return a read-only snapshot of current registry state for diagnostics."""
        now = time.monotonic()
        with self._lock:
            return {
                "registered": self._registered,
                "wrapped": self._wrapped,
                "active_invocations": len(self._states),
                "released_pending": len(self._released),
                "invocations": {
                    rid: {
                        "jobs": len(st.jobs),
                        "max_jobs": st.max_jobs,
                        "sealed": st.sealed.is_set(),
                        "inline": st.inline,
                        "age_s": round(now - st.created_at, 3),
                    }
                    for rid, st in self._states.items()
                },
            }

    def __len__(self) -> int:
        with self._lock:
            return len(self._states)


registry = QueueRegistry()
