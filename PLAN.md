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

## Design (Phase 1 — pending)

Planned, not implemented: internal extension thread started at import/init; register with `AWS_LAMBDA_RUNTIME_API` for `INVOKE` only; queue per request id; `contextvars.copy_context()` at `defer()`; drain before `/event/next`; fail loudly if registration is not possible.

Non-obvious choices, in maintainer-sized words:

- Internal extension thread instead of custom runtime: single artifact and the AWS blog's own pattern; the tradeoff is a thread and careful init ordering.
- `INVOKE` only: the Extensions API explicitly forbids internal extensions from registering for `SHUTDOWN`.
- Init-time registration: the API only accepts registration during `Extension init`; later use must be a loud error, not a silent no-op.

## Risks / open questions

- No real-AWS measurement yet; needs user go-ahead and their AWS profile.
- Local runner is Python 3.9.6; project target is 3.10–3.13. CI must cover the target matrix.
- Response streaming and SnapStart not measured. Opened AWS blog says response streaming is Node.js/custom-runtime only; Extensions API docs say Lambda Managed Instances cannot register for `INVOKE`.
- Confirmation needed that the user accepts "no existing package found" before implementation continues.

## Phase status (5 lines)

- done: Phase 0 local reproducer, measured table, gap/name re-check, README Why, PLAN
- next: Phase 1 core after user approval
- risks: no AWS run; local Python 3.9 only; streaming/SnapStart unmeasured
- open questions: approve AWS run/profile? accept no-existing-package decision?
- cost spent: $0.00 (pip packages free; no AWS calls)
