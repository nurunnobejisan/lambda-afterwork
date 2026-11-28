# Quickstart

Install from a checkout (PyPI release is gated behind explicit approval):

```bash
pip install -e ".[fastapi]"
```

## Plain handler

```python
from lambda_afterwork import after_response, defer

@after_response
def handler(event, context):
    defer(send_receipt, event["order_id"])
    return {"statusCode": 200, "body": "ok"}
```

## FastAPI + Mangum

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

Off Lambda, deferred work runs synchronously after the handler by default. On Lambda, import `lambda_afterwork` at module top level so the internal extension can register during Init.
