import asyncio

from lambda_afterwork import after_response, defer


class LoopBoundClient:
    """Stands in for an HTTP/database client created on a request event loop."""

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()

    async def get(self) -> str:
        if asyncio.get_running_loop() is not self.loop:
            raise RuntimeError("client bound to a different event loop")
        return "ok"


async def _make_client() -> LoopBoundClient:
    return LoopBoundClient()


def test_reusing_request_loop_client_fails_and_is_reported() -> None:
    client = asyncio.run(_make_client())
    errors = []

    async def bad_job() -> str:
        return await client.get()

    @after_response(on_error=lambda job, exc: errors.append(str(exc)))
    def handler(event, context):
        defer(bad_job)
        return {"ok": True}

    assert handler({}, None) == {"ok": True}
    assert errors == ["client bound to a different event loop"]


def test_documented_fix_creates_the_client_inside_the_deferred_coroutine() -> None:
    seen = []

    async def good_job() -> str:
        client = LoopBoundClient()  # created in the drain loop, not the request loop
        value = await client.get()
        seen.append(value)
        return value

    @after_response
    def handler(event, context):
        defer(good_job)
        return {"ok": True}

    assert handler({}, None) == {"ok": True}
    assert seen == ["ok"]
