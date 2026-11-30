# Changelog

## v0.1.0 (2026-11-30)

### Core Runtime & Lifecycle Engine
- Stdlib-only internal AWS Lambda extension registering for `INVOKE` during Init (`lambda_afterwork.Extension`).
- `@after_response` decorator supporting both `def` and `async def` handlers, `defer()` with `contextvars.copy_context()`, and `invocation_scope` per-request queue isolation keyed by `requestId`.
- Nested `asyncio.create_task()` / `gather` draining within per-job budgets, `drain_buffer_ms` / `deadline_margin_ms` enforcement using authoritative Lambda `deadlineMs`, `on_timeout` / `on_dropped` / `on_error` hooks, and structured JSON overrun/timeout logging.
- Simulated AWS Lambda freeze/thaw and warm-start isolation test suite (`tests/fake_lambda/`).

### FastAPI, Starlette & Mangum Adapter
- `lambda_afterwork.fastapi` (`Afterwork` dependency, `AfterworkMiddleware`, `wrap`) and `lambda_afterwork.mangum` (`AfterworkMangum` / `wrap`).
- Automatic interception of Starlette and FastAPI `BackgroundTasks` into post-response `defer()` so background tasks do not block the API Gateway response.
- `on_offload` and `offload_threshold_ms` escape-hatch hooks for forwarding work to durable queues (e.g., SQS / EventBridge) when remaining invocation time is below threshold.

### Static Analysis CLI & `flake8` Plugin (`AW001`–`AW004`)
- `lambda-afterwork check` AST static analyzer with text, `--json`, and `--format github` annotation outputs.
- `flake8` plugin entrypoint (`AW`) implementing `AW001`–`AW004` with `# noqa` / `# afterwork: ignore[...]` suppression and `executor.shutdown(wait=True)` tracking.

### Benchmarks & Packaging
- Local reproducible benchmark (`bench/latency_and_drop_benchmark.py`): `0/10` dropped and `0.68 ms` p50 response latency with `lambda-afterwork` vs. `10/10` dropped for unwrapped `asyncio.create_task()` and `27.18 ms` p50 for unwrapped `BackgroundTasks`.
- Added `py.typed` marker, PyPI classifiers, Python `3.10`–`3.13` CI matrix, and launch blog draft (`docs/blog/lambda-dropping-work.md`).
