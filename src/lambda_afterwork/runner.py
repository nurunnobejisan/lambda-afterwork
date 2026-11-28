"""Job execution engine with per-job budgets, awaitable support, and overrun logging."""

import asyncio
import inspect
import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

from .queue import Job, default_on_dropped, default_on_error, registry
from .scope import _call_hook

LOG = logging.getLogger("lambda_afterwork")


@dataclass(frozen=True)
class DrainResult:
    ran: int
    dropped: int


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


def _job_budget_s(
    remaining_ms: Optional[int],
    margin_ms: int,
    timeout_s: Optional[float],
) -> Optional[float]:
    rem_s = max(0.0, (remaining_ms - margin_ms) / 1000.0) if remaining_ms is not None else None
    if timeout_s is not None and rem_s is not None:
        return min(timeout_s, rem_s)
    return timeout_s if timeout_s is not None else rem_s


def run_job(job: Job, budget_s: Optional[float] = None) -> str:
    """Execute one deferred job (sync, async, or sync returning an awaitable).

    Returns ``"ran"`` if the job completed, or ``"timeout"`` if an async job was
    cancelled at ``budget_s``.
    """
    if job.is_coroutine:

        async def _run_coro() -> Any:
            coro = job.fn(*job.args, **job.kwargs)
            if budget_s is not None:
                return await asyncio.wait_for(coro, timeout=budget_s)
            return await coro

        try:
            job.context.run(asyncio.run, _run_coro())
        except asyncio.TimeoutError:
            return "timeout"
        return "ran"

    started = time.monotonic()
    result = job.context.run(job.fn, *job.args, **job.kwargs)
    if inspect.isawaitable(result):

        async def _await_result() -> Any:
            if budget_s is not None:
                return await asyncio.wait_for(result, timeout=budget_s)
            return await result

        try:
            job.context.run(asyncio.run, _await_result())
        except asyncio.TimeoutError:
            return "timeout"
        return "ran"

    elapsed = time.monotonic() - started
    if budget_s is not None and elapsed > budget_s:
        LOG.warning(
            "afterwork.overrun fn=%s elapsed_s=%.3f budget_s=%.3f",
            getattr(job.fn, "__name__", repr(job.fn)),
            elapsed,
            budget_s,
        )
    return "ran"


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
            reason = "deadline: {0}ms <= margin {1}ms".format(remaining, state.deadline_margin_ms)
            _call_hook(on_dropped, job, reason)
            dropped += 1
            continue

        budget_s = _job_budget_s(remaining, state.deadline_margin_ms, state.timeout_s)
        try:
            status = run_job(job, budget_s)
            if status == "timeout":
                _call_hook(on_dropped, job, "job_timeout")
                dropped += 1
            else:
                ran += 1
        except BaseException as exc:
            _call_hook(on_error, job, exc)

    return DrainResult(ran, dropped)
