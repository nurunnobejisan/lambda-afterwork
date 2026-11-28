"""Regression tests for audit finding #1: P0 extension/handler handoff race."""

import logging
import time

import pytest

from lambda_afterwork import Extension, after_response, defer, registry
from tests.fake_lambda import fake_lambda


class FakeContext:
    def __init__(self, request_id: str, deadline_ms: int) -> None:
        self.aws_request_id = request_id
        self.deadline_ms = deadline_ms

    def get_remaining_time_in_millis(self) -> int:
        return max(0, int(self.deadline_ms - time.time() * 1000))


@pytest.mark.parametrize("delay_ms", [0, 25, 50, 500, 1500])
def test_finding_01_handoff_race_delayed_handler(monkeypatch, caplog, delay_ms: int) -> None:
    ran: list[str] = []

    @after_response
    def handler(event, context):
        defer(lambda rid=context.aws_request_id: ran.append(rid))
        return {"ok": True}

    with caplog.at_level(logging.WARNING, logger="lambda_afterwork"):
        with fake_lambda() as server:
            monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
            extension = Extension(server.endpoint).start()
            try:
                deadline_ms = int(time.time() * 1000) + 5000
                request_id = f"race-{delay_ms}"
                server.invoke(request_id, {}, deadline_ms)
                event = server.runtime_next()
                time.sleep(delay_ms / 1000.0)
                response = handler(event, FakeContext(request_id, deadline_ms))
                server.post_response(request_id, response)
                assert server.wait_extension_done(5)
            finally:
                extension.stop()

    assert ran == [request_id]
    assert len(registry) == 0
    if delay_ms >= 1500:
        assert "afterwork.inline_fallback" in caplog.text


def test_finding_01_handoff_race_at_exact_wait_boundary_no_double_drain(monkeypatch) -> None:
    ran: list[str] = []

    @after_response
    def handler(event, context):
        defer(lambda rid=context.aws_request_id: ran.append(rid))
        return {"ok": True}

    monkeypatch.setenv("AFTERWORK_STATE_WAIT_MS", "40")
    with fake_lambda() as server:
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
        extension = Extension(server.endpoint).start()
        try:
            for attempt in range(5):
                deadline_ms = int(time.time() * 1000) + 5000
                request_id = f"boundary-{attempt}"
                server.invoke(request_id, {}, deadline_ms)
                event = server.runtime_next()
                time.sleep(0.04)
                response = handler(event, FakeContext(request_id, deadline_ms))
                server.post_response(request_id, response)
                assert server.wait_extension_done(5)
        finally:
            extension.stop()

    assert ran == [f"boundary-{i}" for i in range(5)]
    assert len(registry) == 0
