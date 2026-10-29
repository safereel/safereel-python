"""Command-line interface for the SafeReel API.

``pip install safereel`` provides the ``safereel`` command, so agents and
developers can script checks without writing code. Server-side use only —
never run this where the API key would leak into client-side artifacts.

Exit codes: 0 on success, 1 when ``submit --wait`` finishes with a failed
job, 2 for errors (missing API key, auth failure, quota, network).
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
from collections.abc import Sequence
from typing import Any

from .client import DEFAULT_BASE_URL, Client
from .errors import SafereelError

__all__ = ["main"]

_IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def _print_json(data: Any, pretty: bool) -> None:
    print(json.dumps(data, indent=2 if pretty else None))


def _fail(message: str) -> int:
    print(f"safereel: error: {message}", file=sys.stderr)
    return 2


def _api_key(args: argparse.Namespace) -> str | None:
    return args.api_key or os.environ.get("SAFEREEL_API_KEY")


def _base_url(args: argparse.Namespace) -> str:
    return args.base_url or os.environ.get("SAFEREEL_BASE_URL") or DEFAULT_BASE_URL


def _require_key(args: argparse.Namespace) -> str | None:
    """Resolve the API key, or print an error and return ``None``."""
    key = _api_key(args)
    if not key:
        _fail("no API key: pass --api-key or set SAFEREEL_API_KEY")
    return key


def _cmd_check(args: argparse.Namespace) -> int:
    key = _require_key(args)
    if key is None:
        return 2
    content_type = _IMAGE_TYPES.get(os.path.splitext(args.image_path)[1].lower())
    if content_type is None:
        return _fail(
            f"cannot determine content type of {args.image_path!r}; "
            "expected a .jpg, .jpeg, .png, or .webp file"
        )
    try:
        with open(args.image_path, "rb") as f:
            data = f.read()
    except OSError as exc:
        return _fail(f"cannot read {args.image_path}: {exc.strerror or exc}")
    with Client(api_key=key, base_url=_base_url(args)) as client:
        result = client.check_image(data, content_type)
    _print_json(dataclasses.asdict(result), args.pretty)
    return 0


def _cmd_submit(args: argparse.Namespace) -> int:
    key = _require_key(args)
    if key is None:
        return 2
    with Client(api_key=key, base_url=_base_url(args)) as client:
        submission = client.submit_video(args.video_url, webhook_url=args.webhook_url)
        if not args.wait:
            _print_json(dataclasses.asdict(submission), args.pretty)
            return 0
        job = client.wait_for_verdict(submission.id)
    _print_json(dataclasses.asdict(job), args.pretty)
    return 0 if job.status == "done" else 1


def _cmd_poll(args: argparse.Namespace) -> int:
    key = _require_key(args)
    if key is None:
        return 2
    with Client(api_key=key, base_url=_base_url(args)) as client:
        job = client.get_video(args.job_id)
    _print_json(dataclasses.asdict(job), args.pretty)
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    # GET /v1/status is public and sends no auth header, so a placeholder key
    # satisfies the client constructor when none is configured.
    api_key = _api_key(args) or "no-auth"
    with Client(api_key=api_key, base_url=_base_url(args)) as client:
        status = client.get_status()
    _print_json(dataclasses.asdict(status), args.pretty)
    return 0


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--api-key",
        default=None,
        help="SafeReel API key (default: SAFEREEL_API_KEY env var)",
    )
    common.add_argument(
        "--base-url",
        default=None,
        help=f"API base URL (default: SAFEREEL_BASE_URL env var or {DEFAULT_BASE_URL})",
    )
    common.add_argument(
        "--pretty", action="store_true", help="pretty-print indented JSON output"
    )

    parser = argparse.ArgumentParser(
        prog="safereel",
        description="Official SafeReel CLI — NSFW image and video detection.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser(
        "check", parents=[common], help="classify one image synchronously"
    )
    p_check.add_argument("image_path", help="path to a .jpg/.jpeg/.png/.webp image")

    p_submit = sub.add_parser(
        "submit", parents=[common], help="submit a video for async scanning"
    )
    p_submit.add_argument("video_url", help="public http(s) URL of the video")
    p_submit.add_argument(
        "--webhook-url",
        default=None,
        help="URL to receive the completion webhook",
    )
    p_submit.add_argument(
        "--wait",
        action="store_true",
        help="poll until the job is done (exit 1 if it failed)",
    )

    p_poll = sub.add_parser(
        "poll", parents=[common], help="fetch the status of a video job"
    )
    p_poll.add_argument("job_id", help="job id returned by submit")

    sub.add_parser("status", parents=[common], help="print public service status")

    return parser


_COMMANDS = {
    "check": _cmd_check,
    "submit": _cmd_submit,
    "poll": _cmd_poll,
    "status": _cmd_status,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        return _COMMANDS[args.command](args)
    except SafereelError as exc:
        return _fail(str(exc))
