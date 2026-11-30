import threading
import time

import pytest

from lambda_afterwork import Extension, after_response, defer, registry
from lambda_afterwork.core import DrainResult
from tests.fake_lambda import fake_lambda


class FakeContext:
    def __init__(self, request_id: str, deadline_ms: int) -> None:
        self.aws_request_id = request_id
        self.deadline_ms = deadline_ms

    def get_remaining_time_in_millis(self) -> int:
        return max(0, int(self.deadline_ms - time.time() * 1000))


def _deadline() -> int:
    return int(time.time() * 1000) + 5000


def _start_extension(server, monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
    return Extension(server.endpoint).start()


def test_raising_handler_seals_drains_and_extension_releases_within_50ms(monkeypatch) -> None:
    ran = []

    def job(request_id: str) -> None:
        ran.append((request_id, time.monotonic()))

    @after_response
    def handler(event, context):
        defer(job, context.aws_request_id)
        raise ValueError("handler failed")

    with fake_lambda() as server:
        extension = _start_extension(server, monkeypatch)
        try:
            deadline_ms = _deadline()
            server.invoke("req-raise", {}, deadline_ms)
            event = server.runtime_next()
            with pytest.raises(ValueError, match="handler failed"):
                handler(event, FakeContext("req-raise", deadline_ms))
            server.post_response("req-raise", {"ok": False})

            assert server.wait_extension_done(0.5)
            calls = server.snapshot()["extension_next_calls"]
            assert len(ran) == 1
            assert ran[0][0] == "req-raise"
            assert calls[-1] - ran[0][1] < 0.05
            assert len(registry) == 0
        finally:
            extension.stop()


def test_empty_and_unwrapped_invocations_release_immediately(monkeypatch) -> None:
    def unwrapped(event, context):
        return {"ok": True}

    def make_wrapped():
        @after_response
        def wrapped(event, context):
            return {"ok": True}

        return wrapped

    for request_id, factory in [("unwrapped", lambda: unwrapped), ("empty", make_wrapped)]:
        handler = factory()
        with fake_lambda() as server:
            extension = _start_extension(server, monkeypatch)
            try:
                deadline_ms = _deadline()
                server.invoke(request_id, {}, deadline_ms)
                event = server.runtime_next()
                started_at = time.monotonic()
                handler(event, FakeContext(request_id, deadline_ms))
                server.post_response(request_id, {"ok": True})

                assert server.wait_extension_done(0.05)
                calls = server.snapshot()["extension_next_calls"]
                assert calls[-1] - started_at < 0.05
                assert len(registry) == 0
            finally:
                extension.stop()


def test_back_to_back_invocations_do_not_cross_release(monkeypatch) -> None:
    events = []

    def slow(request_id: str) -> None:
        events.append((request_id, "start", time.monotonic()))
        time.sleep(0.10)
        events.append((request_id, "end", time.monotonic()))

    def fast(request_id: str) -> None:
        events.append((request_id, "run", time.monotonic()))

    @after_response
    def handler(event, context):
        defer(slow if event["n"] == 1 else fast, context.aws_request_id)
        return {"ok": True}

    with fake_lambda() as server:
        extension = _start_extension(server, monkeypatch)
        try:
            deadline_ms = _deadline()
            server.invoke("req-N", {"n": 1}, deadline_ms)
            event = server.runtime_next()
            context_one = FakeContext("req-N", deadline_ms)
            handler(event, context_one)
            invoke_one = server.snapshot()["extension_events"][-1]
            assert invoke_one["requestId"] == context_one.aws_request_id
            assert invoke_one["deadlineMs"] == deadline_ms
            server.post_response("req-N", {"ok": True})

            end = time.monotonic() + 2.0
            while not any(row[0] == "req-N" and row[1] == "start" for row in events):
                assert time.monotonic() < end, "first job never started"
                time.sleep(0.005)

            invoker = threading.Thread(
                target=server.invoke, args=("req-N1", {"n": 2}, deadline_ms)
            )
            invoker.start()
            invoker.join(timeout=5)
            assert not invoker.is_alive()

            event = server.runtime_next()
            context_two = FakeContext("req-N1", deadline_ms)
            handler(event, context_two)
            invoke_two = server.snapshot()["extension_events"][-1]
            assert invoke_two["requestId"] == context_two.aws_request_id
            assert invoke_two["deadlineMs"] == deadline_ms
            server.post_response("req-N1", {"ok": True})
            assert server.wait_extension_done(5)

            first_end = next(row[2] for row in events if row[0] == "req-N" and row[1] == "end")
            second_run = next(row[2] for row in events if row[0] == "req-N1")
            assert second_run > first_end
        finally:
            extension.stop()

    assert len(registry) == 0


def test_extension_drain_uses_invoke_event_request_id_and_deadline(monkeypatch) -> None:
    extension = Extension("127.0.0.1:1")
    extension.identifier = "ext-test"
    calls = []

    def fake_next_event():
        if calls:
            extension.stop()
            return {"eventType": "SHUTDOWN"}
        return {
            "eventType": "INVOKE",
            "requestId": "event-req",
            "deadlineMs": 1234567890123,
        }

    def fake_drain(request_id: str, deadline_ms=None) -> DrainResult:
        calls.append((request_id, deadline_ms))
        return DrainResult(0, 0)

    monkeypatch.setattr(extension, "_next_event", fake_next_event)
    monkeypatch.setattr("lambda_afterwork.extension.drain", fake_drain)
    registry.create(
        "event-req",
        deadline_margin_ms=500,
        on_dropped=None,
        on_error=None,
        local_mode="sync",
    )
    registry.seal("event-req")
    try:
        extension._loop()
    finally:
        registry.clear("event-req")

    assert calls == [("event-req", 1234567890123)]
