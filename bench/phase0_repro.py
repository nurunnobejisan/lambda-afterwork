"""Phase 0 reproducer for lambda-afterwork.

LOCAL FAKE ONLY -- this module never calls AWS.  The Lambda "freeze" is modelled
with a threading.Event gate: work queued by a thread is released only when the
harness simulates the next invocation (thaw).  Real-Lambda cells in the report
now read "AWS benchmark: coming in v0.1"; published AWS documentation is
cited separately and is not presented as our measurement.
"""

import asyncio
import json
import platform
import threading
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from typing import Any, Callable, Dict, List

from fastapi import BackgroundTasks, FastAPI
from mangum import Mangum

ROOT = Path(__file__).resolve().parents[1]
RESULTS_PATH = ROOT / "docs" / "evidence" / "phase0-local.json"

BLOG = "https://aws.amazon.com/blogs/compute/running-code-after-returning-a-response-from-an-aws-lambda-function/"
EXT_API = "https://docs.aws.amazon.com/lambda/latest/dg/runtimes-extensions-api.html"
ISSUE = "https://github.com/aws/aws-lambda-python-runtime-interface-client/issues/113"
FASTAPI_DISCUSSION = "https://github.com/fastapi/fastapi/discussions/7714"


class FakeContext:
    """Minimal Lambda context for the local handler simulations."""

    aws_request_id = "phase0-fake-request"

    def get_remaining_time_in_millis(self) -> int:
        return 30_000


def fake_event(path: str = "/work") -> Dict[str, Any]:
    """Minimal API Gateway-proxy shaped event accepted by Mangum."""
    return {
        "resource": path,
        "httpMethod": "GET",
        "path": path,
        "rawPath": path,
        "headers": {"host": "example.invalid"},
        "multiValueHeaders": {},
        "queryStringParameters": None,
        "multiValueQueryStringParameters": None,
        "pathParameters": None,
        "stageVariables": None,
        "requestContext": {
            "requestId": "phase0-fake-request",
            "resourcePath": path,
            "httpMethod": "GET",
            "path": path,
            "stage": "test",
            "identity": {"sourceIp": "127.0.0.1"},
        },
        "body": None,
        "isBase64Encoded": False,
    }


def _wait_for(flag: List[float], timeout: float = 0.5) -> bool:
    deadline = time.monotonic() + timeout
    while not flag and time.monotonic() < deadline:
        time.sleep(0.002)
    return bool(flag)


def measure_plain_thread() -> Dict[str, Any]:
    done: List[float] = []
    thaw = threading.Event()

    def work() -> None:
        thaw.wait(timeout=1.0)
        done.append(time.monotonic())

    def handler(event: Dict[str, Any], context: FakeContext) -> Dict[str, Any]:
        thread = threading.Thread(target=work, name="phase0-plain", daemon=False)
        thread.start()
        return {"ok": True, "thread_alive_after_return": thread.is_alive()}

    started = time.perf_counter()
    response = handler(fake_event(), FakeContext())
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    before = bool(done)

    thaw.set()
    after_thaw = _wait_for(done)
    return {
        "done_before_return": before,
        "done_after_thaw": after_thaw,
        "response": response,
        "elapsed_ms": elapsed_ms,
        "outcome": "delayed until next invocation (thaw)" if not before and after_thaw else "unexpected",
    }


def measure_create_task() -> Dict[str, Any]:
    done: List[float] = []
    app = FastAPI()

    @app.get("/task")
    async def route() -> Dict[str, Any]:
        async def work() -> None:
            await asyncio.sleep(0.02)
            done.append(time.monotonic())

        asyncio.create_task(work())  # deliberately fire-and-forget
        return {"ok": True}

    handler = Mangum(app, lifespan="off")
    started = time.perf_counter()
    response = handler(fake_event("/task"), FakeContext())
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    before = bool(done)

    # The pending task belonged to the loop Mangum ran and closed. A fresh loop
    # cannot resurrect it; this is what "lost" means in the local fake.
    asyncio.run(asyncio.sleep(0.05))
    after_wait = bool(done)
    return {
        "done_before_return": before,
        "done_after_wait": after_wait,
        "response": response,
        "elapsed_ms": elapsed_ms,
        "outcome": "lost (never completed)" if not before and not after_wait else "unexpected",
    }


