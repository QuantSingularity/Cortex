class CortexError(Exception):
    """Base exception for all Cortex SDK errors."""

    def __init__(self, message: str, status_code: int = 0):
        super().__init__(message)
        self.status_code = status_code


class CortexAuthError(CortexError):
    """Missing or invalid API key (HTTP 401 or 403)."""


class CortexNotFoundError(CortexError):
    """Resource not found (HTTP 404)."""


class CortexConflictError(CortexError):
    """Resource already exists or is busy (HTTP 409)."""


class CortexServiceError(CortexError):
    """Server side failure (HTTP 5xx)."""


_BY_STATUS = {
    401: CortexAuthError,
    403: CortexAuthError,
    404: CortexNotFoundError,
    409: CortexConflictError,
}


def _raise_for_status(response) -> None:
    code = response.status_code
    if code < 400:
        return
    error = _BY_STATUS.get(code, CortexServiceError if code >= 500 else CortexError)
    raise error(response.text, status_code=code)
