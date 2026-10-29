"""Tests for the safereel CLI (``safereel.cli:main``).

No live network: the CLI's ``Client`` is monkeypatched to route through the
shared httpx.MockTransport fixture.
"""

from __future__ import annotations

import json

import httpx
import pytest
from conftest import BASE_URL, MockAPI, error_body, json_response

import safereel
import safereel.cli
from safereel.cli import main

CHECK_BODY = {
    "id": "chk_27a68debe90e1c57",
    "verdict": "clean",
    "confidence": 1.0,
    "model": "safereel-v1",
    "cached": False,
    "processing_ms": 141,
}

SUBMIT_BODY = {"id": "vid_52271e017ebc44e6", "status": "queued", "webhook_secret": None}

JOB_QUEUED = {
    "id": "vid_52271e017ebc44e6",
    "status": "processing",
    "verdict": None,
    "frames": 0,
    "flagged": 0,
    "duration_s": None,
    "error": None,
}

JOB_DONE = {
    "id": "vid_52271e017ebc44e6",
    "status": "done",
    "verdict": "nsfw",
    "frames": 93,
    "flagged": 93,
    "duration_s": 30.011,
    "error": None,
}

JOB_FAILED = dict(JOB_DONE, status="failed", verdict=None, error="extract_failed")

STATUS_BODY = {"status": "ok", "load": "normal", "version": "0.1.0", "uptime_s": 3600}


@pytest.fixture()
def cli(api: MockAPI, monkeypatch: pytest.MonkeyPatch) -> MockAPI:
    """Make ``safereel.cli.Client`` build clients wired to the mock API."""

    def factory(*args, **kwargs) -> safereel.Client:
        c = safereel.Client(
            api_key=kwargs.get("api_key") or "sr_live_testkey",
            base_url=BASE_URL,
            http_client=httpx.Client(transport=httpx.MockTransport(api.handle)),
        )
        c._sleep = lambda seconds: None  # never actually wait in tests
        return c

    monkeypatch.setattr(safereel.cli, "Client", factory)
    monkeypatch.setenv("SAFEREEL_API_KEY", "sr_live_testkey")
    return api


def test_check_prints_verdict_json(cli, tmp_path, capsys):
    image = tmp_path / "frame.jpg"
    image.write_bytes(b"\xff\xd8fake-jpeg")
    cli.handler = lambda req: json_response(200, CHECK_BODY)

    assert main(["check", str(image)]) == 0

    out = json.loads(capsys.readouterr().out)
    assert out == CHECK_BODY
    req = cli.last_request()
    assert req.url.path == "/v1/check"
    assert req.headers["Content-Type"] == "image/jpeg"
    assert req.content == b"\xff\xd8fake-jpeg"


def test_check_pretty_prints_indented_json(cli, tmp_path, capsys):
    image = tmp_path / "frame.png"
    image.write_bytes(b"png")
    cli.handler = lambda req: json_response(200, CHECK_BODY)

    assert main(["check", str(image), "--pretty"]) == 0

    out = capsys.readouterr().out
    assert "\n  " in out  # indented
    assert json.loads(out)["verdict"] == "clean"


def test_submit_prints_id(cli, capsys):
    cli.handler = lambda req: json_response(202, SUBMIT_BODY)

    assert main(["submit", "https://cdn.example.com/movie.mp4"]) == 0

    out = json.loads(capsys.readouterr().out)
    assert out["id"] == "vid_52271e017ebc44e6"
    assert out["status"] == "queued"
    assert len(cli.requests) == 1  # no polling without --wait


def test_submit_wait_polls_until_done(cli, capsys):
    gets = iter([JOB_QUEUED, JOB_DONE])

    def handler(request):
        if request.url.path == "/v1/videos":
            return json_response(202, SUBMIT_BODY)
        return json_response(200, next(gets, JOB_DONE))

    cli.handler = handler

    assert main(["submit", "https://cdn.example.com/movie.mp4", "--wait"]) == 0

    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "done"
    assert out["verdict"] == "nsfw"
    assert len(cli.requests) == 3  # submit + two polls


def test_submit_wait_failed_job_exits_1(cli, capsys):
    def handler(request):
        if request.url.path == "/v1/videos":
            return json_response(202, SUBMIT_BODY)
        return json_response(200, JOB_FAILED)

    cli.handler = handler

    assert main(["submit", "https://cdn.example.com/movie.mp4", "--wait"]) == 1

    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "failed"
    assert out["error"] == "extract_failed"


def test_poll_prints_status(cli, capsys):
    cli.handler = lambda req: json_response(200, JOB_DONE)

    assert main(["poll", "vid_52271e017ebc44e6"]) == 0

    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "done"
    assert cli.last_request().url.path == "/v1/videos/vid_52271e017ebc44e6"


def test_status_works_without_api_key(cli, monkeypatch, capsys):
    monkeypatch.delenv("SAFEREEL_API_KEY")
    cli.handler = lambda req: json_response(200, STATUS_BODY)

    assert main(["status"]) == 0

    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok"
    assert "Authorization" not in cli.last_request().headers


def test_missing_api_key_exits_2_with_stderr(cli, monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("SAFEREEL_API_KEY")
    image = tmp_path / "frame.jpg"
    image.write_bytes(b"jpeg")

    assert main(["check", str(image)]) == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "API key" in captured.err
    assert cli.requests == []  # failed before any network call


def test_auth_failure_exits_2_with_stderr(cli, tmp_path, capsys):
    image = tmp_path / "frame.jpg"
    image.write_bytes(b"jpeg")
    cli.handler = lambda req: json_response(
        401, error_body("invalid_key", "bad or missing API key")
    )

    assert main(["check", str(image)]) == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "bad or missing API key" in captured.err
