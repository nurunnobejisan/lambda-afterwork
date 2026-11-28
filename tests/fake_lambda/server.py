"""Fake Lambda Runtime + Extensions API for local tests. Never calls AWS."""

import json
import threading
import time
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Generator, Optional
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class FakeLambdaState:
    def __init__(self) -> None:
        self.cond = threading.Condition()
        self.current: Optional[Dict[str, Any]] = None
        self.runtime_consumed = False
        self.extension_consumed = False
        self.runtime_done = False
        self.extension_done = False
        self.responses: Dict[str, Any] = {}
        self.extension_next_calls: list[float] = []
        self.extension_events: list[Dict[str, Any]] = []
        self.init_errors: list[Dict[str, Any]] = []
        self.exit_errors: list[Dict[str, Any]] = []
        self.fail_register: bool = False
        self.event_next_failures: int = 0
        self.stopped = False

    def invoke(self, request_id: str, payload: Any, deadline_ms: int, timeout: float = 5.0) -> None:
        with self.cond:
            end = time.monotonic() + timeout
            while self.current is not None and not (self.runtime_done and self.extension_done):
                if time.monotonic() > end:
                    raise TimeoutError("previous fake invocation did not finish")
                self.cond.wait(0.05)
            self.current = {
                "request_id": request_id,
                "payload": payload,
                "deadline_ms": deadline_ms,
            }
            self.runtime_consumed = False
            self.extension_consumed = False
            self.runtime_done = False
            self.extension_done = False
            self.cond.notify_all()

    def wait_extension_done(self, timeout: float = 5.0) -> bool:
        with self.cond:
            end = time.monotonic() + timeout
            while not self.extension_done and time.monotonic() < end:
                self.cond.wait(0.05)
            return self.extension_done

    def snapshot(self) -> Dict[str, Any]:
        with self.cond:
            return {
                "current": dict(self.current) if self.current else None,
                "runtime_consumed": self.runtime_consumed,
                "extension_consumed": self.extension_consumed,
                "runtime_done": self.runtime_done,
                "extension_done": self.extension_done,
                "responses": dict(self.responses),
                "extension_next_calls": list(self.extension_next_calls),
                "extension_events": [dict(event) for event in self.extension_events],
                "init_errors": [dict(err) for err in self.init_errors],
                "exit_errors": [dict(err) for err in self.exit_errors],
            }


