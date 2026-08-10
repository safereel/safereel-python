"""Smoke test against a real local HTTP server (stdlib http.server).

Exercises the full HTTP stack end-to-end without touching the network.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import safereel


class _Handler(BaseHTTPRequestHandler):
    seen_headers = {}

    def log_message(self, *args):  # silence request logging
        pass

    def do_GET(self):
        type(self).seen_headers = dict(self.headers)
        if self.path == "/v1/status":
            self._send(
                200,
                {"status": "ok", "load": "normal",
                 "version": "0.1.0", "uptime_s": 1},
            )
        else:
            self._send(
                404,
                {"error": {"code": "not_found", "message": "nope",
                           "retry_after": None}},
            )

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        type(self).seen_headers = dict(self.headers)
        if self.path == "/v1/check":
            assert body == b"fake-image"
            self._send(
                200,
                {
                    "id": "chk_local",
                    "verdict": "clean",
                    "confidence": 1.0,
                    "model": "safereel-v1",
                    "cached": False,
                    "processing_ms": 3,
                },
            )
        else:
            self._send(
                404,
                {"error": {"code": "not_found", "message": "nope",
                           "retry_after": None}},
            )

    def _send(self, status, obj):
        payload = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture()
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    thread.join(timeout=5)


def test_full_roundtrip_over_real_http(server):
    with safereel.Client(api_key="sr_live_smoke", base_url=server) as client:
        status = client.get_status()
        assert status.status == "ok"
        assert "Authorization" not in _Handler.seen_headers

        result = client.check_image(b"fake-image", "image/jpeg")
        assert result.id == "chk_local"
        assert result.verdict == "clean"
        assert _Handler.seen_headers["Authorization"] == "Bearer sr_live_smoke"
        assert _Handler.seen_headers["User-Agent"].startswith("safereel-python/")
