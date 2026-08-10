"""Tests for check_image, submit_video, get_video, get_status, and retries."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from conftest import error_body, json_response, make_sequencer

import safereel
from safereel import (
    ApiError,
    AuthenticationError,
    IdempotencyConflictError,
    InvalidRequestError,
    NotFoundError,
    PayloadTooLargeError,
    QuotaError,
    RateLimitError,
    SafereelError,
    ServerError,
    TransientServiceError,
    TransportError,
    UnsupportedMediaError,
)

CHECK_BODY = {
    "id": "chk_27a68debe90e1c57",
    "verdict": "clean",
    "confidence": 1.0,
    "model": "safereel-v1",
    "cached": False,
    "processing_ms": 141,
}


# --------------------------------------------------------------------- #
# check_image
# --------------------------------------------------------------------- #


def test_check_image_success(api, client):
    api.handler = lambda req: json_response(200, CHECK_BODY)

    result = client.check_image(b"\xff\xd8fake-jpeg", "image/jpeg")

    assert result.id == "chk_27a68debe90e1c57"
    assert result.verdict == "clean"
    assert result.confidence == 1.0
    assert result.model == "safereel-v1"
    assert result.cached is False
    assert result.processing_ms == 141

    req = api.last_request()
    assert req.method == "POST"
    assert req.url.path == "/v1/check"
    assert req.headers["Authorization"] == "Bearer sr_live_testkey"
    assert req.headers["Content-Type"] == "image/jpeg"
    assert req.headers["User-Agent"] == f"safereel-python/{safereel.__version__}"
    assert req.content == b"\xff\xd8fake-jpeg"


def test_check_image_ignores_unknown_fields(api, client):
    body = dict(CHECK_BODY, future_field={"nested": [1, 2]}, another="x")
    api.handler = lambda req: json_response(200, body)
    result = client.check_image(b"img", "image/png")
    assert result.verdict == "clean"


@pytest.mark.parametrize("bad", ["image/gif", "application/octet-stream", "JPEG", ""])
def test_check_image_rejects_bad_content_type(api, client, bad):
    with pytest.raises(ValueError):
        client.check_image(b"img", bad)
    assert api.requests == []  # validated client-side, no network call


def test_check_image_content_type_case_insensitive(api, client):
    api.handler = lambda req: json_response(200, CHECK_BODY)
    client.check_image(b"img", "IMAGE/PNG")
    assert api.last_request().headers["Content-Type"] == "image/png"


# --------------------------------------------------------------------- #
# submit_video
# --------------------------------------------------------------------- #

SUBMIT_BODY = {"id": "vid_52271e017ebc44e6", "status": "queued", "webhook_secret": None}


def test_submit_video_generates_idempotency_key(api, client):
    api.handler = lambda req: json_response(202, SUBMIT_BODY)

    sub = client.submit_video("https://cdn.example.com/movie.mp4")

    assert sub.id == "vid_52271e017ebc44e6"
    assert sub.status == "queued"
    assert sub.webhook_secret is None

    req = api.last_request()
    key = req.headers["Idempotency-Key"]
    uuid.UUID(key)  # a valid random UUID was generated automatically
    assert json.loads(req.content) == {"url": "https://cdn.example.com/movie.mp4"}


def test_submit_video_with_webhook_and_custom_key(api, client):
    body = dict(SUBMIT_BODY, webhook_secret="7bba1544c9ed359ac8195cb0eeaa9e6f")
    api.handler = lambda req: json_response(202, body)

    sub = client.submit_video(
        "https://cdn.example.com/movie.mp4",
        "https://you.example.com/hook",
        idempotency_key="order-42",
    )

    assert sub.webhook_secret == "7bba1544c9ed359ac8195cb0eeaa9e6f"
    req = api.last_request()
    assert req.headers["Idempotency-Key"] == "order-42"
    assert json.loads(req.content) == {
        "url": "https://cdn.example.com/movie.mp4",
        "webhook_url": "https://you.example.com/hook",
    }


def test_submit_video_idempotency_conflict(api, client):
    api.handler = lambda req: json_response(
        409, error_body("idempotency_conflict", "key reused with a different body")
    )
    with pytest.raises(IdempotencyConflictError) as exc_info:
        client.submit_video(
            "https://cdn.example.com/other.mp4", idempotency_key="order-42"
        )
    err = exc_info.value
    assert err.http_status == 409
    assert err.code == "idempotency_conflict"
    assert err.message == "key reused with a different body"
    assert len(api.requests) == 1  # never retried


# --------------------------------------------------------------------- #
# get_video
# --------------------------------------------------------------------- #

JOB_DONE = {
    "id": "vid_52271e017ebc44e6",
    "status": "done",
    "verdict": "nsfw",
    "frames": 93,
    "flagged": 93,
    "duration_s": 30.011,
    "error": None,
}


def test_get_video(api, client):
    api.handler = lambda req: json_response(200, JOB_DONE)
    job = client.get_video("vid_52271e017ebc44e6")
    assert job.status == "done"
    assert job.verdict == "nsfw"
    assert job.frames == 93
    assert job.flagged == 93
    assert job.duration_s == pytest.approx(30.011)
    assert job.error is None
    assert job.done is True
    assert api.last_request().url.path == "/v1/videos/vid_52271e017ebc44e6"


def test_get_video_404(api, client):
    api.handler = lambda req: json_response(
        404, error_body("not_found", "unknown video id")
    )
    with pytest.raises(NotFoundError) as exc_info:
        client.get_video("vid_nope")
    assert exc_info.value.http_status == 404
    assert len(api.requests) == 1  # never retried


# --------------------------------------------------------------------- #
# get_status
# --------------------------------------------------------------------- #


def test_get_status_sends_no_auth(api, client):
    api.handler = lambda req: json_response(
        200, {"status": "ok", "load": "normal", "version": "0.1.0", "uptime_s": 3600}
    )
    status = client.get_status()
    assert status.status == "ok"
    assert status.load == "normal"
    assert status.uptime_s == 3600
    assert "Authorization" not in api.last_request().headers


# --------------------------------------------------------------------- #
# Error mapping
# --------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "status,code,exc_type",
    [
        (400, "invalid_request", InvalidRequestError),
        (401, "invalid_key", AuthenticationError),
        (402, "quota_exceeded", QuotaError),
        (403, "turnstile_failed", AuthenticationError),
        (404, "not_found", NotFoundError),
        (409, "idempotency_conflict", IdempotencyConflictError),
        (413, "payload_too_large", PayloadTooLargeError),
        (415, "unsupported_media", UnsupportedMediaError),
        (429, "rate_limited", RateLimitError),
        (500, "processing_failed", ServerError),
        (500, "submit_failed", ServerError),
    ],
)
def test_error_mapping(api, client, status, code, exc_type):
    client._max_attempts = 1  # disable retries for this test
    api.handler = lambda req: json_response(status, error_body(code, "nope"))
    with pytest.raises(exc_type) as exc_info:
        client.get_video("vid_x")
    err = exc_info.value
    assert isinstance(err, SafereelError)
    assert err.http_status == status
    assert err.code == code
    assert err.message == "nope"


def test_unknown_future_code_keeps_raw_code(api, client):
    client._max_attempts = 1
    api.handler = lambda req: json_response(
        418, error_body("teapot_v2", "brand new code")
    )
    with pytest.raises(ApiError) as exc_info:
        client.get_video("vid_x")
    err = exc_info.value
    assert type(err) is ApiError  # unmapped status -> base ApiError
    assert err.code == "teapot_v2"  # raw code string stays accessible


def test_unknown_code_falls_back_to_status_category(api, client):
    client._max_attempts = 1
    api.handler = lambda req: json_response(
        429, error_body("future_throttle", "slow down", 3)
    )
    with pytest.raises(RateLimitError) as exc_info:
        client.get_video("vid_x")
    assert exc_info.value.code == "future_throttle"
    assert exc_info.value.retry_after == 3


def test_non_json_error_body_still_raises(api, client):
    client._max_attempts = 1
    api.handler = lambda req: httpx.Response(500, text="<html>proxy exploded</html>")
    with pytest.raises(ServerError) as exc_info:
        client.get_video("vid_x")
    assert exc_info.value.code is None
    assert exc_info.value.http_status == 500


# --------------------------------------------------------------------- #
# Retry policy
# --------------------------------------------------------------------- #


def test_retries_503_inference_unavailable_then_succeeds(api, client):
    api.handler = make_sequencer(
        [
            json_response(503, error_body("inference_unavailable", "capacity full")),
            json_response(200, CHECK_BODY),
        ]
    )
    result = client.check_image(b"img", "image/jpeg")
    assert result.verdict == "clean"
    assert len(api.requests) == 2


def test_retries_429_honoring_retry_after(api, client, sleeps):
    client._sleep = sleeps.append
    api.handler = make_sequencer(
        [
            json_response(429, error_body("rate_limited", "slow down", retry_after=7)),
            json_response(200, CHECK_BODY),
        ]
    )
    client.check_image(b"img", "image/jpeg")
    assert sleeps == [7.0]
    assert len(api.requests) == 2


def test_retries_transport_error_then_succeeds(api, client):
    api.handler = make_sequencer(
        [
            httpx.ConnectError("connection reset"),
            json_response(200, CHECK_BODY),
        ]
    )
    result = client.check_image(b"img", "image/jpeg")
    assert result.verdict == "clean"
    assert len(api.requests) == 2


def test_transport_error_exhaustion_raises(api, client):
    api.handler = make_sequencer([httpx.ConnectError("down")] * 5)
    with pytest.raises(TransportError):
        client.check_image(b"img", "image/jpeg")
    assert len(api.requests) == client._max_attempts


def test_503_exhaustion_raises_transient_service_error(api, client):
    api.handler = make_sequencer(
        [json_response(503, error_body("service_starting", "booting"))] * 5
    )
    with pytest.raises(TransientServiceError) as exc_info:
        client.check_image(b"img", "image/jpeg")
    assert exc_info.value.code == "service_starting"
    assert len(api.requests) == client._max_attempts


@pytest.mark.parametrize(
    "status,code",
    [
        (400, "invalid_request"),
        (401, "invalid_key"),
        (402, "quota_exceeded"),
        (404, "not_found"),
        (409, "idempotency_conflict"),
        (413, "payload_too_large"),
        (415, "unsupported_media"),
        (500, "processing_failed"),
        (503, "weird_unlisted_code"),  # only transient 503 codes are retried
    ],
)
def test_never_retried_errors(api, client, status, code):
    api.handler = make_sequencer([json_response(status, error_body(code))] * 5)
    with pytest.raises(SafereelError):
        client.check_image(b"img", "image/jpeg")
    assert len(api.requests) == 1


def test_submit_video_is_retried_safely_on_transport_error(api, client):
    """Idempotency-Key makes POST retries safe; the same key must be resent."""
    api.handler = make_sequencer(
        [
            httpx.ConnectError("connection reset"),
            json_response(202, SUBMIT_BODY),
        ]
    )
    sub = client.submit_video("https://cdn.example.com/movie.mp4")
    assert sub.id == "vid_52271e017ebc44e6"
    assert len(api.requests) == 2
    keys = [r.headers["Idempotency-Key"] for r in api.requests]
    assert keys[0] == keys[1]  # identical key on the retry


def test_backoff_is_bounded_and_jittered():
    for attempt in range(1, 10):
        delay = safereel.Client._backoff(attempt)
        assert 0 <= delay <= 30.0
