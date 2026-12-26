"""Cortex SDK: one client for the feature store, registry, serving, drift
detection and scheduler services."""

from .client import CortexClient
from .config import CortexConfig
from .exceptions import (
    CortexAuthError,
    CortexConflictError,
    CortexError,
    CortexNotFoundError,
    CortexServiceError,
)

__all__ = [
    "CortexClient",
    "CortexConfig",
    "CortexError",
    "CortexAuthError",
    "CortexNotFoundError",
    "CortexConflictError",
    "CortexServiceError",
]
__version__ = "0.2.0"
