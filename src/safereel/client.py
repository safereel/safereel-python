"""Synchronous SafeReel API client.

Server-side use only — never embed an API key in browser or mobile code.
"""

from __future__ import annotations

import json
import os
import random
import threading
import time
import uuid
from typing import Any, Callable, Dict, Optional

import httpx

from ._version import __version__
from .errors import (
    ApiError,
    PollingCancelledError,
    PollingTimeoutError,
    TransportError,
    error_from_response,
)
from .models import CheckResult, ServiceStatus, VideoJob, VideoSubmission

__all__ = ["Client", "SafereelClient", "DEFAULT_BASE_URL", "USER_AGENT"]

DEFAULT_BASE_URL = "https://api.safereel.ai"
USER_AGENT = f"safereel-python/{__version__}"

_ALLOWED_IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})

#: 503 codes that clear as soon as a worker is free — safe to retry.
_RETRYABLE_SERVICE_CODES = frozenset({"inference_unavailable", "service_starting"})

_TERMINAL_VIDEO_STATUSES = frozenset({"done", "failed"})


class Client:
    """Synchronous client for the SafeReel API.

    Args:
        api_key: ``sr_live_...`` API key. Falls back to the
            ``SAFEREEL_API_KEY`` environment variable.
        base_url: API base URL; override for sandbox use.
        timeout: Per-request timeout in seconds.
        max_attempts: Total attempts per call, retries included. Retries apply
            only to 429 ``rate_limited`` (honoring the body's ``retry_after``),
            503 ``inference_unavailable``/``service_starting`` (exponential
            backoff from 1s, capped at ~30s, with jitter), and transport
            errors. 400/401/402/404/409/413/415/500 are never retried.
        http_client: Optional pre-configured ``httpx.Client`` (mainly for
            testing); the client takes ownership and closes it.

    Usable as a context manager::

        with safereel.Client() as client:
            result = client.check_image(jpeg_bytes, "image/jpeg")
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        max_attempts: int = 3,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        resolved_key = api_key or os.environ.get("SAFEREEL_API_KEY")
        if not resolved_key:
            raise ValueError(
                "no API key: pass api_key= or set the SAFEREEL_API_KEY environment variable"
            )
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self._api_key = resolved_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._max_attempts = max_attempts
        self._owns_client = http_client is None
        self._http = http_client or httpx.Client(
            base_url=self._base_url,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
        )
        # Internal sleep hook (tests replace it to avoid real waiting).
        self._sleep: Callable[[float], None] = time.sleep

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #

    def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        self._http.close()

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def check_image(self, data: bytes, content_type: str = "image/jpeg") -> CheckResult:
        """Classify one image synchronously (``POST /v1/check``).

        Args:
            data: Raw image bytes, at most 10MB.
            content_type: One of ``image/jpeg``, ``image/png``, ``image/webp``.
                Validated client-side; anything else raises ``ValueError``
                before any network call.

        Returns:
            The full :class:`CheckResult`.
        """
        normalized = content_type.strip().lower()
        if normalized not in _ALLOWED_IMAGE_TYPES:
            raise ValueError(
                f"unsupported content_type {content_type!r}; "
                "expected one of image/jpeg, image/png, image/webp"
            )
        resp = self._request(
            "POST",
            "/v1/check",
            content=bytes(data),
            headers={"Content-Type": normalized},
        )
        return CheckResult.from_dict(self._decode(resp))

    def submit_video(
        self,
        url: str,
        webhook_url: Optional[str] = None,
        *,
        idempotency_key: Optional[str] = None,
    ) -> VideoSubmission:
        """Submit a video for async scanning by public URL (``POST /v1/videos``).

        An ``Idempotency-Key`` header (random UUID) is generated and sent
        automatically unless you supply ``idempotency_key``. This makes the
        otherwise non-idempotent POST safe to retry after transport errors:
        the server replays the original response for a repeated key with the
        same body (and answers 409 ``idempotency_conflict`` if the key is
        reused with a different body). Pass your own key if you retry across
        process restarts and need it to be stable.

        Args:
            url: Public http(s) URL of the video.
            webhook_url: Optional URL to receive the completion webhook. When
                given, the response carries a ``webhook_secret`` — store it to
                verify signatures.
            idempotency_key: Optional explicit idempotency key (1-255 chars).

        Returns:
            A :class:`VideoSubmission` with the job id and webhook secret.
        """
        body: Dict[str, Any] = {"url": url}
        if webhook_url is not None:
            body["webhook_url"] = webhook_url
        key = idempotency_key if idempotency_key is not None else str(uuid.uuid4())
        resp = self._request(
            "POST",
            "/v1/videos",
            json=body,
            headers={"Idempotency-Key": key},
        )
        return VideoSubmission.from_dict(self._decode(resp))

    def get_video(self, video_id: str) -> VideoJob:
        """Fetch the current state of a video job (``GET /v1/videos/{id}``).

        Raises:
            NotFoundError: For unknown ids or jobs owned by another API key.
        """
        resp = self._request("GET", f"/v1/videos/{video_id}")
        return VideoJob.from_dict(self._decode(resp))

    def wait_for_verdict(
        self,
        video_id: str,
        *,
        timeout: float = 600.0,
        cancel_event: Optional[threading.Event] = None,
        initial_interval: float = 2.0,
        max_interval: float = 5.0,
    ) -> VideoJob:
        """Poll :meth:`get_video` until the job is ``done`` or ``failed``.

        Polls immediately, then waits with an interval starting at
        ``initial_interval`` seconds, growing ~1.5x per round up to
        ``max_interval``, with ±20% jitter.

        Args:
            video_id: The job id from :meth:`submit_video`.
            timeout: Give up after this many seconds (default 10 minutes).
            cancel_event: Optional ``threading.Event``; setting it cancels the
                wait promptly (sleeps are interruptible).
            initial_interval: First poll interval in seconds.
            max_interval: Steady-state poll interval cap in seconds.

        Returns:
            The terminal :class:`VideoJob` (check ``job.status``/``job.error``
            for the ``failed`` case).

        Raises:
            PollingTimeoutError: The timeout elapsed before a terminal status.
            PollingCancelledError: ``cancel_event`` was set.
        """
        deadline = time.monotonic() + timeout
        interval = initial_interval
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise PollingCancelledError(
                    "wait_for_verdict cancelled", code="cancelled"
                )
            job = self.get_video(video_id)
            if job.status in _TERMINAL_VIDEO_STATUSES:
                return job
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PollingTimeoutError(
                    f"video {video_id} not finished after {timeout}s "
                    f"(last status: {job.status})",
                    code="polling_timeout",
                )
            wait = min(interval * random.uniform(0.8, 1.2), remaining)
            if cancel_event is not None:
                cancel_event.wait(wait)  # returns early when set
            else:
                self._sleep(wait)
            interval = min(max_interval, interval * 1.5)

    def get_status(self) -> ServiceStatus:
        """Fetch public service status (``GET /v1/status``). No auth is sent."""
        resp = self._request("GET", "/v1/status", auth=False)
        return ServiceStatus.from_dict(self._decode(resp))

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #

    def _request(
        self,
        method: str,
        path: str,
        *,
        auth: bool = True,
        content: Optional[bytes] = None,
        json: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> httpx.Response:
        request_headers: Dict[str, str] = {"User-Agent": USER_AGENT}
        if auth:
            request_headers["Authorization"] = f"Bearer {self._api_key}"
        if headers:
            request_headers.update(headers)

        # Absolute URL: works whether or not the injected client has a base_url.
        url = f"{self._base_url}{path}"
        attempt = 0
        while True:
            attempt += 1
            try:
                resp = self._http.request(
                    method,
                    url,
                    content=content,
                    json=json,
                    headers=request_headers,
                    timeout=self._timeout,
                )
            except httpx.TransportError as exc:
                if attempt >= self._max_attempts:
                    raise TransportError(
                        f"request failed after {attempt} attempt(s): {exc}",
                        code="transport_error",
                    ) from exc
                self._sleep(self._backoff(attempt))
                continue

            if resp.status_code < 400:
                return resp

            error = self._error_from(resp)
            if not self._should_retry(error, attempt):
                raise error
            if error.http_status == 429 and error.retry_after is not None:
                self._sleep(max(0.0, error.retry_after))
            else:
                self._sleep(self._backoff(attempt))

    def _should_retry(self, error: ApiError, attempt: int) -> bool:
        if attempt >= self._max_attempts:
            return False
        if error.http_status == 429:
            return True
        return error.http_status == 503 and error.code in _RETRYABLE_SERVICE_CODES

    @staticmethod
    def _backoff(attempt: int) -> float:
        """Exponential backoff: 1s, 2s, 4s, ... capped at 30s, with jitter."""
        delay = min(30.0, 1.0 * 2 ** (attempt - 1))
        return random.uniform(0.5 * delay, delay)

    @staticmethod
    def _decode(resp: httpx.Response) -> Dict[str, Any]:
        try:
            data = resp.json()
        except json.JSONDecodeError as exc:
            raise ApiError(
                f"invalid JSON in response (HTTP {resp.status_code})",
                http_status=resp.status_code,
            ) from exc
        if not isinstance(data, dict):
            raise ApiError(
                f"unexpected response shape (HTTP {resp.status_code})",
                http_status=resp.status_code,
            )
        return data

    @staticmethod
    def _error_from(resp: httpx.Response) -> ApiError:
        try:
            body: Any = resp.json()
        except json.JSONDecodeError:
            body = None
        return error_from_response(resp.status_code, body)


#: Alias matching the package name, for ``safereel.SafereelClient(...)``.
SafereelClient = Client
