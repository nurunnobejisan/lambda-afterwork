"""Per-context invocation handle used by defer()."""

from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any, Optional

from .queue import registry


@dataclass(frozen=True)
class Invocation:
    request_id: str
    context: Any


_current: ContextVar[Optional[Invocation]] = ContextVar(
    "lambda_afterwork_invocation", default=None
)


def current_invocation() -> Optional[Invocation]:
    return _current.get()


def set_invocation(invocation: Invocation) -> Token[Optional[Invocation]]:
    if registry.registered is False and _is_lambda_env():
        raise RuntimeError(
            "lambda-afterwork was imported after Init; the Extensions API "
            "registration window is closed. Import lambda_afterwork at module top level."
        )
    return _current.set(invocation)


def reset_invocation(token: Token[Optional[Invocation]]) -> None:
    _current.reset(token)


def _is_lambda_env() -> bool:
    import os

    return "AWS_LAMBDA_RUNTIME_API" in os.environ
