"""Generic plain-handler example for lambda-afterwork."""

from lambda_afterwork import after_response, defer


def write_audit(todo_id: str, request_id: str) -> None:
    print("audit todo={0} request={1}".format(todo_id, request_id))


@after_response
def handler(event, context):
    defer(write_audit, event.get("todo_id", "unknown"), context.aws_request_id)
    return {"statusCode": 200, "body": "ok"}
