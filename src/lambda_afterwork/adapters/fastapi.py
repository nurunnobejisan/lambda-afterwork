"""FastAPI + Mangum adapter.

This module deliberately does not import FastAPI at module import time:
``Afterwork`` is a plain callable that FastAPI can inject with
``Depends(Afterwork)``, ``AfterworkMiddleware`` is a standard ASGI middleware,
and ``wrap`` wraps a Mangum handler. Importing this module therefore keeps the
core stdlib-only; the ``[fastapi]`` extra is for the applications that use it.
"""

from __future__ import annotations

import functools
import threading
from contextvars import ContextVar
from typing import Any, Awaitable, Callable, Optional

from ..context import current_invocation
from ..core import defer
from ..queue import registry
from ..scope import HookDropped, HookError, HookOffload, HookTimeout, invocation_scope

_intercept_bg: ContextVar[bool] = ContextVar("lambda_afterwork_intercept_bg", default=False)
_hook_lock = threading.Lock()
_hook_installed = False


def _patch_bg_class(cls: Any) -> None:
    original_call = cls.__call__

    async def _afterwork_bg_call(self: Any) -> None:
        if _intercept_bg.get() and current_invocation() is not None:
            for task in getattr(self, "tasks", ()):
                defer(task.func, *task.args, **task.kwargs)
            return
        await original_call(self)

    cls.__call__ = _afterwork_bg_call


def _install_background_tasks_hook() -> None:
    """Idempotently intercept Starlette/FastAPI BackgroundTasks inside an active scope."""
    global _hook_installed
    if _hook_installed:
        return
    with _hook_lock:
        if _hook_installed:
            return
        try:
            import starlette.background as starlette_bg
        except ImportError:
            _hook_installed = True
            return

        _patch_bg_class(starlette_bg.BackgroundTasks)
        try:
            import fastapi.background as fastapi_bg
        except ImportError:
            fastapi_bg = None  # type: ignore[assignment]
        if (
            fastapi_bg is not None
            and fastapi_bg.BackgroundTasks is not starlette_bg.BackgroundTasks
        ):
            _patch_bg_class(fastapi_bg.BackgroundTasks)
        _hook_installed = True


class AfterworkMiddleware:
    """ASGI middleware that intercepts Starlette/FastAPI BackgroundTasks into afterwork."""

    def __init__(
        self,
        app: Callable[..., Awaitable[Any]],
        *,
        intercept_background_tasks: bool = True,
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
    ) -> None:
        self.app = app
        self.intercept_background_tasks = intercept_background_tasks
        self.deadline_margin_ms = deadline_margin_ms
        self.drain_buffer_ms = drain_buffer_ms
        self.on_dropped = on_dropped
        self.on_error = on_error
        self.on_timeout = on_timeout
        self.on_offload = on_offload
        self.offload_threshold_ms = offload_threshold_ms
        self.local_mode = local_mode
        self.max_jobs = max_jobs
        self.timeout_s = timeout_s
        if intercept_background_tasks:
            _install_background_tasks_hook()

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        bg_token = _intercept_bg.set(self.intercept_background_tasks)
        try:
            if current_invocation() is not None:
                await self.app(scope, receive, send)
                return

            with invocation_scope(
                None,
                deadline_margin_ms=self.deadline_margin_ms,
                drain_buffer_ms=self.drain_buffer_ms,
                on_dropped=self.on_dropped,
                on_error=self.on_error,
                on_timeout=self.on_timeout,
                on_offload=self.on_offload,
                offload_threshold_ms=self.offload_threshold_ms,
                local_mode=self.local_mode,
                max_jobs=self.max_jobs,
                timeout_s=self.timeout_s,
            ):
                await self.app(scope, receive, send)
        finally:
            _intercept_bg.reset(bg_token)


class Afterwork:
    """FastAPI dependency exposing ``defer`` for the current invocation."""

    def __call__(self) -> "Afterwork":
        return self

    @property
    def request_id(self) -> str:
        invocation = current_invocation()
        if invocation is None:
            raise RuntimeError("Afterwork is only available inside wrap(Mangum(app))")
        return invocation.request_id

    def defer(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        defer(fn, *args, **kwargs)


def wrap(
    handler: Callable[..., Any],
    app: Optional[Any] = None,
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
    intercept_background_tasks: bool = True,
) -> Callable[..., Any]:
    """Wrap ``Mangum(app)`` so ``Afterwork.defer()`` and ``BackgroundTasks`` survive the response.

    ``app`` is optional and only attached for introspection; it exists so the
    readable form ``wrap(Mangum(app), app)`` works.
    """
    if local_mode not in ("sync", "drop"):
        raise ValueError("local_mode must be 'sync' or 'drop'")
    registry.mark_wrapped()
    if intercept_background_tasks:
        _install_background_tasks_hook()

    @functools.wraps(handler)
    def wrapped(event: Any, context: Any = None, *args: Any, **kwargs: Any) -> Any:
        bg_token = _intercept_bg.set(intercept_background_tasks)
        try:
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
        finally:
            _intercept_bg.reset(bg_token)

    if app is not None:
        wrapped.afterwork_app = app  # type: ignore[attr-defined]
    return wrapped
