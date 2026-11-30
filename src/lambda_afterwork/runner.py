"""Job execution engine with per-job budgets, awaitable support, and overrun logging."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import threading
import time
from contextvars import Context
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Coroutine, Optional

from .queue import Job, default_on_dropped, default_on_error, registry
from .scope import _call_hook

LOG = logging.getLogger("lambda_afterwork")


@dataclass(frozen=True)
class DrainResult:
    ran: int
    dropped: int
    offloaded: int = 0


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


async def _await_with_nested(awaitable: Awaitable[Any], budget_s: Optional[float]) -> Any:
    """Await ``awaitable`` and any nested tasks spawned on the loop within ``budget_s``."""
    deadline = (time.monotonic() + budget_s) if budget_s is not None else None
    current = asyncio.current_task()
    main_task = asyncio.ensure_future(awaitable)

    try:
        if deadline is not None:
            remaining = max(0.0, deadline - time.monotonic())
            result = await asyncio.wait_for(asyncio.shield(main_task), timeout=remaining)
        else:
            result = await main_task

        # Drain any nested asyncio.create_task() calls spawned during execution.
        while True:
            pending = [
                t for t in asyncio.all_tasks() if t is not current and not t.done()
            ]
            if not pending:
                break
            if deadline is not None:
                remaining = max(0.0, deadline - time.monotonic())
                if remaining <= 0.0:
                    raise asyncio.TimeoutError
                await asyncio.wait_for(
                    asyncio.gather(*pending), timeout=remaining
                )
            else:
                await asyncio.gather(*pending)
        return result
    except asyncio.TimeoutError:
        for task in asyncio.all_tasks():
            if task is not current and not task.done():
                task.cancel()
        pending = [t for t in asyncio.all_tasks() if t is not current and not t.done()]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        raise


def _run_in_event_loop(
    job_context: Context, coro_factory: Callable[[], Coroutine[Any, Any, Any]]
) -> Any:
    """Run ``coro_factory()`` under ``job_context``, even if a loop is already running."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return job_context.run(asyncio.run, coro_factory())

    outcome: list[Any] = []
    errors: list[BaseException] = []

    def _worker() -> None:
        try:
            outcome.append(job_context.run(asyncio.run, coro_factory()))
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=_worker, name="lambda-afterwork-loop", daemon=True)
    thread.start()
    thread.join()
    if errors:
        raise errors[0]
    return outcome[0] if outcome else None


def run_job(job: Job, budget_s: Optional[float] = None) -> str:
    """Execute one deferred job (sync, async, or sync returning an awaitable).

    Returns ``"ran"`` if the job completed, or ``"timeout"`` if an async job was
    cancelled at ``budget_s``.
    """
    if job.is_coroutine:

        async def _run_coro() -> Any:
            coro = job.fn(*job.args, **job.kwargs)
            return await _await_with_nested(coro, budget_s)

        try:
            _run_in_event_loop(job.context, _run_coro)
        except asyncio.TimeoutError:
            return "timeout"
        return "ran"

    started = time.monotonic()
    result = job.context.run(job.fn, *job.args, **job.kwargs)
    if inspect.isawaitable(result):

        async def _await_result() -> Any:
            return await _await_with_nested(result, budget_s)

        try:
            _run_in_event_loop(job.context, _await_result)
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
    offloaded = 0

    for job in list(state.jobs):
        remaining = _remaining_ms(job, deadline_ms)
        if state.on_offload is not None and remaining is not None:
            offload_threshold = (
                state.offload_threshold_ms
                if state.offload_threshold_ms is not None
                else state.deadline_margin_ms
            )
            if remaining <= offload_threshold:
                LOG.warning(
                    json.dumps(
                        {
                            "event": "afterwork.offload",
                            "fn": getattr(job.fn, "__name__", repr(job.fn)),
                            "remaining_ms": remaining,
                            "threshold_ms": offload_threshold,
                        }
                    )
                )
                _call_hook(state.on_offload, job, remaining)
                offloaded += 1
                continue

        if remaining is not None and remaining <= state.deadline_margin_ms:
            reason = "deadline: {0}ms <= margin {1}ms".format(remaining, state.deadline_margin_ms)
            LOG.warning(
                json.dumps(
                    {
                        "event": "afterwork.deadline_exceeded",
                        "fn": getattr(job.fn, "__name__", repr(job.fn)),
                        "remaining_ms": remaining,
                        "margin_ms": state.deadline_margin_ms,
                    }
                )
            )
            _call_hook(on_dropped, job, reason)
            dropped += 1
            continue

        budget_s = _job_budget_s(remaining, state.deadline_margin_ms, state.timeout_s)
        try:
            status = run_job(job, budget_s)
            if status == "timeout":
                LOG.warning(
                    json.dumps(
                        {
                            "event": "afterwork.timeout",
                            "fn": getattr(job.fn, "__name__", repr(job.fn)),
                            "budget_s": budget_s,
                        }
                    )
                )
                if state.on_timeout is not None:
                    _call_hook(state.on_timeout, job, budget_s if budget_s is not None else 0.0)
                _call_hook(on_dropped, job, "job_timeout")
                dropped += 1
            else:
                ran += 1
        except BaseException as exc:
            _call_hook(on_error, job, exc)

    return DrainResult(ran, dropped, offloaded)
