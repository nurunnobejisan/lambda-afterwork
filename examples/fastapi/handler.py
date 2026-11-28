"""Generic FastAPI + Mangum example for lambda-afterwork."""

from fastapi import Depends, FastAPI
from mangum import Mangum

from lambda_afterwork.adapters.fastapi import Afterwork, wrap

app = FastAPI()


def record_todo(todo_id: str) -> None:
    print("todo queued id={0}".format(todo_id))


@app.post("/todos")
async def create_todo(afterwork: Afterwork = Depends(Afterwork)):
    afterwork.defer(record_todo, "todo-id")
    return {"ok": True}


handler = wrap(Mangum(app, lifespan="off"), app)
