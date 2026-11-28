"""Internal extension thread for real Lambda environments.

Registration is synchronous during Init; only the blocking /event/next loop runs
in the background thread.  This keeps the registration window deterministic.
"""

import json
import logging
import os
import threading
import time
from typing import Any, Optional
from urllib.request import Request, urlopen

from .core import drain
from .queue import registry

LOG = logging.getLogger("lambda_afterwork")

# Long-poll in short slices so stop() can actually interrupt an idle loop.
EVENT_POLL_TIMEOUT_SECONDS = 1.0


class Extension:
    def __init__(self, endpoint: Optional[str] = None, name: str = "lambda_afterwork") -> None:
        self.endpoint = endpoint or os.environ.get("AWS_LAMBDA_RUNTIME_API")
        if not self.endpoint:
            raise RuntimeError("AWS_LAMBDA_RUNTIME_API is not set; cannot start extension")
        self.name = name
        self.identifier: Optional[str] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    @property
    def registered(self) -> bool:
        return self.identifier is not None

    def start(self) -> "Extension":
        self.identifier = self._register()
        registry.mark_registered()
        self._thread = threading.Thread(
            target=self._loop, name="lambda-afterwork-extension", daemon=True
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=EVENT_POLL_TIMEOUT_SECONDS + 0.5)

    def _url(self, path: str) -> str:
        return "http://" + str(self.endpoint) + path

    def _register(self) -> str:
        body = json.dumps({"events": ["INVOKE"]}).encode("utf-8")
        request = Request(
            self._url("/2020-01-01/extension/register"),
            data=body,
            headers={
                "Content-Type": "application/json",
                "Lambda-Extension-Name": self.name,
            },
            method="POST",
        )
        with urlopen(request, timeout=5) as response:
            identifier = response.headers.get("Lambda-Extension-Identifier")
        if not identifier:
            raise RuntimeError("Extensions API registration did not return an identifier")
        return str(identifier)

    def _next_event(self) -> Any:
        request = Request(
            self._url("/2020-01-01/extension/event/next"),
            headers={"Lambda-Extension-Identifier": str(self.identifier)},
            method="GET",
        )
        with urlopen(request, timeout=EVENT_POLL_TIMEOUT_SECONDS) as response:
            raw = response.read()
        return json.loads(raw.decode("utf-8")) if raw else {}

    @staticmethod
    def _seal_timeout(deadline_ms: Any) -> float:
        if isinstance(deadline_ms, (int, float)):
            return max(0.05, (float(deadline_ms) - time.time() * 1000) / 1000.0)
        return 5.0

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                event = self._next_event()
            except TimeoutError:
                # Normal long-poll slice expiry; re-check the stop signal.
                continue
            except Exception as exc:
                if self._stop.is_set():
                    return
                LOG.error("extension /event/next failed: %s", exc, exc_info=True)
                return

            if event.get("eventType") != "INVOKE":
                continue
            request_id = event.get("requestId")
            if not request_id:
                LOG.error("extension INVOKE event had no requestId")
                continue

            deadline_ms = event.get("deadlineMs")
            request_id = str(request_id)
            # Only wait for a queue that the wrapped handler actually created.
            # An unwrapped handler must release the environment immediately.
            if not registry.wait_for_state(request_id, 0.02):
                continue
            registry.wait_for_seal(request_id, self._seal_timeout(deadline_ms))
            drain(request_id, deadline_ms if isinstance(deadline_ms, int) else None)


_default_extension: Optional[Extension] = None


def start_default() -> Optional[Extension]:
    """Start the singleton extension when imported inside a Lambda init phase."""
    global _default_extension
    if _default_extension is None and os.environ.get("AWS_LAMBDA_RUNTIME_API"):
        try:
            _default_extension = Extension().start()
        except Exception as exc:
            raise RuntimeError(
                "lambda-afterwork could not register its internal extension during Lambda Init. "
                "Registration is only accepted during Init; check AWS_LAMBDA_RUNTIME_API access."
            ) from exc
    return _default_extension
