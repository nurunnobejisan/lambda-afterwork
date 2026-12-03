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

    def _post_error(self, path: str, error_type: str, message: str) -> None:
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Lambda-Extension-Function-Error-Type": error_type,
            "Lambda-Extension-Name": self.name,
        }
        if self.identifier:
            headers["Lambda-Extension-Identifier"] = self.identifier
        body = json.dumps({"errorMessage": message, "errorType": error_type}).encode("utf-8")
        request = Request(self._url(path), data=body, headers=headers, method="POST")
        try:
            with urlopen(request, timeout=2):
                pass
        except Exception as exc:  # pragma: no cover - best-effort error reporting
            LOG.debug("failed to report extension error to %s: %s", path, exc)

    def start(self) -> "Extension":
        try:
            self.identifier = self._register()
        except Exception as exc:
            self._post_error(
                "/2020-01-01/extension/init/error",
                "Afterwork.InitError",
                str(exc),
            )
            raise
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

    @staticmethod
    def _state_wait_timeout() -> float:
        if not registry.wrapped:
            return 0.02
        raw = os.environ.get("AFTERWORK_STATE_WAIT_MS", "1000")
        try:
            ms = int(raw)
        except ValueError:
            ms = 1000
        return max(0.0, ms / 1000.0)

    def _next_event_with_retry(self) -> Any:
        try:
            return self._next_event()
        except TimeoutError:
            raise
        except Exception as first_exc:
            if self._stop.is_set():
                raise
            LOG.warning("extension /event/next failed, retrying once: %s", first_exc)
            return self._next_event()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                event = self._next_event_with_retry()
            except TimeoutError:
                # Normal long-poll slice expiry; re-check the stop signal.
                continue
            except Exception as exc:
                if self._stop.is_set():
                    return
                LOG.error("extension /event/next failed after retry: %s", exc, exc_info=True)
                self._post_error(
                    "/2020-01-01/extension/exit/error",
                    "Afterwork.ExtensionLoopError",
                    str(exc),
                )
                return

            if event.get("eventType") != "INVOKE":
                continue
            request_id = event.get("requestId")
            if not request_id:
                LOG.error("extension INVOKE event had no requestId")
                continue

            deadline_ms = event.get("deadlineMs")
            request_id = str(request_id)
            registry.wait_for_state(request_id, self._state_wait_timeout())
            if not registry.claim_or_release(request_id):
                continue
            registry.wait_for_seal(request_id, self._seal_timeout(deadline_ms))
            try:
                drain(request_id, deadline_ms if isinstance(deadline_ms, int) else None)
            except Exception as exc:
                LOG.error("extension drain failed for %s: %s", request_id, exc, exc_info=True)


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
                "Registration is only accepted during Init. If you import lambda_afterwork "
                "inside the handler function, move the import to the top level of the handler "
                "module. Check AWS_LAMBDA_RUNTIME_API access if the import is already there."
            ) from exc
    return _default_extension
