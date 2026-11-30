"""Regression tests for audit finding #10: defer() validation."""

import pytest

from lambda_afterwork import after_response, defer


def test_finding_10_defer_rejects_coroutine_object_and_closes_it() -> None:
    async def send(value: int) -> int:
        return value

    @after_response
    def handler(event, context):
        coro = send(1)
        with pytest.raises(TypeError, match=r"defer\(send, x\), not defer\(send\(x\)\)"):
            defer(coro)  # type: ignore[arg-type]
        assert coro.cr_frame is None, "coroutine object must be closed to avoid RuntimeWarning"
        return {"ok": True}

    assert handler({}, None) == {"ok": True}


@pytest.mark.parametrize("bad_fn", [None, 123, "not-callable", {}])
def test_finding_10_defer_rejects_non_callable(bad_fn) -> None:
    @after_response
    def handler(event, context):
        with pytest.raises(TypeError, match="callable"):
            defer(bad_fn)
        return {"ok": True}

    assert handler({}, None) == {"ok": True}
