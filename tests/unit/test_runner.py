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

    class DeadlineContext:
        aws_request_id = "overrun-req"

        def get_remaining_time_in_millis(self) -> int:
            return max(0, int(deadline_ms - time.time() * 1000))

    with caplog.at_level(logging.WARNING, logger="lambda_afterwork"):
        handler({}, DeadlineContext())

    assert "afterwork.overrun" in caplog.text
    assert ran_second == []
    assert len(dropped) == 1
    assert "deadline" in dropped[0]
    assert len(registry) == 0


def test_async_handler_supported_by_after_response() -> None:
    seen: list[str] = []

    async def send_email(msg: str) -> None:
        await asyncio.sleep(0)
        seen.append(msg)

    @after_response
    async def handler(event, context):
        defer(send_email, event["msg"])
        return {"ok": True}

    result = asyncio.run(handler({"msg": "hello-async"}, None))
    assert result == {"ok": True}
    assert seen == ["hello-async"]
    assert len(registry) == 0


def test_nested_create_task_and_gather_drained_within_budget() -> None:
    seen: list[str] = []

    async def child(label: str) -> None:
        await asyncio.sleep(0.01)
        seen.append(label)

    async def parent() -> None:
        asyncio.create_task(child("nested-task"))  # noqa: AW001
        await asyncio.gather(child("gather-1"), child("gather-2"))

    @after_response(timeout_s=1.0)
    def handler(event, context):
        defer(parent)
        return {"ok": True}

    assert handler({}, None) == {"ok": True}
    assert sorted(seen) == ["gather-1", "gather-2", "nested-task"]
    assert len(registry) == 0


def test_nested_create_task_timeout_triggers_on_timeout_and_on_dropped(caplog) -> None:
    timeouts: list[float] = []
    dropped: list[str] = []
    finished: list[str] = []

    async def slow_child() -> None:
        await asyncio.sleep(0.5)
        finished.append("done")

    async def parent() -> None:
        asyncio.create_task(slow_child())  # noqa: AW001

    @after_response(
        drain_buffer_ms=200,
        timeout_s=0.05,
        on_timeout=lambda job, budget: timeouts.append(budget),
        on_dropped=lambda job, reason: dropped.append(reason),
    )
    def handler(event, context):
        defer(parent)
        return {"ok": True}

    with caplog.at_level(logging.WARNING, logger="lambda_afterwork"):
        handler({}, None)

    assert "afterwork.timeout" in caplog.text
    assert len(timeouts) == 1
    assert dropped == ["job_timeout"]
    assert finished == []
    assert len(registry) == 0
