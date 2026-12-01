# lambda-afterwork

<div align="center">

[![CI](https://img.shields.io/github/actions/workflow/status/nurunnobejisan/lambda-afterwork/ci.yml?branch=main&style=flat-square&logo=githubactions&logoColor=white)](https://github.com/nurunnobejisan/lambda-afterwork/actions/workflows/ci.yml)
[![Python 3.10–3.13](https://img.shields.io/badge/python-3.10%E2%80%933.13-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-22c55e?style=flat-square)](LICENSE)
[![Stars](https://img.shields.io/github/stars/nurunnobejisan/lambda-afterwork?style=flat-square&logo=github)](https://github.com/nurunnobejisan/lambda-afterwork/stargazers)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-7c3aed?style=flat-square)](CONTRIBUTING.md)

</div>

**[Docs](docs/index.md)** · **[Contributing](CONTRIBUTING.md)** · **[Report an issue](https://github.com/nurunnobejisan/lambda-afterwork/issues/new/choose)**

**Problem:** work deferred after an AWS Lambda response is silently frozen or lost; Mangum/FastAPI apps make this easy to get wrong.

**Quickstart:**
```bash
git clone https://github.com/nurunnobejisan/lambda-afterwork.git && cd lambda-afterwork
uv venv --python 3.12 .venv && uv pip install -e ".[dev]"
uv run pytest -q
```

**Demo:** a short terminal capture of `lambda-afterwork check` will be added here.

**Example result:** the local fake reproducer shows fire-and-forget tasks being lost; **AWS benchmark: coming in v0.1**.

## Why

AWS benchmark: coming in v0.1. The table below is local-only: models freeze by design and are not evidence of Lambda behaviour. Published AWS/docs links are cited as sources, not as our measurements.

Local fake measurements from `bench/phase0_repro.py`, regenerated on **Python 3.12.16, FastAPI 0.165.0, Starlette 1.10.0, Mangum 0.22.0**. Raw evidence: `docs/evidence/phase0-local.json`.

| Pattern | AWS benchmark | local fake (models freeze by design; not evidence of Lambda behaviour) | Evidence |
| --- | --- | --- | --- |
| Plain handler: `threading.Thread(...).start()` | coming in v0.1 | delayed until next invocation (thaw) | reproducer; AWS blog documents the freeze |
| Mangum + FastAPI: `asyncio.create_task()` fire-and-forget | coming in v0.1 | lost (`10/10` dropped, `0.08 ms` p50) | `bench/latency_and_drop_benchmark.py`; Python RIC issue #113 |
| Mangum + FastAPI: Starlette `BackgroundTasks.add_task()` | coming in v0.1 | runs before response (`0/10` dropped, `27.18 ms` p50) | `bench/latency_and_drop_benchmark.py`; FastAPI discussion #7714 |
| Mangum + FastAPI: daemon thread | coming in v0.1 | delayed until next invocation (thaw) | reproducer; AWS blog documents the freeze |
| **Mangum + FastAPI: `lambda-afterwork` extension drain** | coming in v0.1 | **drained post-response (`0/10` dropped, `0.68 ms` p50)** | `bench/latency_and_drop_benchmark.py` (10 iterations, 25 ms task) |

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

## Examples

Generic SAM templates for a plain handler and a FastAPI/Mangum handler are in [`examples/`](examples/README.md). They have not been deployed; no AWS profile was supplied and no AWS calls were made.

## Usage

Plain handler (works on Lambda; locally it drains synchronously after the handler):

```python
from lambda_afterwork import after_response, defer

@after_response
def handler(event, context):
    defer(send_receipt, event["order_id"])
    return {"statusCode": 200, "body": "ok"}
```

FastAPI + Mangum (implemented):

```python
from fastapi import Depends, FastAPI
from mangum import Mangum
from lambda_afterwork.adapters.fastapi import Afterwork, wrap

app = FastAPI()

@app.post("/todos")
async def create(afterwork: Afterwork = Depends(Afterwork)):
    afterwork.defer(index_todo, "todo-id")
    return {"ok": True}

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

```mermaid
flowchart LR
    Init["Init: import lambda_afterwork<br/>Register INVOKE-only internal extension"] --> Invoke["Invoke: handler runs<br/>defer() copies contextvars into per-request queue"]
    Invoke --> Return["Handler returns HTTP/JSON response<br/>Queue seals (invocation_scope exits)"]
    Return --> Drain["Extension thread drains queue FIFO<br/>Enforces drain_buffer_ms / timeout_s / on_offload"]
    Drain --> Freeze["Extension calls /event/next<br/>Lambda freezes environment until next thaw"]
```

One-line rationale: the AWS blog's internal-extension pattern keeps a single deployment artifact; the Extensions API requires init-time registration and forbids `SHUTDOWN` for internal extensions.

## Caveats

- Post-response work still counts toward function timeout and billed duration; the environment cannot take the next request until the drain finishes.
- `deadline_margin_ms` defaults to 500. On Lambda the INVOKE event's `deadlineMs` is authoritative; at or below the margin, remaining jobs are not started and go to `on_dropped(job, reason)` (default: structured ERROR log). Nothing is swallowed silently.
- Exceptions from jobs go to `on_error(job, exc)` (default: ERROR log with traceback) and never affect the already-sent response.
- A handler that raises still seals its queue and drains it before the error propagates; an unwrapped or empty invocation releases the environment immediately.
- Registration failure during Init raises a clear `RuntimeError` instead of a silent no-op (`tests/unit/test_registration.py`).
- Deferred coroutines run in a fresh `asyncio.run()` loop inside the extension thread. Reusing a client bound to the request loop fails; create the client inside the deferred coroutine instead (tested in `tests/unit/test_loop_bound.py`).
- FIFO per invocation. No retries. Durable work belongs in SQS/EventBridge; this library is best-effort only.
- The queue registry is cleared after each drain. Only the queue registry holds shared mutable state.
- Not measured by this project: response streaming, SnapStart, real-Lambda latency, and Managed Instances. Opened AWS docs say response streaming is Node.js/custom-runtime only and Managed Instances cannot register for `INVOKE`; explicit errors for those cases are planned, not yet claimed.

## Checker

```bash
lambda-afterwork check src/
lambda-afterwork check src/ --format github
lambda-afterwork check src/ --json --glob "src/**/*lambda*.py"
lambda-afterwork check . --exclude "tests/*"          # skip generated or vendored files
```

Exit codes: `0` clean, `1` findings, `2` usage error (for example, a path that does not exist). Suppress a reviewed line with `# afterwork: ignore[AW001]` (or `[ALL]`) or `# noqa: AW001`.

| Code | Pattern Flagged | Why It Fails on Lambda | Recommended Fix |
| --- | --- | --- | --- |
| `AW001` | Unawaited `asyncio.create_task()` / `ensure_future()` | Event loop closes or freezes after response; task is lost | `await` the task or use `defer()` |
| `AW002` | `threading.Thread(...).start()` without `.join()` | Thread freezes immediately on response until next thaw | Join before return, use `defer()`, or offload to SQS |
| `AW003` | `BackgroundTasks.add_task()` in Lambda route | Runs *before* Lambda returns response, adding tail latency | Use `wrap(Mangum(app), app)` / `AfterworkMiddleware` or `defer()` |
| `AW004` | `executor.submit()` without `.result()` / `shutdown(wait=True)` | Worker futures freeze or are dropped when Lambda freezes | Wait on the future, call `shutdown(wait=True)`, or use `defer()` |

Ruff has no third-party plugin system, so this project does **not** claim a ruff rule. The same checks ship as a flake8 plugin under entry point `AW` and as a pre-commit hook. Each flake8 message is prefixed with its code, so standard `--select AW` and `--ignore AW001` work as expected. Rule pages: [AW001](docs/rules/aw001.md), [AW002](docs/rules/aw002.md), [AW003](docs/rules/aw003.md), [AW004](docs/rules/aw004.md).

## Comparison with alternatives

- **SQS / EventBridge**: choose these when the work must be durable, retried, or audited. This library is best-effort only.
- **Step Functions**: choose this for long-running or stateful orchestration beyond one Lambda timeout.
- **Powertools for AWS Lambda (Python)**: no listed utility provides post-response execution with Mangum; its Middleware Factory is before/after invocation, not after the caller receives the response.
- **Starlette/FastAPI BackgroundTasks**: fine when latency inside the request is acceptable; Phase 0 measured it adding latency, not running after the response.

## Project Structure

```text
lambda-afterwork/
├── src/lambda_afterwork/
│   ├── core.py                 # @after_response decorator & defer() API
│   ├── extension.py            # AWS Lambda INVOKE-only internal extension client
│   ├── queue.py / runner.py    # Per-invocation FIFO queue, ContextVar copy & drain runner
│   ├── adapters/fastapi.py     # FastAPI + Mangum wrapper & Afterwork dependency
│   └── checker/                # AST rules (AW001-AW004), CLI & flake8 plugin
├── tests/                      # Unit, checker, phase0, and fake-Lambda integration tests
├── examples/                   # SAM templates for plain & FastAPI/Mangum handlers
├── bench/                      # Local drop/latency reproducer scripts
├── docs/                       # MkDocs Material documentation & rule guides
└── pyproject.toml              # Build, Ruff, and strict Mypy configuration
```

## Contributing & Ecosystem

Contributions are welcome! Browse our **[open `good first issue`s](https://github.com/nurunnobejisan/lambda-afterwork/labels/good%20first%20issue)** (including `#6 Improve late-registration error message`, `#5 Add a plain handler example with SAM template`, `#4 Document an AW002 false positive`, and `#3 Add checker test case for loop.create_task`) and read [CONTRIBUTING.md](CONTRIBUTING.md).

Part of the [`nurunnobejisan`](https://github.com/nurunnobejisan/nurunnobejisan) ecosystem:

- [`fastapi-lambda-starter`](https://github.com/nurunnobejisan/fastapi-lambda-starter) — Production FastAPI + AWS Lambda + DynamoDB starter template
- [`BanglaTau`](https://github.com/nurunnobejisan/BanglaTau) — Executable tool-calling benchmark for Bangla/Banglish agents
- [`niyom`](https://github.com/nurunnobejisan/niyom) — Time-aware knowledge graph, API, and MCP server for Bangladesh Bank circulars

---

Built with ❤️ in Bangladesh 🇧🇩 · by [Nurunnobe Jisan](https://github.com/nurunnobejisan) · part of the **Bangla AI Stack** series. Licensed under [MIT](LICENSE).
