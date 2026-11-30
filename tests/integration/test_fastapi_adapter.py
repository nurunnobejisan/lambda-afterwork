import json
import time
from contextvars import ContextVar

import pytest
from fastapi import BackgroundTasks, Depends, FastAPI
from mangum import Mangum

from lambda_afterwork import Extension, registry
from lambda_afterwork.adapters.fastapi import Afterwork, wrap
from lambda_afterwork.fastapi import AfterworkMiddleware
from lambda_afterwork.mangum import wrap as mangum_wrap
from tests.fake_lambda import fake_lambda

tenant = ContextVar("tenant", default="none")


class FakeContext:
    def __init__(self, request_id: str, deadline_ms: int) -> None:
        self.aws_request_id = request_id
        self.deadline_ms = deadline_ms

    def get_remaining_time_in_millis(self) -> int:
        return max(0, int(self.deadline_ms - time.time() * 1000))


def api_event(request_id: str = "local-req") -> dict:
    return {
        "resource": "/todos",
        "httpMethod": "POST",
        "path": "/todos",
        "headers": {"host": "example.invalid", "content-type": "application/json"},
        "multiValueHeaders": {},
        "queryStringParameters": None,
        "multiValueQueryStringParameters": None,
        "pathParameters": None,
        "stageVariables": None,
        "requestContext": {
            "requestId": request_id,
            "resourcePath": "/todos",
            "httpMethod": "POST",
            "path": "/todos",
            "stage": "test",
            "identity": {"sourceIp": "127.0.0.1"},
        },
        "body": "{}",
        "isBase64Encoded": False,
    }


def build_handler(seen):
    app = FastAPI()

    def record(phase: str, request_id: str) -> None:
        seen.append((phase, request_id, tenant.get(), time.monotonic()))

    @app.post("/todos")
    async def create(afterwork: Afterwork = Depends(Afterwork)) -> dict:  # noqa: B008
        tenant.set("alpha")
        record("queue", afterwork.request_id)
        afterwork.defer(record, "run", afterwork.request_id)
        return {"ok": True}

    return wrap(Mangum(app, lifespan="off"), app)


def test_afterwork_dependency_requires_an_active_invocation() -> None:
    dependency = Afterwork()
    assert dependency() is dependency
    with pytest.raises(RuntimeError, match="wrap\\(Mangum"):
        _ = dependency.request_id


def test_wrap_rejects_invalid_local_mode() -> None:
    with pytest.raises(ValueError, match="local_mode"):
        wrap(Mangum(FastAPI(), lifespan="off"), local_mode="later")


def test_wrap_handler_exception_still_drains() -> None:
    seen = []

    def handler(event, context):
        dependency = Afterwork()
        dependency.defer(lambda: seen.append("ran"))
        raise ValueError("route failed")

    wrapped = wrap(handler)
    with pytest.raises(ValueError, match="route failed"):
        wrapped({}, FakeContext("raise-req", int(time.time() * 1000) + 5000))
    assert seen == ["ran"]
    assert len(registry) == 0


def test_fastapi_adapter_local_drain_and_contextvars() -> None:
    seen = []
    handler = build_handler(seen)
    response = handler(api_event(), FakeContext("local-req", int(time.time() * 1000) + 5000))

    assert response["statusCode"] == 200
    assert json.loads(response["body"])["ok"] is True
    assert [(row[0], row[1], row[2]) for row in seen] == [
        ("queue", "local-req", "alpha"),
        ("run", "local-req", "alpha"),
    ]
    assert seen[1][3] > seen[0][3]
    assert len(registry) == 0


