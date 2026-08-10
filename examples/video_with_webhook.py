"""Submit a video, receive the webhook, and verify its signature.

Runs a tiny stdlib HTTP server as the webhook receiver — no framework needed.
In production you'd point `webhook_url` at your public endpoint instead of
localhost; the verification code is identical (Flask: `request.get_data()`).

Usage:
    export SAFEREEL_API_KEY=sr_live_...
    python examples/video_with_webhook.py https://cdn.example.com/movie.mp4
"""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import safereel

received = threading.Event()
webhook_secret_holder: dict = {}


class WebhookHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length)  # exact raw bytes — never re-serialize
        signature = self.headers.get("X-SafeReel-Signature", "")

        secret = webhook_secret_holder.get("secret", "")
        if not safereel.verify_webhook_signature(raw_body, signature, secret):
            self.send_response(401)
            self.end_headers()
            return

        job = safereel.parse_webhook_event(raw_body, signature, secret)
        print(f"webhook: job {job.id} -> {job.status} verdict={job.verdict} "
              f"frames={job.frames} flagged={job.flagged}")
        self.send_response(204)
        self.end_headers()
        received.set()


def main() -> None:
    import sys

    url = sys.argv[1] if len(sys.argv) > 1 else "https://cdn.example.com/movie.mp4"

    server = ThreadingHTTPServer(("127.0.0.1", 0), WebhookHandler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"webhook receiver on http://127.0.0.1:{port}")

    with safereel.Client() as client:
        # NOTE: the API must be able to reach this URL — use a public URL
        # (or a tunnel) in real deployments.
        submission = client.submit_video(
            url, webhook_url=f"http://127.0.0.1:{port}/safereel-hook"
        )
        webhook_secret_holder["secret"] = submission.webhook_secret or ""
        print(f"submitted {submission.id}; secret stored, waiting for webhook...")

        if not received.wait(timeout=600):
            print("no webhook within 10 minutes; falling back to polling")
            job = client.wait_for_verdict(submission.id)
            print(f"polled: {job.status} verdict={job.verdict}")

    server.shutdown()


if __name__ == "__main__":
    main()
