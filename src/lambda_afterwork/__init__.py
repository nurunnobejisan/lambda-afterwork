"""lambda-afterwork: run work after the Lambda response has been returned."""

from .context import Invocation
from .core import after_response, defer, drain, is_lambda_env
from .extension import Extension, start_default
from .queue import AfterworkQueueFull, Job, registry

__version__ = "0.1.0"

__all__ = [
    "AfterworkQueueFull",
    "Extension",
    "Invocation",
    "Job",
    "__version__",
    "after_response",
    "defer",
    "drain",
    "is_lambda_env",
    "registry",
    "start_default",
]

start_default()
