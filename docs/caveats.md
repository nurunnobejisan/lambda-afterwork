# Caveats

- Post-response work still counts toward function timeout and billed duration. The environment cannot take the next request until the drain finishes.
- `deadline_margin_ms` defaults to 500. At or below the margin, remaining jobs are not started and go to `on_dropped(job, reason)` (default: structured ERROR log).
- Exceptions in jobs go to `on_error(job, exc)` (default: ERROR log with traceback). They never affect an already-sent response.
- FIFO per invocation, no retries. Durable work belongs in SQS/EventBridge or Step Functions, not here.
- The queue registry is cleared after each drain; only that registry is shared mutable state.
- Lambda accepts extension registration during Init. Import `lambda_afterwork` at the top level of your handler module so registration happens before the first invocation. If registration fails, the `RuntimeError` includes this guidance and preserves the original exception (`tests/unit/test_registration.py`).
- Response streaming, SnapStart, and Lambda Managed Instances are **not measured by this project**. Opened AWS docs say response streaming is Node.js/custom-runtime only and Managed Instances cannot register for `INVOKE`; explicit errors are planned, not claimed. Do not assume support.

## Event-loop-bound clients

Deferred coroutines run in a fresh `asyncio.run()` loop inside the extension thread. A client created on the request loop cannot be reused there. The failure is real and tested:

```python
client = asyncio.run(make_client())  # bound to loop A

async def bad_job():
    await client.get()  # drain runs on loop B -> RuntimeError

@after_response
def handler(event, context):
    defer(bad_job)
    return {"ok": True}
```

The documented fix is to create the client inside the deferred coroutine (or pass plain data and let the job construct its own resources):

```python
async def good_job():
    client = make_client()  # created in the drain loop
    return await client.get()
```
