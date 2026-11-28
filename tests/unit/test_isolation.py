from contextvars import ContextVar

from lambda_afterwork import after_response, defer, registry

tenant = ContextVar("tenant", default="none")


def test_1000_sequential_invocations_keep_tenant_context_isolated() -> None:
    seen = []

    @after_response
    def handler(event, context):
        defer(lambda: seen.append(tenant.get()))
        return {"ok": True}

    for index in range(1000):
        token = tenant.set("tenant-{0}".format(index))
        try:
            handler({"n": index}, None)
        finally:
            tenant.reset(token)
        assert len(registry) == 0

    assert seen == ["tenant-{0}".format(index) for index in range(1000)]
