"""Regression tests for audit findings #2, #3, #4: registry hygiene, janitor, max_jobs, snapshot."""

import logging
import time

import pytest

from lambda_afterwork import after_response, defer, registry
from lambda_afterwork.queue import AfterworkQueueFull, Job


def test_finding_02_create_replaces_stale_state_with_warning_and_on_dropped(caplog) -> None:
    dropped: list[tuple[str, str]] = []

    def on_dropped(job: Job, reason: str) -> None:
        dropped.append((getattr(job.fn, "__name__", repr(job.fn)), reason))

    registry.create(
        "dup-req",
        deadline_margin_ms=500,
        on_dropped=on_dropped,
        on_error=None,
        local_mode="sync",
    )
    from contextvars import copy_context

    def stale_fn() -> None:
        return None

    registry.add(
        "dup-req",
        Job(
            fn=stale_fn,
            args=(),
            kwargs={},
            context=copy_context(),
            lambda_context=None,
            is_coroutine=False,
        ),
    )

    with caplog.at_level(logging.WARNING, logger="lambda_afterwork"):
        state = registry.create(
            "dup-req",
            deadline_margin_ms=500,
            on_dropped=None,
            on_error=None,
            local_mode="sync",
        )

    try:
        assert state.request_id == "dup-req"
        assert len(state.jobs) == 0
        assert len(dropped) == 1
        assert dropped[0][0] == "stale_fn"
        assert "stale" in dropped[0][1] or "replaced" in dropped[0][1]
        assert "dup-req" in caplog.text
    finally:
        registry.clear("dup-req")


def test_finding_03_orphan_janitor_reaps_expired_states(monkeypatch) -> None:
    dropped: list[str] = []

    def on_dropped(job: Job, reason: str) -> None:
        dropped.append(reason)

    state = registry.create(
        "orphan-req",
        deadline_margin_ms=500,
        on_dropped=on_dropped,
        on_error=None,
        local_mode="sync",
    )
    from contextvars import copy_context

    registry.add(
        "orphan-req",
        Job(
            fn=lambda: None,
            args=(),
            kwargs={},
            context=copy_context(),
            lambda_context=None,
            is_coroutine=False,
        ),
    )
    # Age the state past TTL
    state.created_at = time.monotonic() - 10.0

    monkeypatch.setenv("AFTERWORK_ORPHAN_TTL_S", "1")
    reaped = registry.reap_orphans()
    assert reaped == 1
    assert len(registry) == 0
    assert len(dropped) == 1
    assert "orphan" in dropped[0] or "ttl" in dropped[0]


def test_finding_04_max_jobs_raises_afterwork_queue_full() -> None:
    @after_response(max_jobs=3)
    def handler(event, context):
        for i in range(3):
            defer(lambda idx=i: None)
        with pytest.raises(AfterworkQueueFull):
            defer(lambda: None)
        return {"ok": True}

    assert handler({}, None) == {"ok": True}
    assert len(registry) == 0


def test_finding_04_snapshot_returns_registry_overview() -> None:
    snap = registry.snapshot()
    assert isinstance(snap, dict)
    assert "active_invocations" in snap
    assert "registered" in snap
    assert "wrapped" in snap
