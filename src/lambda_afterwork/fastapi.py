"""Convenience alias for ``lambda_afterwork.adapters.fastapi``."""

from __future__ import annotations

from .adapters.fastapi import Afterwork, AfterworkMiddleware, wrap
from .scope import HookDropped, HookError, HookOffload, HookTimeout

__all__ = [
    "Afterwork",
    "AfterworkMiddleware",
    "HookDropped",
    "HookError",
    "HookOffload",
    "HookTimeout",
    "wrap",
]
