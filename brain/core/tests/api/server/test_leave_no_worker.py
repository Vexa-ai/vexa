"""A brain-api started by main() without BRAIN_OPERATOR (no worker) still ends on SIGTERM, at once and with code 0, as one with the
worker does. A child process runs the real main() on a free port; its database pool, sign-in and public key are stand-ins, so no
database is needed. Needs psycopg, psycopg_pool and cryptography, like the server.
  python3 core/tests/api/server/test_leave_no_worker.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
import signal, socket, subprocess, time

CHILD = """
import contextlib, sys, types
sys.path.insert(0, sys.argv[1])
from core.api.server import app
class Cn:
    def execute(s, *a): return s
    def fetchone(s): return ("00000000-0000-0000-0000-0000000000a1",)
class Pool:
    @contextlib.contextmanager
    def connection(s): yield Cn()
app.ports.wired = lambda: types.SimpleNamespace(database=types.SimpleNamespace(pool=lambda *a, **k: Pool()))
app.caller_tokens.load_pub = lambda v: None
app.caller_tokens.configure_pq = lambda v: None
app.config.configure = lambda: None
app.auth.configure = lambda cfg: None
app.calls.configure = lambda: None
app.confirm.configure = lambda cfg: None
app.accounts_for_tests.start_sweep = lambda: None
app.main()
"""

C = client.Checks()


def free():
    x = socket.socket(); x.bind(("127.0.0.1", 0)); p = x.getsockname()[1]; x.close(); return p


port = free()
env = {k: v for k, v in os.environ.items() if k not in ("BRAIN_OPERATOR", "WEBAPP_PORT", "BRAIN_SIGNER_KEY", "BRAIN_SIGNER_KEY_PQ")}
env.update(BRAIN_PUBKEY="unused", BRAIN_DSN="unused", API_PORT=str(port), BIND_HOST="127.0.0.1")
p = subprocess.Popen([sys.executable, "-c", CHILD, BRAIN], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
up = False
for _ in range(200):
    if p.poll() is not None: break
    try: socket.create_connection(("127.0.0.1", port), 0.2).close(); up = True; break
    except OSError: time.sleep(0.05)
C.add("the process serves without a worker", up, p.poll())
t0 = time.monotonic(); p.send_signal(signal.SIGTERM)
try: out, _ = p.communicate(timeout=10)
except subprocess.TimeoutExpired: p.kill(); out, _ = p.communicate()
dt = time.monotonic() - t0
C.add("SIGTERM ends it in order: code 0, within 2 s", p.returncode == 0 and dt < 2, (p.returncode, round(dt, 2), out[-400:]))
C.done("leave_no_worker")