def measure_background_tasks() -> Dict[str, Any]:
    done: List[float] = []
    app = FastAPI()

    @app.get("/bg")
    async def route(bg: BackgroundTasks) -> Dict[str, Any]:
        async def work() -> None:
            await asyncio.sleep(0.03)
            done.append(time.monotonic())

        bg.add_task(work)
        return {"ok": True}

    handler = Mangum(app, lifespan="off")
    started = time.perf_counter()
    response = handler(fake_event("/bg"), FakeContext())
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    before = bool(done)
    return {
        "done_before_return": before,
        "done_after_return": bool(done),
        "response": response,
        "elapsed_ms": elapsed_ms,
        "outcome": "runs before response returned (adds latency)" if before else "unexpected",
    }


def measure_daemon_thread() -> Dict[str, Any]:
    done: List[float] = []
    thaw = threading.Event()
    app = FastAPI()

    @app.get("/daemon")
    async def route() -> Dict[str, Any]:
        def work() -> None:
            thaw.wait(timeout=1.0)
            done.append(time.monotonic())

        threading.Thread(target=work, name="phase0-daemon", daemon=True).start()
        return {"ok": True}

    handler = Mangum(app, lifespan="off")
    started = time.perf_counter()
    response = handler(fake_event("/daemon"), FakeContext())
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    before = bool(done)

    thaw.set()
    after_thaw = _wait_for(done)
    return {
        "done_before_return": before,
        "done_after_thaw": after_thaw,
        "response": response,
        "elapsed_ms": elapsed_ms,
        "outcome": "delayed until next invocation (thaw)" if not before and after_thaw else "unexpected",
    }


def build_rows(results: Dict[str, Dict[str, Any]]) -> List[Dict[str, str]]:
    return [
        {
            "pattern": "plain handler: threading.Thread(...).start()",
            "real_lambda": "AWS benchmark: coming in v0.1",
            "local_fake": str(results["plain_thread"]["outcome"]),
            "evidence": f"bench/phase0_repro.py; AWS blog documents freeze until next invocation: {BLOG}",
        },
        {
            "pattern": "Mangum + FastAPI: asyncio.create_task() fire-and-forget",
            "real_lambda": "AWS benchmark: coming in v0.1",
            "local_fake": str(results["create_task"]["outcome"]),
            "evidence": f"bench/phase0_repro.py; Python RIC issue #113 asks for a post-response hook: {ISSUE}",
        },
        {
            "pattern": "Mangum + FastAPI: Starlette BackgroundTasks.add_task()",
            "real_lambda": "AWS benchmark: coming in v0.1",
            "local_fake": str(results["background_tasks"]["outcome"]),
            "evidence": (
                f"bench/phase0_repro.py; FastAPI discussion #7714 reports the same latency on real Lambda: "
                f"{FASTAPI_DISCUSSION}"
            ),
        },
        {
            "pattern": "Mangum + FastAPI: daemon thread",
            "real_lambda": "AWS benchmark: coming in v0.1",
            "local_fake": str(results["daemon_thread"]["outcome"]),
            "evidence": f"bench/phase0_repro.py; AWS blog: threads freeze with the environment: {BLOG}",
        },
    ]


def run_all() -> Dict[str, Any]:
    results: Dict[str, Dict[str, Any]] = {
        "plain_thread": measure_plain_thread(),
        "create_task": measure_create_task(),
        "background_tasks": measure_background_tasks(),
        "daemon_thread": measure_daemon_thread(),
    }
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(),
        "versions": {
            "fastapi": version("fastapi"),
            "starlette": version("starlette"),
            "mangum": version("mangum"),
        },
        "aws_measured": False,
        "results": results,
        "rows": build_rows(results),
    }


def main() -> None:
    payload = run_all()
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {RESULTS_PATH.relative_to(ROOT)} (python {payload['python']}, AWS measured: False)")
    for row in payload["rows"]:
        print(f"- {row['pattern']}: AWS={row['real_lambda']}; fake={row['local_fake']}")


if __name__ == "__main__":
    main()
