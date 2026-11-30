"""Reproducible local benchmark: silent task loss vs. lambda-afterwork.

Runs 100% offline using the simulated Lambda Extensions API server
(``tests.fake_lambda.FakeLambdaServer``) so anyone can reproduce response latency
and task-completion rates without AWS credentials.
"""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import time
from typing import Any, Dict, List

from fastapi import BackgroundTasks, Depends, FastAPI
from mangum import Mangum

from lambda_afterwork import Extension
from lambda_afterwork.fastapi import Afterwork, wrap
from tests.fake_lambda import fake_lambda


class _BenchContext:
    def __init__(self, request_id: str, deadline_ms: int) -> None:
        self.aws_request_id = request_id
        self.deadline_ms = deadline_ms

    def get_remaining_time_in_millis(self) -> int:
        return max(0, int(self.deadline_ms - time.time() * 1000))


def _api_event(request_id: str) -> Dict[str, Any]:
    return {
        "resource": "/bench",
        "httpMethod": "POST",
        "path": "/bench",
        "headers": {"host": "example.invalid", "content-type": "application/json"},
        "multiValueHeaders": {},
        "queryStringParameters": None,
        "multiValueQueryStringParameters": None,
        "pathParameters": None,
        "stageVariables": None,
        "requestContext": {
            "requestId": request_id,
            "resourcePath": "/bench",
            "httpMethod": "POST",
            "path": "/bench",
            "stage": "bench",
            "identity": {"sourceIp": "127.0.0.1"},
        },
        "body": "{}",
        "isBase64Encoded": False,
    }


def bench_unwrapped_create_task(iterations: int = 10) -> Dict[str, Any]:
    completed = 0
    latencies_ms: List[float] = []
    app = FastAPI()

    @app.post("/bench")
    async def route() -> Dict[str, Any]:
        async def work() -> None:
            nonlocal completed
            await asyncio.sleep(0.02)
            completed += 1

        asyncio.create_task(work())
        return {"ok": True}

    handler = Mangum(app, lifespan="off")
    for idx in range(iterations):
        rid = f"raw-ct-{idx}"
        t0 = time.perf_counter()
        handler(_api_event(rid), _BenchContext(rid, int(time.time() * 1000) + 5000))
        latencies_ms.append((time.perf_counter() - t0) * 1000)

    return {
        "pattern": "Mangum + asyncio.create_task() (unwrapped)",
        "iterations": iterations,
        "completed": completed,
        "dropped": iterations - completed,
        "p50_response_ms": round(statistics.median(latencies_ms), 2),
    }


def bench_unwrapped_background_tasks(iterations: int = 10) -> Dict[str, Any]:
    completed = 0
    latencies_ms: List[float] = []
    app = FastAPI()

    @app.post("/bench")
    async def route(bg: BackgroundTasks) -> Dict[str, Any]:
        async def work() -> None:
            nonlocal completed
            await asyncio.sleep(0.025)
            completed += 1

        bg.add_task(work)
        return {"ok": True}

    handler = Mangum(app, lifespan="off")
    for idx in range(iterations):
        rid = f"raw-bg-{idx}"
        t0 = time.perf_counter()
        handler(_api_event(rid), _BenchContext(rid, int(time.time() * 1000) + 5000))
        latencies_ms.append((time.perf_counter() - t0) * 1000)

    return {
        "pattern": "Mangum + BackgroundTasks (unwrapped)",
        "iterations": iterations,
        "completed": completed,
        "dropped": iterations - completed,
        "p50_response_ms": round(statistics.median(latencies_ms), 2),
    }


def bench_afterwork_mangum(iterations: int = 10) -> Dict[str, Any]:
    completed = 0
    latencies_ms: List[float] = []
    app = FastAPI()

    async def work() -> None:
        nonlocal completed
        await asyncio.sleep(0.025)
        completed += 1

    @app.post("/bench")
    async def route(afterwork: Afterwork = Depends(Afterwork)) -> Dict[str, Any]:  # noqa: B008
        afterwork.defer(work)
        return {"ok": True}

    handler = wrap(Mangum(app, lifespan="off"), app)

    with fake_lambda() as server:
        prev = os.environ.get("AWS_LAMBDA_RUNTIME_API")
        os.environ["AWS_LAMBDA_RUNTIME_API"] = server.endpoint
        extension = Extension(server.endpoint).start()
        try:
            for idx in range(iterations):
                rid = f"aw-{idx}"
                deadline_ms = int(time.time() * 1000) + 5000
                server.invoke(rid, _api_event(rid), deadline_ms)
                event = server.runtime_next()
                t0 = time.perf_counter()
                response = handler(event, _BenchContext(rid, deadline_ms))
                latencies_ms.append((time.perf_counter() - t0) * 1000)
                server.post_response(rid, response)
                assert server.wait_extension_done(5)
        finally:
            extension.stop()
            if prev is None:
                os.environ.pop("AWS_LAMBDA_RUNTIME_API", None)
            else:
                os.environ["AWS_LAMBDA_RUNTIME_API"] = prev

    return {
        "pattern": "lambda-afterwork + Mangum (extension drain)",
        "iterations": iterations,
        "completed": completed,
        "dropped": iterations - completed,
        "p50_response_ms": round(statistics.median(latencies_ms), 2),
    }


def main() -> None:
    results = [
        bench_unwrapped_create_task(),
        bench_unwrapped_background_tasks(),
        bench_afterwork_mangum(),
    ]
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
