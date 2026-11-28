import pytest

from lambda_afterwork import after_response, defer, registry


def test_defer_outside_invocation_is_loud() -> None:
    with pytest.raises(RuntimeError, match="inside @after_response"):
        defer(lambda: None)


def test_sync_and_async_jobs_run_fifo_in_local_mode() -> None:
    seen = []

    async def async_job(value: str) -> None:
        seen.append(value)

    @after_response
    def handler(event, context):
        defer(lambda: seen.append("sync-1"))
        defer(async_job, "async-2")
        defer(lambda: seen.append("sync-3"))
        return {"ok": True}

    assert handler({}, None) == {"ok": True}
    assert seen == ["sync-1", "async-2", "sync-3"]
    assert len(registry) == 0


def test_contextvars_are_copied_at_defer_time() -> None:
    from contextvars import ContextVar

    tenant = ContextVar("tenant", default="none")
    seen = []

    def job() -> None:
        seen.append(tenant.get())

    @after_response
    def handler(event, context):
        tenant.set("alpha")
        defer(job)
        tenant.set("beta")
        return {"ok": True}

    handler({}, None)
    assert seen == ["alpha"]
    assert len(registry) == 0


def test_job_exception_goes_to_on_error_and_not_to_caller() -> None:
    errors = []

    def boom() -> None:
        raise ValueError("job failed")

    @after_response(on_error=lambda job, exc: errors.append(str(exc)))
    def handler(event, context):
        defer(boom)
        return {"ok": True}

    assert handler({}, None) == {"ok": True}
    assert errors == ["job failed"]
    assert len(registry) == 0


def test_deadline_drops_without_starting_job() -> None:
    dropped = []
    started = []

    class Context:
        def get_remaining_time_in_millis(self) -> int:
            return 100

    @after_response(
        deadline_margin_ms=200,
        on_dropped=lambda job, reason: dropped.append(reason),
    )
    def handler(event, context):
        defer(lambda: started.append("should not run"))
        return {"ok": True}

    handler({}, Context())
    assert started == []
    assert len(dropped) == 1
    assert "deadline" in dropped[0]
    assert len(registry) == 0


def test_local_mode_drop_reports_every_job() -> None:
    dropped = []

    @after_response(
        local_mode="drop",
        on_dropped=lambda job, reason: dropped.append(reason),
    )
    def handler(event, context):
        defer(lambda: None)
        defer(lambda: None)
        return {"ok": True}

    handler({}, None)
    assert dropped == ["local_mode=drop", "local_mode=drop"]
    assert len(registry) == 0


def test_handler_exception_still_seals_and_drains() -> None:
    seen = []

    @after_response
    def handler(event, context):
        defer(lambda: seen.append("ran"))
        raise RuntimeError("handler failed")

    with pytest.raises(RuntimeError, match="handler failed"):
        handler({}, None)
    assert seen == ["ran"]
    assert len(registry) == 0