def test_fastapi_mangum_fake_end_to_end(monkeypatch) -> None:
    seen = []
    handler = build_handler(seen)

    with fake_lambda() as server:
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
        extension = Extension(server.endpoint).start()
        try:
            deadline_ms = int(time.time() * 1000) + 5000
            server.invoke("lambda-req", api_event("lambda-req"), deadline_ms)
            event = server.runtime_next()
            handler(event, FakeContext("lambda-req", deadline_ms))
            server.post_response("lambda-req", {"ok": True})

            assert server.wait_extension_done(5)
            assert [(row[0], row[1], row[2]) for row in seen] == [
                ("queue", "lambda-req", "alpha"),
                ("run", "lambda-req", "alpha"),
            ]
            assert seen[1][3] > seen[0][3]
            assert len(registry) == 0
        finally:
            extension.stop()


def test_background_tasks_intercepted_after_response_under_mangum(monkeypatch) -> None:
    import threading

    events: list[tuple[str, str, str, float]] = []
    app = FastAPI()

    async def bg_email(rid: str) -> None:
        events.append(("bg-run", rid, threading.current_thread().name, time.monotonic()))

    @app.post("/todos")
    async def create(bg: BackgroundTasks, afterwork: Afterwork = Depends(Afterwork)) -> dict:  # noqa: B008
        events.append(
            ("route", afterwork.request_id, threading.current_thread().name, time.monotonic())
        )
        bg.add_task(bg_email, afterwork.request_id)  # noqa: AW003
        return {"ok": True}

    handler = mangum_wrap(Mangum(app, lifespan="off"), app)

    with fake_lambda() as server:
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
        extension = Extension(server.endpoint).start()
        try:
            deadline_ms = int(time.time() * 1000) + 5000
            server.invoke("bg-req", api_event("bg-req"), deadline_ms)
            event = server.runtime_next()
            response = handler(event, FakeContext("bg-req", deadline_ms))
            assert response["statusCode"] == 200
            server.post_response("bg-req", response)
            assert server.wait_extension_done(5)
            assert [(r[0], r[1]) for r in events] == [("route", "bg-req"), ("bg-run", "bg-req")]
            assert events[0][2] != "lambda-afterwork-extension"
            assert events[1][2] == "lambda-afterwork-extension"
            assert events[1][3] > events[0][3]
            assert len(registry) == 0
        finally:
            extension.stop()


def test_afterwork_middleware_with_background_tasks_locally() -> None:
    ran: list[str] = []
    app = FastAPI()
    app.add_middleware(AfterworkMiddleware)

    @app.post("/todos")
    async def create(bg: BackgroundTasks) -> dict:
        bg.add_task(lambda: ran.append("mw-bg"))  # noqa: AW003
        return {"ok": True}

    handler = wrap(Mangum(app, lifespan="off"), app)
    response = handler(api_event(), FakeContext("mw-req", int(time.time() * 1000) + 5000))
    assert response["statusCode"] == 200
    assert ran == ["mw-bg"]
    assert len(registry) == 0


def test_offload_hook_forwards_when_remaining_below_threshold(monkeypatch) -> None:
    ran: list[str] = []
    offloaded: list[tuple[str, int]] = []
    app = FastAPI()

    def heavy_task(label: str) -> None:
        ran.append(label)

    @app.post("/todos")
    async def create(afterwork: Afterwork = Depends(Afterwork)) -> dict:  # noqa: B008
        afterwork.defer(heavy_task, "task-1")
        return {"ok": True}

    handler = wrap(
        Mangum(app, lifespan="off"),
        app,
        offload_threshold_ms=2000,
        on_offload=lambda job, rem_ms: offloaded.append((job.args[0], rem_ms)),
    )

    with fake_lambda() as server:
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", server.endpoint)
        extension = Extension(server.endpoint).start()
        try:
            deadline_ms = int(time.time() * 1000) + 800
            server.invoke("offload-req", api_event("offload-req"), deadline_ms)
            event = server.runtime_next()
            response = handler(event, FakeContext("offload-req", deadline_ms))
            server.post_response("offload-req", response)
            assert server.wait_extension_done(5)
        finally:
            extension.stop()

    assert ran == []
    assert len(offloaded) == 1
    assert offloaded[0][0] == "task-1"
    assert offloaded[0][1] <= 2000
    assert len(registry) == 0
