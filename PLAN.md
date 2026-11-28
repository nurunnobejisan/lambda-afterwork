# lambda-afterwork plan

Author: Nurunnobe Jisan · GitHub `nurunnobejisan` · Dhaka, Bangladesh · Bangla AI Stack slot 3.
Commit email: `64194094+nurunnobejisan@users.noreply.github.com`.

Hard rules: no employer/client code or names; no secrets or AWS account IDs; no visibility change, publish, deploy, or spend without explicit approval. One session only.

## Phase 0 — verify the problem (28 Nov 2026)

Status: **done locally; stopped before Phase 1**.

### Measured table (local fake only)

| Pattern | Real Lambda (measured) | Local fake (measured) | Raw evidence |
| --- | --- | --- | --- |
| Plain handler: `threading.Thread(...).start()` | not measured on AWS | delayed until next invocation (thaw) | `bench/phase0_results.json`: `done_before_return=false`, `done_after_thaw=true`, ~0.06 ms |
| Mangum + FastAPI: `asyncio.create_task()` fire-and-forget | not measured on AWS | lost (never completed) | `done_before_return=false`, `done_after_wait=false`, ~1.96 ms |
| Mangum + FastAPI: Starlette `BackgroundTasks.add_task()` | not measured on AWS | runs before response returned (adds latency) | `done_before_return=true`, ~31.51 ms for a 30 ms sleep |
| Mangum + FastAPI: daemon thread | not measured on AWS | delayed until next invocation (thaw) | `done_before_return=false`, `done_after_thaw=true`, ~0.54 ms |

The local fake models "freeze" with a `threading.Event` gate; it is not a real Lambda. A real-AWS run needs the user's go-ahead and AWS profile. All real-Lambda cells are therefore `not measured on AWS`.

### Sources opened (cited only)

- AWS Compute Blog post on running code after returning a response: https://aws.amazon.com/blogs/compute/running-code-after-returning-a-response-from-an-aws-lambda-function/
- Lambda Extensions API: https://docs.aws.amazon.com/lambda/latest/dg/runtimes-extensions-api.html
- Lambda extensions overview: https://docs.aws.amazon.com/lambda/latest/dg/lambda-extensions.html
- Python runtime interface client issue #113 (number verified): https://github.com/aws/aws-lambda-python-runtime-interface-client/issues/113
- FastAPI discussion #7714: https://github.com/fastapi/fastapi/discussions/7714
- Powertools for AWS Lambda (Python) docs: https://docs.powertools.aws.dev/lambda/python/latest/

### Gap and name re-check (28 Nov 2026)

- PyPI `lambda-afterwork`: `https://pypi.org/pypi/lambda-afterwork/json` → HTTP 404 (free).
- GitHub `nurunnobejisan/lambda-afterwork`: API → 404 (free). Repo created **private** on 28 Nov 2026; `gh repo view --json visibility,nameWithOwner` returned `PRIVATE`. No visibility edit was requested or made.
- GitHub repo search: `lambda-afterwork`, `lambda extension after response`, `post response lambda python`, `mangum background tasks` → no results.
- Web search surfaced the AWS blog, Mangum, FastAPI discussion #7714, and generic articles; no Python package with a Mangum post-response wrapper.
- Powertools docs list no post-response utility. Middleware Factory is before/after invocation, not after the caller receives the response.
- The PyPI search HTML page did not render through the fetch tool; it is not cited as evidence.

Decision: no blocking existing package found. Continue to Phase 1 only after the user accepts this Phase 0 report.

## Design (implemented in Phase 1)

- `src/lambda_afterwork/extension.py`: synchronous registration during Init for `INVOKE` only, then a daemon thread blocks on `/event/next`. Registration is synchronous so late imports can be detected instead of racing the handler.
- `src/lambda_afterwork/queue.py`: the only shared mutable object. It maps request id → `InvocationState`, seals each queue at handler return, and is popped after drain.
- `src/lambda_afterwork/context.py`: a `ContextVar` holds the current request id/Lambda context. Per-context values are not shared mutable state.
- `src/lambda_afterwork/core.py`: `defer()` copies `contextvars.copy_context()` at queue time; `drain()` runs jobs FIFO, checks `deadline_margin_ms`, and routes dropped/failed jobs to hooks.
- Off Lambda: `@after_response` drains synchronously after the handler (`local_mode="sync"` default) or reports every job as dropped (`local_mode="drop"`).
- On Lambda: the decorator only seals; the extension drains before its next `/event/next`, so the environment is not released early.

Non-obvious choices, in maintainer-sized words:

