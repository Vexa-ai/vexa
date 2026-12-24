"""A fresh Lite install has a way in: a sign-in link for the self-host person, printed to the container
log by `bin/provision-key.sh` once admin-api answers, and on demand by `bin/vexa-signin-link`. The rows
run the real provisioner, the real link command and the dashboard's own link script against a fake
admin-api.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import http.server
import json
import os
import re
import stat
import subprocess
import threading
from pathlib import Path

import pytest

from support import entrypoint

ROOT = Path(__file__).resolve().parents[6]
LITE = ROOT / "meetings" / "shared" / "deploy" / "lite"
DASHBOARD = ROOT / "meetings" / "clients" / "dashboard"
PROVISION = LITE / "bin" / "provision-key.sh"


class _FakeAdminApi(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):  # quiet
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True})
        if self.path.startswith("/admin/users/email/"):
            return self._send(200, {"id": 7, "email": "self-host@vexa.ai"})
        self._send(404, {})

    def do_POST(self):
        if self.path == "/admin/users" and self.headers.get("X-Admin-API-Key") == "admin":
            return self._send(200, {"id": 7})
        self._send(404, {})


@pytest.fixture
def admin_api():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8001), _FakeAdminApi)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield
    srv.shutdown()
    srv.server_close()


def test_a_fresh_install_prints_a_sign_in_link_the_dashboard_accepts(tmp_path, admin_api):
    run_dir, state = tmp_path / "run", tmp_path / "state"
    run_dir.mkdir(); state.mkdir()
    secret = "s" * 64
    (state / "nextauth-secret").write_text(secret + "\n")
    link = tmp_path / "vexa-signin-link"
    link.write_text((LITE / "bin" / "vexa-signin-link").read_text()
                    .replace("/run/vexa", str(run_dir)).replace("/app/dashboard", str(DASHBOARD))
                    .replace("http://localhost:8001", "http://127.0.0.1:8001"))
    link.chmod(0o755)
    provision = tmp_path / "provision-key.sh"
    provision.write_text(PROVISION.read_text().replace("/usr/local/bin/vexa-signin-link", str(link))
                         .replace("/run/vexa", str(run_dir)).replace("http://localhost:8001", "http://127.0.0.1:8001"))
    env = {"PATH": os.environ["PATH"], "ADMIN_API_TOKEN": "admin", "VEXA_LITE_STATE_DIR": str(state)}
    run = subprocess.run(["bash", str(provision)], env=env, capture_output=True, text=True, timeout=60)
    assert "Sign in to the dashboard (valid for 15 minutes)" in run.stdout, run.stdout + run.stderr
    token = re.search(r"http://localhost:3001/auth/verify\?token=(\S+)", run.stdout).group(1)
    claims, signature = token.split(".")
    key = hmac.new(secret.encode(), b"vexa-dashboard/sign-in-link/v1", hashlib.sha256).hexdigest()
    want = hmac.new(key.encode(), claims.encode(), hashlib.sha256).digest()
    assert base64.urlsafe_b64decode(signature + "==") == want
    assert json.loads(base64.urlsafe_b64decode(claims + "=="))["e"] == "self-host@vexa.ai"

    # `docker exec` starts without the minted admin key: the link command reads the saved one
    env.pop("ADMIN_API_TOKEN")
    again = subprocess.run([str(link), "you@example.com"], env=env, capture_output=True, text=True, timeout=30)
    assert again.returncode == 0 and "/auth/verify?token=" in again.stdout, again.stderr
    assert stat.S_IMODE((run_dir / "admin-token").stat().st_mode) == 0o600


def test_the_image_ships_the_link_command_and_registrations_are_closed():
    dockerfile = (LITE / "Dockerfile.lite").read_text()
    assert "meetings/shared/deploy/lite/bin/vexa-signin-link" in dockerfile
    assert "/app/dashboard/scripts/signin-link.mjs" in dockerfile
    assert "/app/dashboard/src/lib/sign-in-link/mint.mjs" in dockerfile
    entry = entrypoint()
    assert 'export ALLOW_REGISTRATIONS="${ALLOW_REGISTRATIONS:-false}"' in entry
