"""Regression tests for audit finding #13: runner.py, awaitables, budgets, overruns."""

import asyncio
import functools
import logging
import time

from lambda_afterwork import after_response, defer, registry
from lambda_afterwork.core import drain


def test_finding_13_async_callable_object_and_partial_are_awaited() -> None:
    seen: list[str] = []

    class AsyncCallable:
        async def __call__(self, label: str) -> None:
            await asyncio.sleep(0)
            seen.append(label)

    async def async_fn(label: str) -> None:
        await asyncio.sleep(0)
        seen.append(label)

    @after_response
    def handler(event, context):
        defer(AsyncCallable(), "callable-obj")
        defer(functools.partial(async_fn, "partial-fn"))
        return {"ok": True}

    assert handler({}, None) == {"ok": True}
    assert seen == ["callable-obj", "partial-fn"]
    assert len(registry) == 0


def test_finding_13_async_job_cancelled_at_budget_and_not_counted_as_ran() -> None:
    dropped: list[str] = []
    finished: list[str] = []

    async def slow_async() -> None:
        await asyncio.sleep(0.5)
        finished.append("done")

    class Context:
        aws_request_id = "budget-async-req"

        def get_remaining_time_in_millis(self) -> int:
            return 5000

    registry.create(
        "budget-async-req",
        deadline_margin_ms=500,
        on_dropped=lambda job, reason: dropped.append(reason),
        on_error=None,
        local_mode="sync",
        timeout_s=0.05,
    )
    from contextvars import copy_context

    from lambda_afterwork.queue import Job

    registry.add(
        "budget-async-req",
        Job(
            fn=slow_async,
            args=(),
            kwargs={},
            context=copy_context(),
            lambda_context=Context(),
            is_coroutine=True,
        ),
    )
    registry.seal("budget-async-req")
    result = drain("budget-async-req")

    assert result.ran == 0
    assert result.dropped == 1
    assert dropped == ["job_timeout"]
    assert finished == []
    assert len(registry) == 0


def test_finding_13_sync_overrun_logs_and_drops_remaining_jobs(caplog) -> None:
    dropped: list[str] = []
    ran_second: list[str] = []

    def slow_sync() -> None:
        time.sleep(0.15)

    def second_job() -> None:
        ran_second.append("ran")

    deadline_ms = int(time.time() * 1000) + 600

    @after_response(
        deadline_margin_ms=500,
        timeout_s=0.05,
        on_dropped=lambda job, reason: dropped.append(reason),
    )
    def handler(event, context):
        defer(slow_sync)
        defer(second_job)
        return {"ok": True}

    with caplog.at_level(logging.WARNING, logger="lambda_afterwork"):
        handler({}, type("Ctx", (), {"aws_request_id": "overrun-req", "get_remaining_time_in_millis": lambda self: max(0, int(deadline_ms - time.time() * 1000))})())

    assert "afterwork.overrun" in caplog.text
    assert ran_second == []
    assert len(dropped) == 1
    assert "deadline" in dropped[0]
    assert len(registry) == 0