- Internal extension thread instead of custom runtime: single artifact and the AWS blog's own pattern; the tradeoff is a thread and careful init ordering.
- `INVOKE` only: the Extensions API explicitly forbids internal extensions from registering for `SHUTDOWN`.
- Init-time registration: the API only accepts registration during `Extension init`; later use is a loud `RuntimeError`, not a silent no-op.
- `contextvars.copy_context()` at `defer()` time: a tenant id set before `defer()` is the one the job sees, even if the handler changes it later.

## Pre-Phase-2 verification (28 Nov 2026)

- Python 3.12.16 installed with `uv 0.13.7`; all tests re-run on 3.12. CI matrix added for **3.10, 3.11, 3.12, 3.13** in `.github/workflows/ci.yml`.
- `pytest --collect-only -q`: 10 tests before the added cases.
- Raising handler now seals and drains before re-raising. Extension releases within 50 ms in the fake; empty and unwrapped invocations release immediately.
- Back-to-back invocations cannot cross-release. Extension drain is keyed on the INVOKE event's `requestId`; its `deadlineMs` is authoritative for deadline drops.
- Loop-bound client failure is tested; documented fix is to construct the client inside the deferred coroutine.
- Real AWS not run: the profile was written literally as `<profile-name>` and `aws` is not installed. Budget cap ($1), region (ap-southeast-1), 200-invocation cap, Python 3.12, request-ID logging, and `sam delete` remain **not measured on AWS**. No deploy was attempted, so there is no `sam delete` output to show.

## Phase 2 — FastAPI/Mangum adapter + checker (implemented)

- `src/lambda_afterwork/adapters/fastapi.py`: `Afterwork` dependency and `wrap(Mangum(app), app)`. The adapter does not import FastAPI; the core remains stdlib-only.
- `src/lambda_afterwork/checker/`: AST CLI (`lambda-afterwork check`), JSON output, exit codes, `--glob`, `# afterwork: ignore[AW001]`/`[ALL]` suppressions, and flake8 entry point `AW`.
- Rules AW001–AW004 implemented with docs pages and Phase 0-consistent wording. AW003 says the measured local outcome was **added latency**, not dropped work.
- `.pre-commit-hooks.yaml` added. No ruff-plugin claim is made.
- Docs scaffold added (`mkdocs.yml`, quickstart, how-it-works with sequence diagram, caveats, rules, FAQ).

## Verification totals

- `pytest`: **31 passed** on Python 3.12.16.
- Coverage on `lambda_afterwork/`: **92%** (target ≥90%).
- `ruff check src tests`: all checks passed.
- `mypy --strict src/lambda_afterwork`: no issues in 11 source files.
- Fake Lambda tests cover invoke/response/freeze/deadline, 1,000 tenant-isolation invocations, extension timing, back-to-back release, raising handlers, loop-bound coroutines, and Mangum + FastAPI end-to-end.

## GitHub setup (28 Nov 2026)

- Repo remains **PRIVATE**; `gh repo view --json visibility,nameWithOwner` returns `PRIVATE`. No visibility edit was requested or made.
- Topics added: `aws-lambda`, `serverless`, `fastapi`, `mangum`, `python`, `background-tasks`, `lambda-extensions`, `linter`, `flake8-plugin`.
- Labels: `good first issue`, `help wanted`, `rule-request`, `false-positive`, `docs`, `bug` (plus existing defaults).
- Milestones: `v0.1`, `v0.2`, `v1.0`.
- 8 issues opened, including 4 `good first issue` items (checker case, false-positive docs, example, error message).
- Dependabot config and CodeQL workflow added. Secret scanning / push protection API returned HTTP 422: **not available for this private repository**; revisit only after an approved public state.

## Risks / open questions

- No real-AWS measurement; needs a real profile name and AWS CLI/SAM available. All AWS cells stay `not measured on AWS`.
- Python 3.10/3.11/3.13 are CI-only locally; 3.12.16 is the measured local interpreter. Ruff pyupgrade rules remain off so older syntax stays portable.
- Response streaming, SnapStart, and Managed Instances are not measured; explicit errors are planned, not claimed.
- Repo is still **PRIVATE**. Public release, TestPyPI/PyPI, AWS deploy, and spend still need explicit approval.

## Phase status (5 lines)

- done: Python 3.12 via uv, CI matrix 3.10–3.13, four requested test groups, Phase 2 adapter + AW001–AW004 checker; 31 tests, 92% coverage
- next: Checkpoint A (README, Phase 0 table, full-history gitleaks, no-client-name grep), then release only after approval
- risks: no AWS run (literal `<profile-name>`, no `aws` CLI); streaming/SnapStart unmeasured
- open questions: provide a real AWS profile for an optional measured run? approve profile-preview push or repo visibility change?
- cost spent: $0.00 (pip/uv packages free; no AWS calls)
