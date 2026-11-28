"""An idle extension must be stoppable without waiting for a Lambda event."""

from __future__ import annotations

import time

from lambda_afterwork import Extension
from tests.fake_lambda import fake_lambda


def test_stop_interrupts_idle_long_poll() -> None:
    with fake_lambda() as server:
        extension = Extension(server.endpoint).start()
        thread = extension._thread
        assert thread is not None
        assert thread.is_alive()

        started = time.monotonic()
        extension.stop()
        elapsed = time.monotonic() - started

        assert not thread.is_alive(), "extension thread did not exit after stop()"
        assert elapsed < 3.0, "stop() took too long: {0:.2f}s".format(elapsed)
        assert extension.registered


def test_stop_is_idempotent() -> None:
    with fake_lambda() as server:
        extension = Extension(server.endpoint).start()
        extension.stop()
        extension.stop()
        assert extension._thread is not None
        assert not extension._thread.is_alive()
