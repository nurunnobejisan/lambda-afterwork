# lambda-afterwork

**Run work after the Lambda response is returned — and flag the patterns that silently lose it.**

> Phase 0 status (28 Nov 2026): local measurements only. No AWS run was performed, so every real-Lambda cell below says **not measured on AWS**. Published AWS/docs links are cited as sources, not as our measurements.

## Why

Local fake measurements from `bench/phase0_repro.py` (Python 3.9.6, FastAPI 0.128.8, Mangum):

| Pattern | Real Lambda (measured) | Local fake (measured) | Evidence |
| --- | --- | --- | --- |
| Plain handler: `threading.Thread(...).start()` | not measured on AWS | delayed until next invocation (thaw) | reproducer; AWS blog documents the freeze |
| Mangum + FastAPI: `asyncio.create_task()` fire-and-forget | not measured on AWS | lost (never completed) | reproducer; Python RIC issue #113 |
| Mangum + FastAPI: Starlette `BackgroundTasks.add_task()` | not measured on AWS | runs before response returned (adds latency) | reproducer; FastAPI discussion #7714 |
| Mangum + FastAPI: daemon thread | not measured on AWS | delayed until next invocation (thaw) | reproducer; AWS blog documents the freeze |

The 10-line problem demo (generic todo API, no client/employer data):

```python
import asyncio
from fastapi import BackgroundTasks, FastAPI
from mangum import Mangum

app = FastAPI()
handler = Mangum(app, lifespan="off")

@app.post("/todos")
async def create(bg: BackgroundTasks):
    bg.add_task(index_todo)       # measured: ran BEFORE the response (~31 ms here)
    asyncio.create_task(email())  # measured: never completed in the local fake
    return {"ok": True}
```

Sources opened for this section:

- [AWS Compute Blog — Running code after returning a response from an AWS Lambda function](https://aws.amazon.com/blogs/compute/running-code-after-returning-a-response-from-an-aws-lambda-function/) — says the environment is frozen after the handler returns and a plain thread freezes until the next invocation; an internal extension thread can keep working if it signals completion only after draining. Also says response streaming is Node.js/custom-runtime only.
- [Lambda Extensions API](https://docs.aws.amazon.com/lambda/latest/dg/runtimes-extensions-api.html) — internal extensions are threads in the runtime process, must register during Init, cannot register for `SHUTDOWN`, and the whole Invoke phase (including extensions) counts toward timeout and billed duration.
- [Lambda extensions overview](https://docs.aws.amazon.com/lambda/latest/dg/lambda-extensions.html) — `PostRuntimeExtensionsDuration` is the metric for extension overhead.
- [aws-lambda-python-runtime-interface-client issue #113](https://github.com/aws/aws-lambda-python-runtime-interface-client/issues/113) — open enhancement request for a supported post-response hook; the issue number was verified by opening it.
- [FastAPI discussion #7714](https://github.com/fastapi/fastapi/discussions/7714) — a real-Lambda report that `BackgroundTasks` completes before the request finishes and adds latency. This is a cited community report, not our AWS measurement.
- [Powertools for AWS Lambda (Python) docs](https://docs.powertools.aws.dev/lambda/python/latest/) — no listed utility provides post-response execution with Mangum; Middleware Factory is described as before/after invocation, not after the caller receives the response.

Gap re-check on 28 Nov 2026: PyPI name `lambda-afterwork` returned 404; `nurunnobejisan/lambda-afterwork` returned 404; GitHub repo search for `lambda-afterwork` and related phrases returned no existing package. No package was found that already wraps Mangum post-response work. The PyPI search HTML page did not render through the fetch tool, so that specific page is not cited as evidence.

## Install

Not published yet. Publishing to TestPyPI/PyPI needs explicit approval (Checkpoint B). For local development, run from a checkout with `src` on `PYTHONPATH`.

## Usage

Plain handler (works on Lambda; locally it drains synchronously after the handler):

```python
from lambda_afterwork import after_response, defer

@after_response
def handler(event, context):
    defer(send_receipt, event["order_id"])
    return {"statusCode": 200, "body": "ok"}
```

FastAPI + Mangum (Phase 2; not implemented yet):

```python
from fastapi import Depends, FastAPI
from mangum import Mangum
from lambda_afterwork.adapters.fastapi import Afterwork, wrap

app = FastAPI()
handler = wrap(Mangum(app), app)
```

`defer()` with contextvars — the tenant/logger/trace values are copied at queue time, not at drain time:

```python
from contextvars import ContextVar

tenant = ContextVar("tenant")

@after_response
def handler(event, context):
    tenant.set(event["tenant"])
    defer(audit, tenant.get())
    tenant.set("other")  # does not affect the queued job
    return {"ok": True}
```

`local_mode="drop"` is available for tests that want to assert what would be lost without the extension; the default is `"sync"` off Lambda.

## How it works

```text
Init:   import lambda_afterwork -> register INVOKE-only internal extension (thread)
Invoke: handler -> defer() copies contextvars into per-request queue -> handler returns
Drain:  extension receives INVOKE -> waits for queue seal -> drains FIFO -> calls /event/next
Freeze: Lambda freezes only after runtime and extension have both called next
```

One-line rationale: the AWS blog's internal-extension pattern keeps a single deployment artifact; the Extensions API requires init-time registration and forbids `SHUTDOWN` for internal extensions.

## Caveats

- Post-response work still counts toward function timeout and billed duration; the environment cannot take the next request until the drain finishes.
- `deadline_margin_ms` defaults to 500. If `get_remaining_time_in_millis()` is at or below the margin, remaining jobs are not started and are sent to `on_dropped(job, reason)` (default: structured ERROR log). Nothing is swallowed silently.
- Exceptions from jobs go to `on_error(job, exc)` (default: ERROR log with traceback) and never affect the already-sent response.
- FIFO per invocation. No retries. Durable work belongs in SQS/EventBridge; this library is best-effort only.
- The queue registry is cleared after each drain. Only the queue registry holds shared mutable state.
- Not measured by this project: response streaming, SnapStart, real-Lambda latency, and Managed Instances. Opened AWS docs say response streaming is Node.js/custom-runtime only and Managed Instances cannot register for `INVOKE`; explicit errors for those cases are planned, not yet claimed.

## Checker

Phase 3+: `lambda-afterwork check src/` with AW001–AW004, JSON output, and `# afterwork: ignore[AW001]` suppressions. Ruff has no third-party plugin system; a flake8 plugin entry point `AW` and a pre-commit hook are planned instead.

## Comparison with alternatives

Phase 1+ will document when SQS/EventBridge, Powertools, or Step Functions are the better choice. Durable work belongs in those services; this library is only for best-effort work that may be dropped when the deadline is reached.

---

Built with ❤️ in Bangladesh 🇧🇩 · by [Nurunnobe Jisan](https://github.com/nurunnobejisan) · part of the **Bangla AI Stack** series.
