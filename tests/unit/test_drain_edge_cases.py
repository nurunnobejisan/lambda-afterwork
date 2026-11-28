"""Edge cases for deadlines, hooks and registry state transitions."""

from __future__ import annotations

import pytest

from lambda_afterwork import after_response, defer, drain, registry
from lambda_afterwork.core import _call_hook, _remaining_ms
from lambda_afterwork.queue import Job, default_on_error


class _Context:
    def __init__(self, remaining: object = 1000) -> None:
        self.remaining = remaining

    def get_remaining_time_in_millis(self) -> object:
        return self.remaining


def _job(context: object = None) -> Job:
    from contextvars import copy_context

    return Job(
        fn=lambda: None,
        args=(),
        kwargs={},
        context=copy_context(),
        lambda_context=context,
        is_coroutine=False,
    )


def test_deadline_ms_is_authoritative_over_context() -> None:
    import time

    deadline = int(time.time() * 1000) + 5000
    assert (_remaining_ms(_job(_Context(1)), deadline) or 0) > 4000


def test_context_getter_is_used_when_no_event_deadline() -> None:
    assert _remaining_ms(_job(_Context(750)), None) == 750


def test_malformed_context_deadline_reports_error_and_returns_none() -> None:
    errors: list[BaseException] = []

    def on_error(job: Job, exc: BaseException) -> None:
        errors.append(exc)

    original = default_on_error
    try:
        # _remaining_ms uses the module-level hook through the job's invocation
        # state in normal use; here we assert the defensive path stays quiet.
        from lambda_afterwork import core

        core.default_on_error = on_error
        assert _remaining_ms(_job(_Context("nope")), None) is None
        assert len(errors) == 1
    finally:
        core.default_on_error = original


def test_draining_unknown_request_id_is_a_noop() -> None:
    result = drain("never-created")
    assert (result.ran, result.dropped) == (0, 0)


def test_duplicate_request_id_is_rejected() -> None:
    def create() -> None:
        registry.create(
            "dup", deadline_margin_ms=1, on_dropped=None, on_error=None, local_mode="sync"
        )

    create()
    try:
        with pytest.raises(RuntimeError, match="duplicate"):
            create()
    finally:
        registry.clear("dup")


def test_defer_after_seal_is_rejected() -> None:
    seen: list[str] = []
    from lambda_afterwork.context import current_invocation

    @after_response
    def handler(event, context):
        invocation = current_invocation()
        assert invocation is not None
        registry.seal(invocation.request_id)
        with pytest.raises(RuntimeError, match="after the response was sealed"):
            defer(lambda: seen.append("nope"))
        return {"ok": True}

    assert handler({}, None) == {"ok": True}
    assert seen == []


def test_defer_rejects_non_callable_at_queue_time() -> None:
    @after_response
    def handler(event, context):
        with pytest.raises(TypeError, match="expects a callable"):
            defer("not-a-function")  # type: ignore[arg-type]
        return {"ok": True}

    assert handler({}, None) == {"ok": True}
    assert len(registry) == 0


def test_failing_hook_does_not_break_drain() -> None:
    # _call_hook must contain hook failures so one bad hook cannot mask jobs.
    _call_hook(lambda *_: (_ for _ in ()).throw(RuntimeError("bad hook")), _job(), "reason")


def test_handler_exception_still_drains_and_propagates() -> None:
    seen: list[str] = []

    @after_response
    def handler(event, context):
        defer(lambda: seen.append("drained"))
        raise ValueError("handler failed")

    with pytest.raises(ValueError, match="handler failed"):
        handler({}, None)
    assert seen == ["drained"]
    assert len(registry) == 0


def test_invalid_local_mode_is_rejected_at_decoration_time() -> None:
    with pytest.raises(ValueError, match="local_mode"):
        after_response(local_mode="explode")
