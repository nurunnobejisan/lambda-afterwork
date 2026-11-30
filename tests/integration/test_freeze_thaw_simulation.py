"""Simulated AWS Lambda freeze/thaw & warm-start isolation tests."""

from __future__ import annotations

import asyncio
import time
from contextvars import ContextVar

from lambda_afterwork import Extension, after_response, defer, registry
from tests.fake_lambda import fake_lambda

_trace_id: ContextVar[str] = ContextVar("trace_id", default="unset")


class _DeadlineContext:
    def __init__(self, request_id: str, deadline_ms: int) -> None:
        self.aws_request_id = request_id
        self.deadline_ms = deadline_ms

    def get_remaining_time_in_millis(self) -> int:
        return max(0, int(self.deadline_ms - time.time() * 1000))


def test_warm_start_freeze_thaw_sync_and_async_handlers(monkeypatch) -> None:
    completed: list[tuple[str, str, str]] = []

    async def async_audit(label: str, rid: str) -> None:
        await asyncio.sleep(0.005)
        completed.append((label, rid, _trace_id.get()))

    def sync_audit(label: str, rid: str) -> None:
        completed.append((label, rid, _trace_id.get()))

    @after_response(drain_buffer_ms=200)
    def sync_handler(event, context):
        token = _trace_id.set(event["trace"])
        try:
            defer(sync_audit, "sync", context.aws_request_id)
            defer(async_audit, "async", context.aws_request_id)
        finally:
            _trace_id.reset(token)
        return {"ok": True}

    @after_response(drain_buffer_ms=200)
    async def async_handler(event, context):
        token = _trace_id.set(event["trace"])
        try:
            defer(async_audit, "async-handler-job", context.aws_request_id)
        finally:
            _trace_id.reset(token)
        return {"ok": True}

    with fake_lambda() as server:
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
        extension = Extension(server.endpoint).start()
        try:
            for idx in range(1, 4):
                deadline_ms = int(time.time() * 1000) + 5000
                rid = f"warm-sync-{idx}"
                server.invoke(rid, {"trace": f"t-{idx}"}, deadline_ms)
                ev = server.runtime_next()
                ctx = _DeadlineContext(rid, deadline_ms)
                resp = sync_handler(ev, ctx)
                server.post_response(rid, resp)
                assert server.wait_extension_done(5)

            # Warm reuse with async handler
            deadline_ms = int(time.time() * 1000) + 5000
            rid_async = "warm-async-4"
            server.invoke(rid_async, {"trace": "t-4"}, deadline_ms)
            ev = server.runtime_next()
            ctx = _DeadlineContext(rid_async, deadline_ms)
            resp = asyncio.run(async_handler(ev, ctx))
            server.post_response(rid_async, resp)
            assert server.wait_extension_done(5)
        finally:
            extension.stop()

    assert len(registry) == 0
    assert completed == [
        ("sync", "warm-sync-1", "t-1"),
        ("async", "warm-sync-1", "t-1"),
        ("sync", "warm-sync-2", "t-2"),
        ("async", "warm-sync-2", "t-2"),
        ("sync", "warm-sync-3", "t-3"),
        ("async", "warm-sync-3", "t-3"),
        ("async-handler-job", "warm-async-4", "t-4"),
    ]


def test_freeze_thaw_respects_drain_buffer_and_drops_remaining(monkeypatch) -> None:
    ran: list[str] = []
    dropped: list[str] = []

    def slow_job() -> None:
        time.sleep(0.15)
        ran.append("first")

    def skipped_job() -> None:
        ran.append("second")

    @after_response(
        drain_buffer_ms=400,
        on_dropped=lambda job, reason: dropped.append(reason),
    )
    def handler(event, context):
        defer(slow_job)
        defer(skipped_job)
        return {"ok": True}

    with fake_lambda() as server:
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
        extension = Extension(server.endpoint).start()
        try:
            deadline_ms = int(time.time() * 1000) + 500
            rid = "deadline-req-1"
            server.invoke(rid, {}, deadline_ms)
            ev = server.runtime_next()
            ctx = _DeadlineContext(rid, deadline_ms)
            resp = handler(ev, ctx)
            server.post_response(rid, resp)
            assert server.wait_extension_done(5)
        finally:
            extension.stop()

    assert ran == ["first"]
    assert len(dropped) == 1
    assert "deadline" in dropped[0]
    assert len(registry) == 0
