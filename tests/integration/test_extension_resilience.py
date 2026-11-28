"""Regression tests for audit findings #5, #6, #7, #9: extension resilience."""

import time

import pytest

from lambda_afterwork import Extension, after_response, defer
from lambda_afterwork import extension as extension_module
from lambda_afterwork.core import DrainResult
from tests.fake_lambda import fake_lambda


class FakeContext:
    def __init__(self, request_id: str, deadline_ms: int) -> None:
        self.aws_request_id = request_id
        self.deadline_ms = deadline_ms

    def get_remaining_time_in_millis(self) -> int:
        return max(0, int(self.deadline_ms - time.time() * 1000))


def test_finding_05_event_next_single_failure_retries_and_continues(monkeypatch) -> None:
    ran: list[str] = []

    @after_response
    def handler(event, context):
        defer(lambda rid=context.aws_request_id: ran.append(rid))
        return {"ok": True}

    with fake_lambda() as server:
        server.state.event_next_failures = 1
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
        extension = Extension(server.endpoint).start()
        try:
            deadline_ms = int(time.time() * 1000) + 5000
            server.invoke("retry-req", {}, deadline_ms)
            event = server.runtime_next()
            response = handler(event, FakeContext("retry-req", deadline_ms))
            server.post_response("retry-req", response)
            assert server.wait_extension_done(5)
        finally:
            extension.stop()

    assert ran == ["retry-req"]
    assert server.snapshot()["exit_errors"] == []


def test_finding_06_event_next_double_failure_posts_exit_error(monkeypatch) -> None:
    with fake_lambda() as server:
        server.state.event_next_failures = 2
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
        extension = Extension(server.endpoint).start()
        try:
            end = time.monotonic() + 3.0
            while not server.snapshot()["exit_errors"] and time.monotonic() < end:
                time.sleep(0.01)
            exit_errors = server.snapshot()["exit_errors"]
        finally:
            extension.stop()

    assert len(exit_errors) == 1
    assert exit_errors[0]["error_type"]


def test_finding_07_registration_failure_posts_init_error(monkeypatch) -> None:
    with fake_lambda() as server:
        server.state.fail_register = True
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
        extension_module._default_extension = None
        with pytest.raises(RuntimeError, match="could not register"):
            extension_module.start_default()
        init_errors = server.snapshot()["init_errors"]
        extension_module._default_extension = None

    assert len(init_errors) == 1
    assert init_errors[0]["error_type"]


def test_finding_09_drain_exception_never_kills_extension_loop(monkeypatch) -> None:
    calls: list[str] = []

    def flaky_drain(request_id: str, deadline_ms=None) -> DrainResult:
        calls.append(request_id)
        if len(calls) == 1:
            raise RuntimeError("drain exploded")
        from lambda_afterwork import registry

        registry.pop(request_id)
        return DrainResult(0, 0)

    monkeypatch.setattr("lambda_afterwork.extension.drain", flaky_drain)

    @after_response
    def handler(event, context):
        return {"ok": True}

    with fake_lambda() as server:
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
        extension = Extension(server.endpoint).start()
        try:
            for rid in ("drain-err-1", "drain-err-2"):
                deadline_ms = int(time.time() * 1000) + 5000
                server.invoke(rid, {}, deadline_ms)
                event = server.runtime_next()
                response = handler(event, FakeContext(rid, deadline_ms))
                server.post_response(rid, response)
                assert server.wait_extension_done(5)
        finally:
            extension.stop()
            from lambda_afterwork import registry

            registry.clear("drain-err-1")
            registry.clear("drain-err-2")

    assert calls == ["drain-err-1", "drain-err-2"]
