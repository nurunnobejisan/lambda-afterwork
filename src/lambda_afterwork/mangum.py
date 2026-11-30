"""Convenience alias for Mangum handler wrapping."""

from __future__ import annotations

from .adapters.fastapi import Afterwork, AfterworkMiddleware, wrap
from .scope import HookDropped, HookError, HookOffload, HookTimeout

AfterworkMangum = wrap

__all__ = [
    "Afterwork",
    "AfterworkMangum",
    "AfterworkMiddleware",
    "HookDropped",
    "HookError",
    "HookOffload",
    "HookTimeout",
    "wrap",
]
