"""A cookie holds nothing the browser can change: a changed or foreign seal is nobody; state and session have their own keys; the
browser is sent back only to a path of this site; one key and epoch are one generation on every replica, a new epoch ends them. No database.
  python3 core/tests/api/signin/test_session_cookie.py"""

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))

from core.api.records import keys
from core.api.signin import sealed_values
from core.api.signin import session
from core.tests import client
from core.api.signin import config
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
one, same, next_epoch = conf(BRAIN_SESSION_KEY_FILE=KEY, BRAIN_SESSION_EPOCH="7"), conf(BRAIN_SESSION_KEY_FILE=KEY, BRAIN_SESSION_EPOCH="7"), conf(BRAIN_SESSION_KEY_FILE=KEY, BRAIN_SESSION_EPOCH="8")
now = int(time.time())


def cookie(cfg, **kw):
    return sealed_values.seal(cfg["k_session"], dict({"g": cfg["gen"], "p": keys.fid(5), "e": "ana@example.com", "hd": "example.com", "m": "a", "x": now + 600, "s": "s-live"}, **kw))


C.add("a live cookie is its person", session.person(one, cookie(one)) == keys.fid(5))
c = cookie(one)
C.add("a cookie changed by one character is nobody", session.person(one, c[:-2] + ("AA" if c[-2:] != "AA" else "BB")) is None)
C.add("a cookie sealed with another key is nobody", session.person(conf(), c) is None)
C.add("a cookie past its end is nobody", session.person(one, cookie(one, x=now - 1)) is None)
C.add("a session lives 30 days without use by default", one["seconds"] == 30 * 86400)
DAY = 86400
used29 = session.session_value(one, cookie(one, a=now - 29 * DAY, x=now + DAY))       # signed in 29 days ago, not used since
r29 = session.renewed(one, used29) if used29 else None
x29 = r29 and sealed_values.unseal(one["k_session"], r29[1].split("=", 1)[1].split(";", 1)[0])
C.add("a session used on day 29 lives on: 30 more days from that use", bool(x29) and x29["x"] >= now + 30 * DAY - 5, x29)
C.add("a session unused for 30 days ends", session.person(one, cookie(one, a=now - 31 * DAY, x=now - DAY)) is None)
C.add("on day 90 a session ends, however lately it was used", session.person(one, cookie(one, a=now - 90 * DAY - 1, x=now + 29 * DAY)) is None)
C.add("past 90 days from its sign-in a session is nobody, whatever its end", session.person(one, cookie(one, a=now - session.LONGEST - 1)) is None)
due = session.session_value(one, cookie(one, a=now - 86400))
renew = session.renewed(one, due) if due else None
fresh = renew and sealed_values.unseal(one["k_session"], renew[1].split("=", 1)[1].split(";", 1)[0])
C.add("a session in use is sealed again to end 30 days from now, its sign-in kept", bool(fresh) and fresh["x"] >= now + one["seconds"] - 5 and fresh["a"] == now - 86400, fresh)
late = session.session_value(one, cookie(one, a=now - session.LONGEST + 60, x=now + 30))
again = session.renewed(one, late) if late else None
C.add("...never past 90 days from its sign-in", bool(again) and int(again[1].split("Max-Age=")[1].split(";")[0]) <= 60, again)
C.add("a session sealed just now is not sealed again", session.renewed(one, dict(due or {}, x=now + one["seconds"])) is None)
C.add("a test person's session is never renewed: it ends with its owner", session.renewed(one, dict(due or {}, m="t")) is None)
unstamped = session.session_value(one, cookie(one, x=now + 600))                   # sealed before its sign-in time was kept
C.add("a cookie without its sign-in time counts from its end less its life", bool(unstamped) and unstamped["a"] == now + 600 - one["seconds"], unstamped)
C.add("the state's key is not the session's", one["k_state"] != one["k_session"])
C.add("a state cookie is never a session", session.person(one, sealed_values.seal(one["k_state"], {"g": one["gen"], "p": keys.fid(5), "m": "a", "x": now + 600, "s": "z"})) is None)
C.add("over https the cookies are __Host- cookies", one["session_cookie"] == "__Host-brain-session" and one["state_cookie"] == "__Host-brain-signin")
C.add("one key and one epoch: every replica reads the same cookie", same["gen"] == one["gen"] and session.person(same, cookie(one)) == keys.fid(5))
C.add("a new epoch ends every session", next_epoch["gen"] != one["gen"] and session.person(next_epoch, cookie(one)) is None)
C.add("no epoch set: it is 1, so a release that sets none ends no session", conf(BRAIN_SESSION_KEY_FILE=KEY)["gen"] == conf(BRAIN_SESSION_KEY_FILE=KEY, BRAIN_SESSION_EPOCH="1")["gen"])
C.add("no key file: each start is its own generation", conf()["gen"] != conf()["gen"])

for v in ("/panel", "/panel/x?y=1", "/panel%2Fa"):
    C.add("after sign-in the browser may go to %s" % v, sealed_values.safe_callback(v) == v)
for v in ("//evil.example", "/\\evil.example", "https://evil.example", "/%2F%2Fevil.example", "/%252F%252Fevil", "/a@b", "/a b", "", None, "/" + "a" * 600, "/%25252525252F"):
    C.add("...never to %r" % (v,), sealed_values.safe_callback(v) is None)
C.done("session cookie")
