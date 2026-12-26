"""API key authentication with three roles, shared by all services.

CORTEX_API_KEY is the admin key and is required. CORTEX_WRITE_KEY and
CORTEX_READ_KEY are optional lower privilege keys. Each role includes the ones
below it. A route needs `read` for GET and HEAD and `admin` for everything
else unless it declares otherwise with @requires, so new routes fail closed.

The check refuses to start without a usable admin key unless
CORTEX_AUTH_DISABLED=true is set explicitly (local development only).
"""

import os
import secrets
from enum import IntEnum
from typing import Callable, Dict, Optional, TypeVar

from fastapi import Header, HTTPException, Request

API_KEY_HEADER = "X-API-Key"
MIN_KEY_LENGTH = 16
_ROLE_ATTRIBUTE = "__cortex_role__"

Endpoint = TypeVar("Endpoint", bound=Callable)


class Role(IntEnum):
    READ = 1
    WRITE = 2
    ADMIN = 3


_KEY_VARIABLES = {
    Role.ADMIN: "CORTEX_API_KEY",
    Role.WRITE: "CORTEX_WRITE_KEY",
    Role.READ: "CORTEX_READ_KEY",
}


def requires(role: Role) -> Callable[[Endpoint], Endpoint]:
    """Declare the role a route needs. Place it below the router decorator."""

    def mark(endpoint: Endpoint) -> Endpoint:
        setattr(endpoint, _ROLE_ATTRIBUTE, role)
        return endpoint

    return mark


def auth_disabled() -> bool:
    return os.getenv("CORTEX_AUTH_DISABLED", "false").lower() == "true"


def _configured_keys() -> Dict[Role, str]:
    keys = {role: os.getenv(name, "") for role, name in _KEY_VARIABLES.items()}
    return {role: key for role, key in keys.items() if key}


def check_auth_config() -> None:
    if auth_disabled():
        return
    keys = _configured_keys()
    if Role.ADMIN not in keys:
        raise RuntimeError(
            "CORTEX_API_KEY must be set (or CORTEX_AUTH_DISABLED=true for local "
            "development)"
        )
    for role, key in keys.items():
        if len(key) < MIN_KEY_LENGTH:
            raise RuntimeError(
                f"{_KEY_VARIABLES[role]} must have at least {MIN_KEY_LENGTH} "
                "characters"
            )
    if len(set(keys.values())) != len(keys):
        raise RuntimeError("Each role needs its own key")


def role_of(provided: Optional[str]) -> Optional[Role]:
    if not provided:
        return None
    for role, key in _configured_keys().items():
        if secrets.compare_digest(provided.encode(), key.encode()):
            return role
    return None


async def require_api_key(
    request: Request,
    provided: Optional[str] = Header(None, alias=API_KEY_HEADER),
) -> None:
    if auth_disabled():
        return
    role = role_of(provided)
    if role is None:
        raise HTTPException(401, "Missing or invalid API key")
    default = Role.READ if request.method in ("GET", "HEAD") else Role.ADMIN
    needed = getattr(request.scope.get("endpoint"), _ROLE_ATTRIBUTE, default)
    if role < needed:
        raise HTTPException(403, f"This operation needs the {needed.name.lower()} role")


def service_headers() -> Dict[str, str]:
    """Headers for calls from one Cortex service to another."""
    key = os.getenv("CORTEX_API_KEY", "")
    return {API_KEY_HEADER: key} if key else {}
