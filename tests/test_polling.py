"""Tests for wait_for_verdict polling, timeout, and cancellation."""

from __future__ import annotations

import threading

import pytest

from safereel import PollingCancelledError, PollingTimeoutError

from conftest import json_response, make_sequencer

JOB_QUEUED = {
    "id": "vid_1",
    "status": "queued",
    "verdict": None,
    "frames": 0,
    "flagged": 0,
    "duration_s": None,
    "error": None,
}
JOB_PROCESSING = dict(JOB_QUEUED, status="processing", frames=10)
JOB_DONE = dict(JOB_QUEUED, status="done", verdict="clean", frames=93, duration_s=30.0)
JOB_FAILED = dict(JOB_QUEUED, status="failed", error="fetch failed")


def test_wait_for_verdict_polls_until_done(api, client):
    api.handler = make_sequencer(
        [
            json_response(200, JOB_QUEUED),
            json_response(200, JOB_PROCESSING),
            json_response(200, JOB_DONE),
        ]
    )
    job = client.wait_for_verdict("vid_1")
    assert job.status == "done"
    assert job.verdict == "clean"
    assert len(api.requests) == 3


def test_wait_for_verdict_returns_failed_job(api, client):
    api.handler = make_sequencer([json_response(200, JOB_FAILED)])
    job = client.wait_for_verdict("vid_1")
    assert job.status == "failed"
    assert job.error == "fetch failed"


def test_wait_for_verdict_interval_grows_and_caps(api, client, monkeypatch):
    waits = []
    clock = [0.0]
    monkeypatch.setattr("safereel.client.time.monotonic", lambda: clock[0])

    def fake_sleep(seconds):
        waits.append(seconds)
        clock[0] += seconds

    client._sleep = fake_sleep
    never_done = json_response(200, JOB_QUEUED)
    api.handler = make_sequencer([never_done] * 50)
    with pytest.raises(PollingTimeoutError):
        client.wait_for_verdict("vid_1", timeout=30.0)
    # 2 -> 3 -> 4.5 -> 5 (cap), each with ±20% jitter
    assert 1.6 <= waits[0] <= 2.4
    assert 2.4 <= waits[1] <= 3.6
    assert all(w <= 6.0 for w in waits)


def test_wait_for_verdict_timeout(api, client):
    api.handler = make_sequencer([json_response(200, JOB_PROCESSING)] * 50)
    with pytest.raises(PollingTimeoutError) as exc_info:
        client.wait_for_verdict("vid_1", timeout=0.001)
    assert "vid_1" in str(exc_info.value)


def test_wait_for_verdict_cancel_event(api, client):
    cancel = threading.Event()
    # Cancel as soon as the first poll completes.
    api.handler = make_sequencer([json_response(200, JOB_QUEUED)])
    cancel.set()
    with pytest.raises(PollingCancelledError):
        client.wait_for_verdict("vid_1", cancel_event=cancel)


def test_wait_for_verdict_cancel_during_sleep(api, client):
    cancel = threading.Event()
    api.handler = make_sequencer([json_response(200, JOB_QUEUED)] * 50)

    def cancel_soon():
        cancel.set()

    threading.Timer(0.05, cancel_soon).start()
    with pytest.raises(PollingCancelledError):
        client.wait_for_verdict("vid_1", cancel_event=cancel, timeout=30)
