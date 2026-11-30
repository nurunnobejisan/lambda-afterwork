"""Shared invocation lifecycle context manager for decorators and adapters."""

from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from typing import Any, Callable, Iterator, List, Optional

from .context import Invocation, _is_lambda_env, reset_invocation, set_invocation
from .queue import Job, default_on_dropped, default_on_error, registry

LOG = logging.getLogger("lambda_afterwork")

HookDropped = Callable[[Job, str], None]
HookError = Callable[[Job, BaseException], None]
HookTimeout = Callable[[Job, float], None]
HookOffload = Callable[[Job, int], None]


def _call_hook(hook: Callable[..., None], *args: Any) -> None:
    try:
        hook(*args)
    except Exception as exc:  # pragma: no cover - hooks must never go silent
        default_on_error(args[0] if args else None, exc)  # type: ignore[arg-type]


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
    """Finish a sealed invocation locally or via inline fallback; on Lambda extension drains."""
    if local_mode == "drop":
        _drop_all(request_id, on_dropped or default_on_dropped)
    elif not _is_lambda_env():
        from .runner import drain

        drain(request_id, deadline_ms)
    elif registry.is_inline(request_id):
        LOG.warning("afterwork.inline_fallback request_id=%s", request_id)
        from .runner import drain

        drain(request_id, deadline_ms)


@contextmanager
def invocation_scope(
    context: Any = None,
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
) -> Iterator[str]:
    """Create, bind, seal, and finalize a single invocation's afterwork queue."""
    if local_mode not in ("sync", "drop"):
        raise ValueError("local_mode must be 'sync' or 'drop'")

    resolved_margin = max(0, drain_buffer_ms) if drain_buffer_ms is not None else deadline_margin_ms
    request_id = getattr(context, "aws_request_id", None) or uuid.uuid4().hex
    registry.create(
        request_id,
        deadline_margin_ms=resolved_margin,
        on_dropped=on_dropped,
        on_error=on_error,
        on_timeout=on_timeout,
        on_offload=on_offload,
        offload_threshold_ms=offload_threshold_ms,
        local_mode=local_mode,
        max_jobs=max_jobs,
        timeout_s=timeout_s,
    )
    token = set_invocation(Invocation(request_id=request_id, context=context))
    try:
        yield request_id
    finally:
        registry.seal(request_id)
        reset_invocation(token)
        _finalize(
            request_id,
            local_mode=local_mode,
            on_dropped=on_dropped,
        )
