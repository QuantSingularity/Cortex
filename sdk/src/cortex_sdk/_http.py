"""HTTP plumbing shared by every service client."""

from __future__ import annotations

from typing import Any, Optional
from urllib.parse import quote

import httpx

from .exceptions import _raise_for_status

API_KEY_HEADER = "X-API-Key"


def segment(value: Any) -> str:
    """Encode a value used as one URL path segment."""
    return quote(str(value), safe="")


class BaseClient:
    def __init__(
        self, base_url: str, timeout: float = 10.0, api_key: Optional[str] = None
    ):
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._headers = {API_KEY_HEADER: api_key} if api_key else {}

    def _client_options(self) -> dict:
        return {"timeout": self._timeout, "headers": self._headers}

    @staticmethod
    def _parse(response: httpx.Response) -> Any:
        _raise_for_status(response)
        return None if response.status_code == 204 else response.json()

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        with httpx.Client(**self._client_options()) as client:
            return self._parse(client.request(method, f"{self._base}{path}", **kwargs))

    async def _arequest(self, method: str, path: str, **kwargs: Any) -> Any:
        async with httpx.AsyncClient(**self._client_options()) as client:
            response = await client.request(method, f"{self._base}{path}", **kwargs)
            return self._parse(response)