class Handler(BaseHTTPRequestHandler):
    state: FakeLambdaState

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        value = json.loads(raw.decode("utf-8"))
        return value if isinstance(value, dict) else {}

    def _json(
        self, code: int, payload: Any, extra_headers: Optional[Dict[str, str]] = None
    ) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)

    def _runtime_payload(self) -> Dict[str, Any]:
        current = self.state.current
        assert current is not None
        return {
            "event": current["payload"],
            "request_id": current["request_id"],
            "deadline_ms": current["deadline_ms"],
        }

    def _extension_payload(self) -> Dict[str, Any]:
        current = self.state.current
        assert current is not None
        payload: Dict[str, Any] = {
            "eventType": "INVOKE",
            "requestId": current["request_id"],
            "deadlineMs": current["deadline_ms"],
            "invokedFunctionArn": "arn:aws:lambda:fake:000000000000:function:fake",
            "tracing": {"type": "X-Amzn-Trace-Id", "value": "Root=fake"},
        }
        self.state.extension_events.append(payload)
        return payload

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        body = self._body()

        if path == "/2020-01-01/extension/register":
            if self.state.fail_register:
                self._json(500, {"error": "injected register failure"})
                return
            if not self.headers.get("Lambda-Extension-Name"):
                self._json(400, {"error": "missing Lambda-Extension-Name"})
                return
            identifier = "ext-" + uuid.uuid4().hex
            self._json(
                200,
                {"functionName": "fake", "functionVersion": "$LATEST", "handler": "fake"},
                {"Lambda-Extension-Identifier": identifier},
            )
            return

        if path == "/2020-01-01/extension/init/error":
            with self.state.cond:
                self.state.init_errors.append(
                    {
                        "error_type": self.headers.get("Lambda-Extension-Function-Error-Type"),
                        "identifier": self.headers.get("Lambda-Extension-Identifier"),
                        "body": body,
                    }
                )
                self.state.cond.notify_all()
            self._json(202, {"status": "OK"})
            return

        if path == "/2020-01-01/extension/exit/error":
            with self.state.cond:
                self.state.exit_errors.append(
                    {
                        "error_type": self.headers.get("Lambda-Extension-Function-Error-Type"),
                        "identifier": self.headers.get("Lambda-Extension-Identifier"),
                        "body": body,
                    }
                )
                self.state.cond.notify_all()
            self._json(202, {"status": "OK"})
            return

        if path == "/control/invoke":
            request_id = str(body.get("request_id", uuid.uuid4().hex))
            deadline_ms = int(body.get("deadline_ms", time.time() * 1000 + 5000))
            self.state.invoke(request_id, body.get("payload", {}), deadline_ms)
            self._json(202, {"request_id": request_id})
            return

        if path.startswith("/2018-06-01/runtime/invocation/") and path.endswith("/response"):
            request_id = path.split("/")[-2]
            with self.state.cond:
                self.state.responses[request_id] = body
                self.state.runtime_done = True
                self.state.cond.notify_all()
            self._json(202, {"ok": True})
            return

        self._json(404, {"error": "not found"})

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path

        if path == "/control/state":
            self._json(200, self.state.snapshot())
            return

        if path == "/2018-06-01/runtime/invocation/next":
            with self.state.cond:
                while True:
                    if self.state.stopped:
                        break
                    if self.state.current is not None and not self.state.runtime_consumed:
                        self.state.runtime_consumed = True
                        payload = self._runtime_payload()
                        break
                    if (
                        self.state.current is not None
                        and self.state.runtime_consumed
                        and not self.state.runtime_done
                    ):
                        self.state.runtime_done = True
                        self.state.cond.notify_all()
                    self.state.cond.wait(0.05)
            if self.state.stopped:
                self._json(503, {"error": "stopped"})
            else:
                self._json(
                    200,
                    payload["event"],
                    {
                        "Lambda-Runtime-Aws-Request-Id": payload["request_id"],
                        "Lambda-Runtime-Deadline-Ms": str(payload["deadline_ms"]),
                    },
                )
            return

        if path == "/2020-01-01/extension/event/next":
            inject_fail = False
            with self.state.cond:
                self.state.extension_next_calls.append(time.monotonic())
                if self.state.event_next_failures > 0:
                    self.state.event_next_failures -= 1
                    inject_fail = True
            if inject_fail:
                self._json(500, {"error": "injected event/next failure"})
                return
            with self.state.cond:
                while True:
                    if self.state.stopped:
                        break
                    if self.state.current is not None and not self.state.extension_consumed:
                        self.state.extension_consumed = True
                        payload = self._extension_payload()
                        break
                    if (
                        self.state.current is not None
                        and self.state.extension_consumed
                        and not self.state.extension_done
                    ):
                        self.state.extension_done = True
                        self.state.cond.notify_all()
                    self.state.cond.wait(0.05)
            if self.state.stopped:
                self._json(503, {"error": "stopped"})
            else:
                self._json(200, payload)
            return

        self._json(404, {"error": "not found"})


class FakeLambdaServer:
    def __init__(self) -> None:
        self.state = FakeLambdaState()
        handler = type("BoundHandler", (Handler,), {"state": self.state})
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> "FakeLambdaServer":
        self.thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        with self.state.cond:
            self.state.stopped = True
            self.state.cond.notify_all()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    @property
    def endpoint(self) -> str:
        return "127.0.0.1:{0}".format(self.httpd.server_port)

    def invoke(self, request_id: str, payload: Any, deadline_ms: int) -> None:
        self._request(
            "/control/invoke",
            {"request_id": request_id, "payload": payload, "deadline_ms": deadline_ms},
        )

    def runtime_next(self) -> Any:
        request = Request("http://" + self.endpoint + "/2018-06-01/runtime/invocation/next")
        with urlopen(request, timeout=2) as response:
            return json.loads(response.read().decode("utf-8"))

    def post_response(self, request_id: str, response: Any) -> None:
        self._request(
            "/2018-06-01/runtime/invocation/{0}/response".format(request_id), response
        )

    def wait_extension_done(self, timeout: float = 5.0) -> bool:
        return self.state.wait_extension_done(timeout)

    def wait_extension_next_call(self, after_count: int, timeout: float = 5.0) -> bool:
        with self.state.cond:
            end = time.monotonic() + timeout
            while len(self.state.extension_next_calls) <= after_count and time.monotonic() < end:
                self.state.cond.wait(0.005)
            return len(self.state.extension_next_calls) > after_count

    def snapshot(self) -> Dict[str, Any]:
        return self.state.snapshot()

    def _request(self, path: str, body: Any) -> Any:
        request = Request(
            "http://" + self.endpoint + path,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            return json.loads(response.read().decode("utf-8"))


@contextmanager
def fake_lambda() -> Generator[FakeLambdaServer, None, None]:
    with FakeLambdaServer() as server:
        yield server
