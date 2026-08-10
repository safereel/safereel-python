"""Error-handling patterns for the SafeReel SDK.

Usage:
    export SAFEREEL_API_KEY=sr_live_...
    python examples/error_handling.py
"""

import safereel


def check_safely(data: bytes, content_type: str) -> None:
    try:
        with safereel.Client() as client:
            result = client.check_image(data, content_type)
    except ValueError as e:
        # Client-side validation (bad content type) — no request was made.
        print(f"fix the call: {e}")
        return
    except safereel.AuthenticationError:
        print("API key missing or disabled — create one at https://safereel.ai")
        return
    except safereel.QuotaError:
        print("monthly allowance exhausted — upgrade or wait for reset")
        return
    except safereel.RateLimitError as e:
        print(f"rate limited; retry after {e.retry_after}s")
        return
    except safereel.InvalidRequestError as e:
        # Covers 400 plus 413 payload_too_large / 415 unsupported_media.
        print(f"bad request [{e.code}]: {e.message}")
        return
    except safereel.TransientServiceError as e:
        print(f"service momentarily full, retries exhausted: {e.message}")
        return
    except safereel.TransportError as e:
        print(f"network failure after all retries: {e.message}")
        return
    except safereel.SafereelError as e:
        # Catch-all: unknown future codes still land here with the raw
        # code string intact.
        print(f"[{e.http_status}] {e.code}: {e.message}")
        return

    print(f"verdict={result.verdict} confidence={result.confidence}")


if __name__ == "__main__":
    check_safely(b"\xff\xd8...", "image/jpeg")
    check_safely(b"GIF89a...", "image/gif")  # rejected client-side
