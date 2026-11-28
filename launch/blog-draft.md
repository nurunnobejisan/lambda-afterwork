# Your Lambda is silently dropping work

**Draft only — not published. No real-AWS numbers are claimed here.**

The safest lead is the measured local evidence, not a cross-invocation claim:

- In a local fake that models freeze by design, a plain `threading.Thread(...).start()` had not finished before the handler returned and only finished after the simulated next invocation/thaw ([raw evidence](../docs/evidence/phase0-local.json), [reproducer](../bench/phase0_repro.py)).
- In the same local fake, `asyncio.create_task()` fire-and-forget never completed ([raw evidence](../docs/evidence/phase0-local.json), [AW001 rule](../docs/rules/aw001.md)).
- Starlette/FastAPI `BackgroundTasks.add_task()` ran **before** the response and added latency in the local fake: about 31.51 ms for a 30 ms sleep ([raw evidence](../docs/evidence/phase0-local.json), [AW003 rule](../docs/rules/aw003.md)). A FastAPI discussion reports the same latency behaviour from real Lambda, but that is a cited community report, not our AWS measurement ([FastAPI discussion #7714](https://github.com/fastapi/fastapi/discussions/7714)).

Why this happens in Lambda: the AWS Compute Blog explains that the environment is frozen after the handler returns, and that an internal extension can keep working only if the runtime and extension both signal completion after the drain ([AWS Compute Blog](https://aws.amazon.com/blogs/compute/running-code-after-returning-a-response-from-an-aws-lambda-function/)). The Extensions API requires registration during Init, forbids internal extensions from registering for `SHUTDOWN`, and includes extension time in the Invoke phase and billed duration ([Extensions API](https://docs.aws.amazon.com/lambda/latest/dg/runtimes-extensions-api.html)); `PostRuntimeExtensionsDuration` is the metric for that overhead ([extensions overview](https://docs.aws.amazon.com/lambda/latest/dg/lambda-extensions.html)).

What `lambda-afterwork` does: it registers an `INVOKE`-only internal extension during Init, queues deferred jobs by request ID, copies `contextvars` when `defer()` is called, drains FIFO, and calls `/event/next` only after the queue is sealed and drained ([design](../PLAN.md#design-implemented-in-phase-1), [release test](../tests/integration/test_release_timing.py), [isolation test](../tests/unit/test_isolation.py)). A handler that raises still seals and drains its queue ([test](../tests/unit/test_core.py)). Empty or unwrapped invocations release immediately ([test](../tests/integration/test_release_timing.py)).

What we do **not** claim: that work from invocation N was observed running during N+1 on real Lambda, any p50/p95 extension overhead, any `PostRuntimeExtensionsDuration` value, or any real-AWS latency number. No profile was supplied, no SAM stack was deployed, and no AWS calls were made ([bench README](../bench/README.md), [plan](../PLAN.md#phase-15--harden-the-core-28-nov-2026)).

Best-effort work can use `defer()`. Durable work belongs in SQS, EventBridge, or Step Functions ([caveats](../docs/caveats.md)).
