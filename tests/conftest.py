"""Shared fixtures: a mock SafeReel API backed by httpx.MockTransport.

No live network is used anywhere in this test suite.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Callable, Dict, List, Optional

import httpx
import pytest

# Make the src-layout package importable without requiring an install step.
sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
)

import safereel  # noqa: E402

BASE_URL = "https://api.safereel.test"


def json_response(
    status: int,
    body: Dict[str, Any],
    headers: Optional[Dict[str, str]] = None,
) -> httpx.Response:
    return httpx.Response(
        status,
        json=body,
        headers=headers,
    )


def error_body(code: str, message: str = "boom", retry_after: Any = None) -> Dict[str, Any]:
    return {"error": {"code": code, "message": message, "retry_after": retry_after}}


class MockAPI:
    """Records requests and dispatches them to a test-supplied handler."""

    def __init__(self) -> None:
        self.requests: List[httpx.Request] = []
        self.handler: Callable[[httpx.Request], httpx.Response] = (
            lambda request: json_response(500, error_body("submit_failed", "no handler set"))
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)

    def last_request(self) -> httpx.Request:
        assert self.requests, "no requests were made"
        return self.requests[-1]


@pytest.fixture()
def api() -> MockAPI:
    return MockAPI()


@pytest.fixture()
def client(api: MockAPI) -> safereel.Client:
    c = safereel.Client(
        api_key="sr_live_testkey",
        base_url=BASE_URL,
        http_client=httpx.Client(transport=httpx.MockTransport(api.handle)),
    )
    c._sleep = lambda seconds: None  # never actually wait in tests
    yield c  # type: ignore[misc]
    c.close()


@pytest.fixture()
def sleeps() -> List[float]:
    return []


def make_sequencer(responses: List[Any]) -> Callable[[httpx.Request], httpx.Response]:
    """Handler that pops one queued response per request.

    Items may be httpx.Response instances or exceptions to raise (for
    transport-error simulation). The last item repeats when exhausted.
    """
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    return handler
