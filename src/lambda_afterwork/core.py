"""Public API: defer(), @after_response and the drain engine."""

import asyncio
import functools
import inspect
import os
import time
from contextvars import copy_context
from dataclasses import dataclass
from typing import Any, Callable, Optional

from .context import current_invocation
from .queue import (
    Job,
    default_on_dropped,
    default_on_error,
    registry,
)
from .scope import (
    HookDropped,
    HookError,
    _call_hook,
    invocation_scope,
)
from .scope import (
    _drop_all as _drop_all,
)
from .scope import (
    _finalize as _finalize,
)


@dataclass(frozen=True)
class DrainResult:
    ran: int
    dropped: int


def is_lambda_env() -> bool:
    return "AWS_LAMBDA_RUNTIME_API" in os.environ


def defer(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
    """Queue a sync callable or coroutine function for after the response."""
    if inspect.iscoroutine(fn):
        fn.close()
        raise TypeError("defer() expects a callable, e.g. defer(send, x), not defer(send(x))")
    if not callable(fn):
        raise TypeError("defer() expects a callable, got {0}".format(type(fn).__name__))
    invocation = current_invocation()
    if invocation is None:
        raise RuntimeError(
            "defer() must be called inside @after_response or the FastAPI Afterwork dependency"
        )
    if is_lambda_env() and not registry.registered:
        raise RuntimeError(
            "lambda-afterwork was imported after Init; the Extensions API "
            "registration window is closed. Import lambda_afterwork at module top level."
        )
    job = Job(
        fn=fn,
        args=args,
        kwargs=kwargs,
        context=copy_context(),
        lambda_context=invocation.context,
        is_coroutine=inspect.iscoroutinefunction(fn),
    )
    registry.add(invocation.request_id, job)


def _remaining_ms(job: Job, deadline_ms: Optional[int]) -> Optional[int]:
    # On Lambda the INVOKE event's deadlineMs is authoritative: it is the same
    # deadline the runtime uses, independent of the handler context object.
    if deadline_ms is not None:
        return max(0, int(deadline_ms - time.time() * 1000))
    getter = getattr(job.lambda_context, "get_remaining_time_in_millis", None)
    if callable(getter):
        try:
            return int(getter())
        except Exception as exc:  # pragma: no cover - defensive, logged loudly
            default_on_error(job, exc)
            return None
    return None


def drain(request_id: str, deadline_ms: Optional[int] = None) -> DrainResult:
    """Run a sealed queue FIFO. Safe to call from the extension thread."""
    state = registry.pop(request_id)
    if state is None:
        return DrainResult(0, 0)

    on_dropped = state.on_dropped or default_on_dropped
    on_error = state.on_error or default_on_error
    ran = 0
    dropped = 0

    for job in list(state.jobs):
        remaining = _remaining_ms(job, deadline_ms)
        if remaining is not None and remaining <= state.deadline_margin_ms:
            reason = "deadline: {0}ms <= margin {1}ms".format(
                remaining, state.deadline_margin_ms
            )
            _call_hook(on_dropped, job, reason)
            dropped += 1
            continue

        try:
            if job.is_coroutine:
                def run_coro(captured: Job = job) -> Any:
                    return asyncio.run(captured.fn(*captured.args, **captured.kwargs))

                job.context.run(run_coro)
            else:
                job.context.run(job.fn, *job.args, **job.kwargs)
            ran += 1
        except BaseException as exc:
            _call_hook(on_error, job, exc)

    return DrainResult(ran, dropped)


def after_response(
    func: Optional[Callable[..., Any]] = None,
    *,
    deadline_margin_ms: int = 500,
    on_dropped: Optional[HookDropped] = None,
    on_error: Optional[HookError] = None,
    local_mode: str = "sync",
    max_jobs: Optional[int] = None,
) -> Callable[..., Any]:
    """Decorate a plain Lambda handler; defer() becomes available inside it."""
    if local_mode not in ("sync", "drop"):
        raise ValueError("local_mode must be 'sync' or 'drop'")

    def decorate(handler: Callable[..., Any]) -> Callable[..., Any]:
        if is_lambda_env() and not registry.registered:
            raise RuntimeError(
                "lambda-afterwork was imported after Init; decorate handlers at "
                "module top level so the extension can register in time."
            )
        registry.mark_wrapped()

        @functools.wraps(handler)
        def wrapped(event: Any, context: Any = None, *args: Any, **kwargs: Any) -> Any:
            with invocation_scope(
                context,
                deadline_margin_ms=deadline_margin_ms,
                on_dropped=on_dropped,
                on_error=on_error,
                local_mode=local_mode,
                max_jobs=max_jobs,
            ):
                return handler(event, context, *args, **kwargs)

        return wrapped

    if func is None:
        return decorate
    return decorate(func)
