"""What is outside the API, replaced: the broker and the open web are stand-ins, no socket is opened.

  python3 core/tests/api/test_ports.py"""

import json
import os
import sys
import urllib.request

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api import fakes
from core.api import ports

COUNT = [0, 0]
RID = "11111111-1111-4111-8111-111111111111"


def check(name, good, got=None):
    COUNT[not good] += 1; print(("ok   " if good else "FAIL ") + name + ("" if good else "  · %r" % (got,)), flush=True)


try: ports.wired(); early = None
except RuntimeError as e: early = str(e)
check("asked for before the start: a fault that says so", early and "ports.use()" in early, early)

from core.tests.api import stand_in   # noqa: E402,F401  names the real ones, as the start does
from core.api.connections import broker   # noqa: E402
from core.api.connections import calls   # noqa: E402

real = ports.wired()
door = fakes.FakeDoor(lambda r: (200, json.dumps({"v": 1, "request_id": RID, "status": "ok", "answer": {"n": 1}}).encode()))
was = ports.instead(broker=door)
check("one of them replaced, the others as they were", was is real and ports.wired().sign_in is real.sign_in and ports.wired().broker is door)

broker.signed = lambda path, body: urllib.request.Request("http://broker.test" + path, data=json.dumps(body).encode(), method="POST")
got = broker.broker_call({"request_id": RID})
check("a call reaches the stand-in and its answer comes back", got["status"] == "ok" and door.asked[0].full_url == "http://broker.test/request", got)
door.away = True
got = broker.broker_call({"request_id": RID})
check("nobody there: failed, said plainly, never ok", got["status"] == "failed" and "did not answer" in got["reason"], got)
door.away, door.answers = False, lambda r: (503, b"")
got = broker.broker_call({"request_id": RID})
check("a refusal's status is named", got["status"] == "failed" and "503" in got["reason"], got)

calls.assertion.sign = lambda *a, **k: "signed"
door.answers = lambda r: (403, b'{"error": "no"}')
got = calls.call({"url": "http://keys.test", "keys": {"human": None}}, "human", "a", "s", "GET", "/api/connections")
check("the doors' own call: the status and the answer of a refusal", got == (403, {"error": "no"}), got)
door.away = True
check("the doors' own call, nobody there: 502", calls.call({"url": "http://keys.test", "keys": {"human": None}}, "human", "a", "s", "GET", "/x")[0] == 502)

ports.use(was); check("put back", ports.wired() is real)
print("ports: %d ok, %d failed" % tuple(COUNT)); sys.exit(1 if COUNT[1] else 0)
