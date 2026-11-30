# Your Lambda Is Silently Dropping Work

When an AWS Lambda handler returns its response, the execution environment doesn't stay awake to finish whatever you left running in the background. It **freezes**.

If your Python handler called `asyncio.create_task()`, spawned a `threading.Thread`, or submitted work to a `ThreadPoolExecutor` without waiting for it, that work is either **silently lost** (event loop exits) or **frozen mid-flight** until the container happens to thaw for the next invocation—minutes later, or never.

And if you're using **FastAPI + Mangum** and reached for `BackgroundTasks`, you hit the opposite surprise: `BackgroundTasks` runs *before* Mangum returns the API Gateway response, adding tail latency directly to your caller's request.

## Why This Happens

In a traditional server (Uvicorn, Gunicorn), the process keeps running after sending HTTP bytes. On AWS Lambda:

1. **Init**: Lambda initializes your module.
2. **Invoke**: Your handler runs and returns a response to the Runtime API.
3. **Freeze**: As soon as the runtime signals `/next`, AWS Lambda freezes the vCPU.

AWS documents a supported escape hatch: **internal extensions**. An internal extension is a thread inside your Lambda process that registers during Init for `INVOKE` events. Lambda will not freeze the execution environment until **both** the runtime and every registered extension have called `/event/next`.

## Enter `lambda-afterwork`

`lambda-afterwork` packages that internal-extension lifecycle into a zero-dependency Python library, a FastAPI/Mangum adapter, and a static analyzer (`AW001`–`AW004`).

### Plain Lambda Handler

```python
from lambda_afterwork import after_response, defer

@after_response(drain_buffer_ms=500)
def handler(event, context):
    defer(send_receipt, event["order_id"])
    return {"statusCode": 200, "body": "ok"}
```

### FastAPI + Mangum (Including `BackgroundTasks`)

```python
from fastapi import BackgroundTasks, Depends, FastAPI
from mangum import Mangum
from lambda_afterwork.fastapi import Afterwork, wrap

app = FastAPI()

@app.post("/todos")
async def create(bg: BackgroundTasks, afterwork: Afterwork = Depends(Afterwork)):
    afterwork.defer(index_todo, "todo-id")
    bg.add_task(send_audit_log, "todo-id")  # intercepted and drained post-response
    return {"ok": True}

handler = wrap(Mangum(app, lifespan="off"), app)
```

### Local Benchmark (Simulated Freeze/Thaw)

Running `bench/latency_and_drop_benchmark.py` against our local Extensions API simulator (`FakeLambdaServer`) with a 25 ms async background task across 10 invocations:

| Pattern | Completed | Dropped | p50 Response Latency |
| --- | --- | --- | --- |
| `Mangum + asyncio.create_task()` (unwrapped) | 0 / 10 | 10 / 10 | 0.08 ms |
| `Mangum + BackgroundTasks` (unwrapped) | 10 / 10 | 0 / 10 | 27.18 ms |
| `lambda-afterwork + Mangum` | 10 / 10 | 0 / 10 | 0.68 ms |

### Catching Bugs Before Deploy (`AW001`–`AW004`)

```bash
pip install lambda-afterwork
lambda-afterwork check src/ --format github
```

Or run it as a `flake8` plugin (`flake8 --select=AW`) in CI.

## When *Not* to Use `lambda-afterwork`

Post-response extension work still counts toward Lambda's `timeout` and billed duration. For durable, retried, or multi-minute jobs, use **SQS**, **EventBridge**, or **Step Functions**—and use `lambda-afterwork`'s `on_offload` hook to automatically forward tasks to SQS when `get_remaining_time_in_millis()` drops below your threshold.
