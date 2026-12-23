"""The speech-to-text check gives the token's verdict behind a bot filter.

Such a filter answers 403 by the client's name, before the token is read. The check used to take that
for a rejected token, and a rejected token refuses every launch that transcribes.
"""
from __future__ import annotations

import http.server
import threading

import pytest

from vexa_meeting_api.machinery.infra import config_preflight as cp

GOOD = "Bearer good-token"


@pytest.fixture
def filtered_endpoint():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 — BaseHTTPRequestHandler's interface
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if (self.headers.get("User-Agent") or "").lower().startswith("python-urllib"):
                status = 403
            else:
                status = 200 if self.headers.get("Authorization") == GOOD else 401
            self.send_response(status)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    cp._reset_probe_cache()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    cp._reset_probe_cache()
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


@pytest.mark.parametrize("token,state,status", [
    ("good-token", cp.CONFIGURED, 200),
    ("bad-token", cp.MISCONFIGURED, 401),
])
def test_the_verdict_is_the_tokens_not_the_filters(filtered_endpoint, token, state, status):
    row = cp.capability_health({
        "TRANSCRIPTION_SERVICE_URL": filtered_endpoint, "TRANSCRIPTION_SERVICE_TOKEN": token,
    })["stt"]
    assert (row["state"], row["probe"]["status"]) == (state, status), row
