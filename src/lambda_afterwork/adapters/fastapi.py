"""FastAPI + Mangum adapter.

This module deliberately does not import FastAPI: ``Afterwork`` is a plain
callable that FastAPI can inject with ``Depends(Afterwork)``, and ``wrap`` only
needs a Mangum handler. Importing this module therefore keeps the core
stdlib-only; the ``[fastapi]`` extra is for the applications that use it.
"""

import functools
import uuid
from typing import Any, Callable, Optional

from ..context import Invocation, current_invocation, reset_invocation, set_invocation
from ..core import _finalize, defer
from ..queue import registry

HookDropped = Callable[[Any, str], None]
HookError = Callable[[Any, BaseException], None]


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
    on_dropped: Optional[HookDropped] = None,
    on_error: Optional[HookError] = None,
    local_mode: str = "sync",
) -> Callable[..., Any]:
    """Wrap ``Mangum(app)`` so ``Afterwork.defer()`` survives the response.

    ``app`` is optional and only attached for introspection; it exists so the
    readable form ``wrap(Mangum(app), app)`` works.
    """
    if local_mode not in ("sync", "drop"):
        raise ValueError("local_mode must be 'sync' or 'drop'")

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
            registry.seal(request_id)
            reset_invocation(token)
            _finalize(request_id, local_mode=local_mode, on_dropped=on_dropped)
            raise

        registry.seal(request_id)
        reset_invocation(token)
        _finalize(request_id, local_mode=local_mode, on_dropped=on_dropped)
        return response

    if app is not None:
        wrapped.afterwork_app = app  # type: ignore[attr-defined]
    return wrapped
