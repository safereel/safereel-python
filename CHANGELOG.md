# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-10-29

First release published to PyPI (0.1.0 was tagged on GitHub only).

### Added

- `safereel` command-line interface (`safereel.cli:main`, stdlib argparse
  only, no new dependencies): `check <image-path>` for synchronous image
  classification, `submit <video-url> [--webhook-url URL] [--wait]` for async
  video scans with optional polling until done/failed, `poll <job-id>` for job
  status, and `status` for the public `/v1/status` endpoint (works without an
  API key). Global `--api-key` / `--base-url` options fall back to the
  `SAFEREEL_API_KEY` / `SAFEREEL_BASE_URL` environment variables; `--pretty`
  indents the JSON output. Exit codes: 0 on success, 1 when a waited-on job
  failed, 2 on errors (missing key, auth failure, quota, network).

## [0.1.0] - 2026-08-10

Initial release.

### Added

- `safereel.Client` — synchronous client for the SafeReel API (`httpx`-based,
  server-side only), with API key from `api_key=` or the `SAFEREEL_API_KEY`
  environment variable, overridable `base_url`, request timeout, and a
  configurable retry cap.
- `check_image(bytes, content_type)` — synchronous image classification with
  client-side content-type validation (`image/jpeg`, `image/png`, `image/webp`).
- `submit_video(url, webhook_url=None, idempotency_key=None)` — async video
  scan by public URL. A random-UUID `Idempotency-Key` header is generated and
  sent automatically unless supplied, making transport-error retries safe.
- `get_video(id)` and `wait_for_verdict(id, ...)` — polling with a ~2s
  interval growing to a 5s steady state with jitter, a 10-minute default
  timeout, and cancellation via `threading.Event`.
- `verify_webhook_signature(raw_body, signature_header, secret)` and
  `parse_webhook_event(...)` — constant-time HMAC-SHA256 verification over the
  exact raw request body, with `sha256=` prefix and hex-format validation.
- `get_status()` — public service status, sent without auth.
- Typed, forward-compatible response models (`CheckResult`, `VideoSubmission`,
  `VideoJob`, `ServiceStatus`) that ignore unknown response fields.
- Full exception hierarchy (`SafereelError` base carrying `http_status`,
  `code`, `message`, `retry_after`) with subclasses for auth, quota,
  rate-limit, not-found, idempotency-conflict, invalid-request/media, server,
  and transient-service errors; unknown future codes keep the raw code string.
- Automatic retries: 429 honoring the body's `retry_after`, 503
  `inference_unavailable`/`service_starting` with jittered exponential backoff
  (1s start, ~30s cap), and transport errors; never for
  400/401/402/404/409/413/415/500.
- `User-Agent: safereel-python/<version>` on every request; `py.typed` marker
  and type hints throughout.
