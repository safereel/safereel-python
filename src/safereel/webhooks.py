"""Webhook signature verification for SafeReel video-scan completions.

SafeReel signs webhook deliveries with ``X-SafeReel-Signature: sha256=<hex>``,
where ``<hex>`` is the HMAC-SHA256 of the *exact raw request body* using the
``webhook_secret`` returned by :meth:`safereel.Client.submit_video`.

Always verify against the raw bytes as received — never a re-serialized JSON
object — and always verify *before* parsing.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Union

from .errors import WebhookVerificationError
from .models import VideoJob

__all__ = ["verify_webhook_signature", "parse_webhook_event"]

_PREFIX = "sha256="
_HEX_DIGITS = frozenset("0123456789abcdef")


def _is_valid_signature_format(signature_header: str) -> bool:
    if not signature_header.startswith(_PREFIX):
        return False
    digest = signature_header[len(_PREFIX):]
    return len(digest) == 64 and all(c in _HEX_DIGITS for c in digest.lower())


def verify_webhook_signature(
    raw_body: bytes,
    signature_header: Union[str, None],
    secret: str,
) -> bool:
    """Verify a webhook signature against the exact raw request body.

    Args:
        raw_body: The request body bytes exactly as received (no decoding,
            re-serializing, or whitespace changes).
        signature_header: Value of the ``X-SafeReel-Signature`` header.
        secret: The ``webhook_secret`` returned at submit time.

    Returns:
        ``True`` if the header is well-formed (``sha256=`` prefix plus 64 hex
        chars) and matches the HMAC-SHA256 of the body; ``False`` otherwise.
        The comparison is constant-time.
    """
    if not signature_header or not isinstance(raw_body, (bytes, bytearray)):
        return False
    if not _is_valid_signature_format(signature_header):
        return False
    expected = hmac.new(secret.encode("utf-8"), bytes(raw_body), hashlib.sha256).hexdigest()
    provided = signature_header[len(_PREFIX):].lower()
    return hmac.compare_digest(expected, provided)


def parse_webhook_event(
    raw_body: bytes,
    signature_header: Union[str, None],
    secret: str,
) -> VideoJob:
    """Verify a webhook signature and parse the payload into a :class:`VideoJob`.

    Raises:
        WebhookVerificationError: If the signature is missing, malformed, or
            does not match, or the body is not valid JSON. The payload is never
            parsed before successful verification.
    """
    if not verify_webhook_signature(raw_body, signature_header, secret):
        raise WebhookVerificationError(
            "webhook signature verification failed",
            code="invalid_signature",
        )
    try:
        data = json.loads(raw_body)
    except ValueError as exc:
        raise WebhookVerificationError(
            f"webhook body is not valid JSON: {exc}",
            code="invalid_payload",
        ) from exc
    if not isinstance(data, dict):
        raise WebhookVerificationError(
            "webhook body is not a JSON object",
            code="invalid_payload",
        )
    return VideoJob.from_dict(data)
