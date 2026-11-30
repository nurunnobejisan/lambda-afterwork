"""Public API: defer(), @after_response and the drain engine."""

from __future__ import annotations

import functools
import inspect
import os
from contextvars import copy_context
from typing import Any, Callable, Optional

from .context import current_invocation
from .queue import Job, registry
from .runner import DrainResult as DrainResult
from .runner import _remaining_ms as _remaining_ms
from .runner import drain as drain
from .scope import HookDropped, HookError, HookOffload, HookTimeout, invocation_scope
from .scope import _call_hook as _call_hook
from .scope import (
    _drop_all as _drop_all,
)
from .scope import (
    _finalize as _finalize,
)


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


def after_response(
    func: Optional[Callable[..., Any]] = None,
    *,
    deadline_margin_ms: int = 500,
    drain_buffer_ms: Optional[int] = None,
    on_dropped: Optional[HookDropped] = None,
    on_error: Optional[HookError] = None,
    on_timeout: Optional[HookTimeout] = None,
    on_offload: Optional[HookOffload] = None,
    offload_threshold_ms: Optional[int] = None,
    local_mode: str = "sync",
    max_jobs: Optional[int] = None,
    timeout_s: Optional[float] = None,
) -> Callable[..., Any]:
    """Decorate a sync or async Lambda handler; defer() becomes available inside it."""
    if local_mode not in ("sync", "drop"):
        raise ValueError("local_mode must be 'sync' or 'drop'")

    def decorate(handler: Callable[..., Any]) -> Callable[..., Any]:
        if is_lambda_env() and not registry.registered:
            raise RuntimeError(
                "lambda-afterwork was imported after Init; decorate handlers at "
                "module top level so the extension can register in time."
            )
        registry.mark_wrapped()

        if inspect.iscoroutinefunction(handler):

            @functools.wraps(handler)
            async def async_wrapped(
                event: Any, context: Any = None, *args: Any, **kwargs: Any
            ) -> Any:
                with invocation_scope(
                    context,
                    deadline_margin_ms=deadline_margin_ms,
                    drain_buffer_ms=drain_buffer_ms,
                    on_dropped=on_dropped,
                    on_error=on_error,
                    on_timeout=on_timeout,
                    on_offload=on_offload,
                    offload_threshold_ms=offload_threshold_ms,
                    local_mode=local_mode,
                    max_jobs=max_jobs,
                    timeout_s=timeout_s,
                ):
                    return await handler(event, context, *args, **kwargs)

            return async_wrapped

        @functools.wraps(handler)
        def wrapped(event: Any, context: Any = None, *args: Any, **kwargs: Any) -> Any:
            with invocation_scope(
                context,
                deadline_margin_ms=deadline_margin_ms,
                drain_buffer_ms=drain_buffer_ms,
                on_dropped=on_dropped,
                on_error=on_error,
                on_timeout=on_timeout,
                on_offload=on_offload,
                offload_threshold_ms=offload_threshold_ms,
                local_mode=local_mode,
                max_jobs=max_jobs,
                timeout_s=timeout_s,
            ):
                return handler(event, context, *args, **kwargs)

        return wrapped

    if func is None:
        return decorate
    return decorate(func)
