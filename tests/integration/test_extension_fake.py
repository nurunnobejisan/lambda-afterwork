import time

from lambda_afterwork import Extension, after_response, defer
from tests.fake_lambda import fake_lambda


class FakeContext:
    def __init__(self, request_id: str, deadline_ms: int) -> None:
        self.aws_request_id = request_id
        self.deadline_ms = deadline_ms

    def get_remaining_time_in_millis(self) -> int:
        return max(0, int(self.deadline_ms - time.time() * 1000))


def test_extension_drains_only_after_handler_seals_and_does_not_leak(
    monkeypatch,
) -> None:
    seen = []

    def record(tenant: str, request_id: str) -> None:
        seen.append((tenant, request_id))

    @after_response
    def handler(event, context):
        defer(record, event["tenant"], context.aws_request_id)
        assert (event["tenant"], context.aws_request_id) not in seen, (
            "current invocation's job ran while its handler was still active"
        )
        return {"ok": True}

    with fake_lambda() as server:
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
        extension = Extension(server.endpoint).start()
        try:
            for index, tenant in enumerate(["alpha", "beta"], start=1):
                deadline_ms = int(time.time() * 1000) + 5000
                request_id = "req-{0}".format(index)
                server.invoke(request_id, {"tenant": tenant}, deadline_ms)
                event = server.runtime_next()
                context = FakeContext(request_id, deadline_ms)
                response = handler(event, context)
                server.post_response(request_id, response)
                assert server.wait_extension_done(5)
                assert seen[-1] == (tenant, request_id)
                assert server.snapshot()["extension_done"] is True
        finally:
            extension.stop()

    assert seen == [("alpha", "req-1"), ("beta", "req-2")]
