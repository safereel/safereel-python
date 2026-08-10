"""Official Python client for the SafeReel NSFW detection API.

Server-side use only. Quick start::

    import safereel

    with safereel.Client() as client:  # reads SAFEREEL_API_KEY by default
        result = client.check_image(open("frame.jpg", "rb").read(), "image/jpeg")
        print(result.verdict)
"""

from ._version import __version__
from .client import Client, SafereelClient
from .errors import (
    ApiError,
    AuthenticationError,
    IdempotencyConflictError,
    InvalidRequestError,
    NotFoundError,
    PayloadTooLargeError,
    PollingCancelledError,
    PollingTimeoutError,
    QuotaError,
    RateLimitError,
    SafereelError,
    ServerError,
    TransientServiceError,
    TransportError,
    UnsupportedMediaError,
    WebhookVerificationError,
)
from .models import CheckResult, ServiceStatus, VideoJob, VideoSubmission
from .webhooks import parse_webhook_event, verify_webhook_signature

__all__ = [
    "__version__",
    "Client",
    "SafereelClient",
    "CheckResult",
    "VideoSubmission",
    "VideoJob",
    "ServiceStatus",
    "verify_webhook_signature",
    "parse_webhook_event",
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
