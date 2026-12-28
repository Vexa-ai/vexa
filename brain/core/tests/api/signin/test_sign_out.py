"""A sign-out reaches every replica: one row by the session's id, read back by any replica; with the database away the session stops
here at once and the person is told; a «not ended» older than the trust window is not trusted. The session_end rows are a stand-in.
  python3 core/tests/api/signin/test_sign_out.py"""

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))

from core.api.oauth import tokens
from core.api.records import keys
from core.api.signin import config
from core.api.signin import ended
from core.api.signin import sealed_values
from core.api.signin import session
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
now = int(time.time())


def elsewhere():
    """another replica: it knows only what the rows say"""
    ended.ENDED.until.clear(); ended.LIVE.until.clear()


def cookie(**kw):
    return sealed_values.seal(cfg["k_session"], dict({"g": cfg["gen"], "p": keys.fid(5), "e": "ana@example.com", "hd": "example.com", "m": "a", "x": now + 600, "s": "s-live"}, **kw))


C.add("a sign-out writes one row by the session's id, until the session's own end", ended.end("s-out", now + 600) and Server.ENDS == {"s-out": now + 600}, Server.ENDS)
C.add("signing out again writes nothing new", ended.end("s-out", now + 600) and len(Server.ENDS) == 1)
elsewhere()
C.add("another replica refuses the signed-out session", ended.ended("s-out") is True and session.person(cfg, cookie(s="s-out")) is None)
C.add("...and keeps a session that was not signed out", ended.ended("s-live") is False and session.person(cfg, cookie()) == keys.fid(5))
C.add("a browser paired by a person who signed out elsewhere stops with them",
      session.person(cfg, cookie(s="s-paired", pp=1, os="s-out")) is None and session.person(cfg, cookie(s="s-paired", pp=1, os="s-live")) == keys.fid(5))
Server.ENDS["grant-1"] = now + 600; elsewhere()
C.add("a connector's grant revoked on another replica is refused here", tokens.revoked("grant-1") is True)
C.add("what is not a session's id has ended", ended.ended(None) is True and ended.ended("") is True)

elsewhere(); ended.ended("s-x")
Server.DOWN = RuntimeError("the pool is busy"); real, t0 = ended.time.time, time.time()
ended.time.time = lambda: t0 + ended.FRESH + 1
C.add("the database busy within the trust window: the last «not ended» holds", ended.ended("s-x") is False)
ended.time.time = lambda: t0 + ended.TRUSTED + 1
C.add("the database busy past the trust window: the session is refused", ended.ended("s-x") is True)
ended.time.time = real; elsewhere()
C.add("the database busy and the session never read: refused", ended.ended("s-y") is True)
real_sleep, time.sleep = time.sleep, (lambda s: None)
C.add("the database away: the sign-out says it could not reach every replica, and the session stops here at once",
      ended.end("s-z", now + 600) is False and ended.ended("s-z") is True)
time.sleep, Server.DOWN = real_sleep, None
C.done("sign-out")
