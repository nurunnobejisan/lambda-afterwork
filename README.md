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

Not published yet. Publishing to TestPyPI/PyPI needs explicit approval (Checkpoint B).

## Usage

Phase 1+ (not implemented yet):

```python
from lambda_afterwork import after_response, defer
```

```python
from fastapi import Depends, FastAPI
from mangum import Mangum
from lambda_afterwork.adapters.fastapi import Afterwork, wrap

app = FastAPI()
handler = wrap(Mangum(app), app)
```

```python
# defer() will copy contextvars at queue time (tenant id, logger fields, trace).
defer(send_receipt, order_id)
```

## How it works

Phase 1+ design: an in-process internal extension thread registers during Init with `AWS_LAMBDA_RUNTIME_API`, listens for `INVOKE` events, drains the per-invocation queue, then calls `/event/next` so Lambda may freeze the environment. One-line rationale: the AWS blog's internal-extension pattern keeps a single artifact and avoids a custom runtime; the Extensions API requires init-time registration and forbids `SHUTDOWN` for internal extensions.

## Caveats

Not yet measured by this project: response streaming, SnapStart, and real-Lambda latency. Opened AWS docs say response streaming is Node.js/custom-runtime only, so Python + Mangum is expected to be unsupported; Phase 1 will raise a clear error rather than guess. Lambda Managed Instances cannot register for `INVOKE` events (Extensions API docs), so this library is expected to be unsupported there too.

## Checker

Phase 3+: `lambda-afterwork check src/` with AW001–AW004, JSON output, and `# afterwork: ignore[AW001]` suppressions. Ruff has no third-party plugin system; a flake8 plugin entry point `AW` and a pre-commit hook are planned instead.

## Comparison with alternatives

Phase 1+ will document when SQS/EventBridge, Powertools, or Step Functions are the better choice. Durable work belongs in those services; this library is only for best-effort work that may be dropped when the deadline is reached.

---

Built with ❤️ in Bangladesh 🇧🇩 · by [Nurunnobe Jisan](https://github.com/nurunnobejisan) · part of the **Bangla AI Stack** series.
