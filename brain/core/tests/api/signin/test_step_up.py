"""The operator's own actions open only after a fresh re-authentication, for a short time, for that person, never renewed; the proof is
a fresh auth_time, else a fresh iat only for a step-up this server began. No database, no network.
  python3 core/tests/api/signin/test_step_up.py"""

import os
import sys
import tempfile
import time
import urllib.parse

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))

from core.api.records import keys
from core.api.signin import attach
from core.api.signin import config
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import step_up
from core.tests import client
from core.tests.api.stand_in import stand_in


# ---- the sign-in as a deployment sets it, invented addresses only; the server's part with no database ----
OPERATOR = keys.fid(1)   # the install root


class Server:
    """what the sign-in asks of the server, with no database: no person erased unless a test says so"""
    class Fail(Exception):
        def __init__(s, status, msg, **extra): s.status, s.msg, s.extra = status, msg, extra
    class seedkeys: OPERATOR = OPERATOR
    ERASED = set()
    ENDS = {}       # the session_end rows: a session's id -> its end
    DOWN = None     # an exception the database answers with, when a test takes it away
    @staticmethod
    def erased(p): return p in Server.ERASED
    @staticmethod
    def tx(caller):
        if Server.DOWN: raise Server.DOWN
        return Ends()


class Ends:
    """the two calls a sign-out makes, on the session_end rows: by the session's own id, never a scan"""
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, q, a):
        if q.startswith("SELECT core_session_end("): s.r = (a[0] not in Server.ENDS,); Server.ENDS.setdefault(a[0], a[1])
        elif q == "SELECT core_session_ended(%s)": s.r = (a[0] in Server.ENDS,)
        else: raise AssertionError("not a sign-out's call: " + q)
        return s
    def fetchone(s): return s.r


stand_in(Server)
TMP = tempfile.mkdtemp(prefix="signin-test-")
SECRET = os.path.join(TMP, "client_secret"); open(SECRET, "w").write("invented-for-test\n")
KEY = os.path.join(TMP, "session.key"); open(KEY, "wb").write(os.urandom(32))
BASE = {"BRAIN_GOOGLE_CLIENT_ID": "cid.apps.googleusercontent.com", "BRAIN_GOOGLE_SECRET_FILE": SECRET,
        "BRAIN_GOOGLE_ALLOW": "operator@example.com,ana@example.com", "BRAIN_GOOGLE_HD": "example.com",
        "BRAIN_GOOGLE_OPERATOR": "operator@example.com", "BRAIN_OPERATOR": OPERATOR, "PANEL_ORIGIN": "https://brain.example.com"}


def conf(**changes):
    e = dict(BASE)
    for k, v in changes.items():
        if v is None: e.pop(k, None)
        else: e[k] = v
    try: return config.configure(e)
    except SystemExit as x: return "refused: " + str(x)


C = client.Checks()
config.CFG = cfg = conf()
now, ME = int(time.time()), keys.fid(77)
FRESH = attach.FRESH_SECONDS


def signed_in(ago=0, **kw):
    """the session's fields as the sign-in seals them, `ago` seconds after it"""
    t = now - ago
    return dict({"g": cfg["gen"], "p": ME, "e": "operator@example.com", "hd": "example.com", "m": "a", "x": t + cfg["seconds"], "s": "s77"}, **kw)


# ---- what the step-up opens ---------------------------------------------------------------------------------------------------
C.add("a fresh step-up opens the person's own actions", step_up.elevated(signed_in(el=now + FRESH), ME) is True)
C.add("without one, a normal person", step_up.elevated(signed_in(), ME) is False)
C.add("past its time, closed again", step_up.elevated(signed_in(ago=FRESH + 5, el=now - 5), ME) is False)
C.add("a stamp longer than its time is refused: never renewed", step_up.elevated(signed_in(el=now + FRESH + 60), ME) is False)
C.add("never for another caller than the person who stepped up", step_up.elevated(signed_in(el=now + 60), keys.fid(78)) is False)
for who, kw in (("an open person", {"m": "c"}), ("a test person", {"m": "t", "t": keys.fid(9)}), ("a paired browser", {"pp": 1}),
                ("a stamp that is not a time", {"el": True})):
    C.add("never for %s" % who, step_up.elevated(signed_in(**dict({"el": now + 60}, **kw)), ME) is False)
C.add("never for a connector's token or a bearer", step_up.elevated(None, ME) is False)

# ---- the proof ----------------------------------------------------------------------------------------------------------------
C.add("an auth_time of just now proves it", step_up.step_proof({"auth_time": now - 20})[0] is True)
for why, claims in (("no auth_time on a plain sign-in", {"iat": now}), ("an old auth_time", {"auth_time": now - step_up.STEP_AUTH_AGE - 10}),
                    ("an auth_time in the future", {"auth_time": now + 3600}), ("an auth_time as text", {"auth_time": str(now)}),
                    ("a stale auth_time beside a fresh iat", {"auth_time": now - 3600, "iat": now})):
    C.add("no proof: " + why, step_up.step_proof(claims)[0] is False)
C.add("a fresh iat proves a step-up this server began", step_up.step_proof({"iat": now - 10}, el=True, since=now - 30)[0] is True)
C.add("...not an iat older than the step-up", step_up.step_proof({"iat": now - 200}, el=True, since=now - 30)[0] is False)
C.add("...not an iat in the future", step_up.step_proof({"iat": now + 3600}, el=True)[0] is False)
ok, why, facts = step_up.step_proof({"iat": now - 3600, "email": "ana@example.com"}, el=True)
C.add("a refused proof says why, with no personal data", not ok and why and "example.com" not in str(facts), (why, facts))

# ---- the provider is asked to re-authenticate ---------------------------------------------------------------------------------
class Browser:
    def send(s, status, obj=None, ctype=None, raw=None, headers=()): s.headers = dict(headers)


b = Browser(); round_trip.start(cfg, b, {"elevate": ["1"]})
state = sealed_values.unseal(cfg["k_state"], b.headers["Set-Cookie"].split("=", 1)[1].split(";")[0])
C.add("a step-up asks the provider for a fresh sign-in, and the state remembers it",
      state.get("el") == 1 and "prompt=login" in b.headers["Location"] and "max_age=0" in b.headers["Location"], (state, b.headers.get("Location")))
plain = urllib.parse.parse_qs(urllib.parse.urlsplit(round_trip.auth_request(cfg, "st", "nn", "v" * 43)).query)
C.add("a plain sign-in asks for no re-authentication", "max_age" not in plain and "prompt" not in plain)
b = Browser(); round_trip.start(cfg, b, {"elevate": ["1"], "attach": ["1"]})
state = sealed_values.unseal(cfg["k_state"], b.headers["Set-Cookie"].split("=", 1)[1].split(";")[0])
C.add("attaching a second account is never a step-up", state.get("a") == 1 and "el" not in state, state)
C.done("step-up")
