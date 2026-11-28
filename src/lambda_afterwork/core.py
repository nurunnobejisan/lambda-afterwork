"""Public API: defer(), @after_response and the drain engine."""

import asyncio
import functools
import inspect
import os
import time
import uuid
from contextvars import copy_context
from dataclasses import dataclass
from typing import Any, Callable, List, Optional

from .context import Invocation, current_invocation, reset_invocation, set_invocation
from .queue import (
    Job,
    default_on_dropped,
    default_on_error,
    registry,
)

HookDropped = Callable[[Job, str], None]
HookError = Callable[[Job, BaseException], None]


@dataclass(frozen=True)
class DrainResult:
    ran: int
    dropped: int


def is_lambda_env() -> bool:
    return "AWS_LAMBDA_RUNTIME_API" in os.environ


def defer(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
    """Queue a sync callable or coroutine function for after the response."""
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
    if not callable(fn):
        raise TypeError(
            "defer() expects a callable, got {0}".format(type(fn).__name__)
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


def _call_hook(hook: Callable[..., None], *args: Any) -> None:
    try:
        hook(*args)
    except Exception as exc:  # pragma: no cover - hooks must never go silent
        default_on_error(args[0] if args else None, exc)  # type: ignore[arg-type]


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


def _drop_all(request_id: str, on_dropped: HookDropped) -> int:
    state = registry.pop(request_id)
    if state is None:
        return 0
    jobs: List[Job] = list(state.jobs)
    for job in jobs:
        _call_hook(on_dropped, job, "local_mode=drop")
    return len(jobs)


def _finalize(
    request_id: str,
    *,
    local_mode: str,
    on_dropped: Optional[HookDropped],
    deadline_ms: Optional[int] = None,
) -> None:
    """Finish a sealed invocation locally; on Lambda the extension drains."""
    if local_mode == "drop":
        _drop_all(request_id, on_dropped or default_on_dropped)
    elif not is_lambda_env():
        drain(request_id, deadline_ms)


def after_response(
    func: Optional[Callable[..., Any]] = None,
    *,
    deadline_margin_ms: int = 500,
    on_dropped: Optional[HookDropped] = None,
    on_error: Optional[HookError] = None,
    local_mode: str = "sync",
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

        @functools.wraps(handler)
        def wrapped(event: Any, context: Any = None, *args: Any, **kwargs: Any) -> Any:
            request_id = getattr(context, "aws_request_id", None) or uuid.uuid4().hex
            registry.create(
                request_id,
                deadline_margin_ms=deadline_margin_ms,
                on_dropped=on_dropped,
                on_error=on_error,
                local_mode=local_mode,
            )
            token = set_invocation(Invocation(request_id=request_id, context=context))
            try:
                response = handler(event, context, *args, **kwargs)
            except BaseException:
                # A failed handler must not strand a queue or block the extension.
                registry.seal(request_id)
                reset_invocation(token)
                _finalize(
                    request_id,
                    local_mode=local_mode,
                    on_dropped=on_dropped,
                )
                raise

            registry.seal(request_id)
            reset_invocation(token)
            _finalize(
                request_id,
                local_mode=local_mode,
                on_dropped=on_dropped,
            )
            # On Lambda the extension drains after /event/next of invocation N.
            return response

        return wrapped

    if func is None:
        return decorate
    return decorate(func)
