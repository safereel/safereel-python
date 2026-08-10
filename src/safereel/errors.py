"""Exception hierarchy for the SafeReel API.

Every API error carries the HTTP status, the machine-readable ``code`` string
from the error body, a human-readable ``message``, and an optional
``retry_after`` hint (seconds). Unknown future error codes are mapped to the
closest category by HTTP status and always keep the raw ``code`` string
accessible, so new server codes never break parsing.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Type

__all__ = [
    "SafereelError",
    "ApiError",
    "AuthenticationError",
    "QuotaError",
    "RateLimitError",
    "NotFoundError",
    "IdempotencyConflictError",
    "InvalidRequestError",
    "PayloadTooLargeError",
    "UnsupportedMediaError",
    "ServerError",
    "TransientServiceError",
    "TransportError",
    "PollingTimeoutError",
    "PollingCancelledError",
    "WebhookVerificationError",
]


class SafereelError(Exception):
    """Base class for all errors raised by this SDK.

    Attributes:
        http_status: HTTP status code, or ``None`` for client-side errors.
        code: Machine-readable API error code (e.g. ``"rate_limited"``), or
            ``None`` when the server did not supply one.
        message: Human-readable description.
        retry_after: Server-provided retry delay in seconds, if any.
    """

    def __init__(
        self,
        message: str,
        *,
        http_status: Optional[int] = None,
        code: Optional[str] = None,
        retry_after: Optional[float] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.http_status = http_status
        self.code = code
        self.retry_after = retry_after

    def __str__(self) -> str:
        parts = []
        if self.http_status is not None:
            parts.append(str(self.http_status))
        if self.code is not None:
            parts.append(self.code)
        prefix = f"[{' '.join(parts)}] " if parts else ""
        return f"{prefix}{self.message}"


class ApiError(SafereelError):
    """An error response returned by the SafeReel API."""


class AuthenticationError(ApiError):
    """401 ``invalid_key`` / 403 ``turnstile_failed`` — the API key is missing, unknown, or disabled."""


class QuotaError(ApiError):
    """402 ``quota_exceeded`` — plan allowance exhausted; never retried."""


class RateLimitError(ApiError):
    """429 ``rate_limited`` — slow down; honor :attr:`retry_after`."""


class NotFoundError(ApiError):
    """404 ``not_found`` — unknown resource, or a job owned by another key."""


class IdempotencyConflictError(ApiError):
    """409 ``idempotency_conflict`` — an idempotency key was reused with a different body."""


class InvalidRequestError(ApiError):
    """400 ``invalid_request`` — the request body or parameters were malformed."""


class PayloadTooLargeError(InvalidRequestError):
    """413 ``payload_too_large`` — image exceeds the 10MB limit."""


class UnsupportedMediaError(InvalidRequestError):
    """415 ``unsupported_media`` — wrong content type or undecodable image."""


class ServerError(ApiError):
    """500 ``processing_failed`` / ``submit_failed`` — server-side failure; never retried."""


class TransientServiceError(ApiError):
    """503 ``service_starting`` / ``inference_unavailable`` — capacity is momentarily full; retry shortly."""


class TransportError(SafereelError):
    """A network-level failure (connection reset, DNS, TLS, timeout) with no HTTP response."""


class PollingTimeoutError(SafereelError):
    """:meth:`safereel.Client.wait_for_verdict` exceeded its timeout before a terminal status."""


class PollingCancelledError(SafereelError):
    """:meth:`safereel.Client.wait_for_verdict` was cancelled via its ``threading.Event``."""


class WebhookVerificationError(SafereelError):
    """A webhook signature was missing, malformed, or did not match the raw body."""


# Exact matches on the API error code.
_CODE_MAP: Dict[str, Type[ApiError]] = {
    "invalid_request": InvalidRequestError,
    "invalid_key": AuthenticationError,
    "turnstile_failed": AuthenticationError,
    "quota_exceeded": QuotaError,
    "not_found": NotFoundError,
    "idempotency_conflict": IdempotencyConflictError,
    "payload_too_large": PayloadTooLargeError,
    "unsupported_media": UnsupportedMediaError,
    "rate_limited": RateLimitError,
    "demo_rate_limited": RateLimitError,
    "demo_at_capacity": RateLimitError,
    "processing_failed": ServerError,
    "submit_failed": ServerError,
    "email_failed": ServerError,
    "service_starting": TransientServiceError,
    "inference_unavailable": TransientServiceError,
}

# Fallback by HTTP status for codes this SDK version does not know yet.
_STATUS_MAP: Dict[int, Type[ApiError]] = {
    400: InvalidRequestError,
    401: AuthenticationError,
    402: QuotaError,
    403: AuthenticationError,
    404: NotFoundError,
    409: IdempotencyConflictError,
    413: PayloadTooLargeError,
    415: UnsupportedMediaError,
    429: RateLimitError,
    500: ServerError,
    503: TransientServiceError,
}


def error_from_response(http_status: int, body: Any) -> ApiError:
    """Build the most specific :class:`ApiError` for an error response.

    ``body`` is the already-decoded JSON value; it is handled defensively so a
    non-JSON or differently-shaped body still yields a usable exception.
    """
    code: Optional[str] = None
    message = f"SafeReel API error (HTTP {http_status})"
    retry_after: Optional[float] = None

    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            raw_code = err.get("code")
            if isinstance(raw_code, str):
                code = raw_code
            raw_message = err.get("message")
            if isinstance(raw_message, str) and raw_message:
                message = raw_message
            raw_retry = err.get("retry_after")
            if isinstance(raw_retry, (int, float)):
                retry_after = float(raw_retry)

    exc_type: Type[ApiError]
    if code is not None and code in _CODE_MAP:
        exc_type = _CODE_MAP[code]
    else:
        exc_type = _STATUS_MAP.get(http_status, ApiError)
    return exc_type(message, http_status=http_status, code=code, retry_after=retry_after)
