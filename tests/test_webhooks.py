"""Tests for webhook signature verification and event parsing."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from safereel import (
    WebhookVerificationError,
    parse_webhook_event,
    verify_webhook_signature,
)

SECRET = "7bba1544c9ed359ac8195cb0eeaa9e6f"
BODY = json.dumps(
    {
        "id": "vid_52271e017ebc44e6",
        "status": "done",
        "verdict": "nsfw",
        "frames": 93,
        "flagged": 93,
        "duration_s": 30.011,
        "error": None,
    }
).encode()


def sign(body: bytes, secret: str = SECRET) -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_valid_signature():
    assert verify_webhook_signature(BODY, sign(BODY), SECRET) is True


def test_wrong_secret():
    assert verify_webhook_signature(BODY, sign(BODY), "wrong-secret") is False


def test_tampered_body():
    tampered = BODY.replace(b"nsfw", b"clean")
    assert verify_webhook_signature(tampered, sign(BODY), SECRET) is False


def test_missing_prefix():
    header = sign(BODY)[len("sha256="):]
    assert verify_webhook_signature(BODY, header, SECRET) is False


def test_malformed_hex():
    assert verify_webhook_signature(BODY, "sha256=nothex", SECRET) is False
    assert verify_webhook_signature(BODY, "sha256=" + "z" * 64, SECRET) is False
    assert verify_webhook_signature(BODY, "sha256=" + "ab", SECRET) is False


def test_missing_header():
    assert verify_webhook_signature(BODY, None, SECRET) is False
    assert verify_webhook_signature(BODY, "", SECRET) is False


def test_parse_webhook_event_success():
    job = parse_webhook_event(BODY, sign(BODY), SECRET)
    assert job.id == "vid_52271e017ebc44e6"
    assert job.status == "done"
    assert job.verdict == "nsfw"
    assert job.frames == 93
    assert job.duration_s == pytest.approx(30.011)


def test_parse_webhook_event_rejects_bad_signature_before_parsing():
    with pytest.raises(WebhookVerificationError):
        parse_webhook_event(BODY, sign(BODY, "other-secret"), SECRET)


def test_parse_webhook_event_rejects_invalid_json():
    garbage = b"this is not json"
    with pytest.raises(WebhookVerificationError):
        parse_webhook_event(garbage, sign(garbage), SECRET)
