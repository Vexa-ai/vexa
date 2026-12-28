"""The confirm origin has a key of its own and refuses to start with the session key or any unsafe setting; it admits no open
person and gives no caller to an open cookie, its own or the main origin's. No database.
  python3 core/tests/api/signin/test_confirm_origin.py"""

import os
import sys
import tempfile
import time
import uuid

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))

from core.api.signin import admit
from core.api.signin import confirm
from core.api.signin import sealed_values
from core.api.signin import session
from core.tests import client
from core.api.records import keys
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
MAIN = conf()
OWN = os.path.join(TMP, "confirm.key"); open(OWN, "wb").write(os.urandom(32))
SAME = os.path.join(TMP, "same.key"); open(SAME, "wb").write(open(OWN, "rb").read())


def start(main=MAIN, **changes):
    e = {"CONFIRM_ORIGIN": "https://confirm.brain.example.com", "CONFIRM_PORT": "18650", "CONFIRM_SESSION_KEY_FILE": OWN}
    for k, v in changes.items():
        if v is None: e.pop(k, None)
        else: e[k] = v
    try: return confirm.configure(main, e)
    except SystemExit as x: return "refused: " + str(x)


C.add("unset: no confirm origin", confirm.configure(MAIN, {}) is None)
c = start()
C.add("it starts with a cookie, keys and generation of its own", isinstance(c, dict) and c["session_cookie"] == "__Host-brain-confirm"
      and c["k_session"] != MAIN["k_session"] and c["gen"] != MAIN["gen"], c)
C.add("refused without a sign-in provider", isinstance(start(main=None), str))
for why, change in (("its key is the main session key", {"BRAIN_SESSION_KEY_FILE": SAME}), ("no key of its own outside loopback", {"CONFIRM_SESSION_KEY_FILE": None}),
                    ("the main origin itself", {"CONFIRM_ORIGIN": "https://brain.example.com"}), ("the same host on another port", {"CONFIRM_ORIGIN": "https://brain.example.com:8443"}),
                    ("http outside loopback", {"CONFIRM_ORIGIN": "http://confirm.brain.example.com"}), ("a path", {"CONFIRM_ORIGIN": "https://confirm.brain.example.com/x"}),
                    ("a port without an origin", {"CONFIRM_ORIGIN": None}), ("the API's own port", {"CONFIRM_PORT": "18640"})):
    r = start(**change); C.add("refused at start: " + why, isinstance(r, str), r)

loop = conf(BRAIN_OPEN_SIGNIN="1", PANEL_ORIGIN="http://127.0.0.1:1")
lc = confirm.configure(loop, {"CONFIRM_ORIGIN": "http://localhost:2", "CONFIRM_PORT": "3"})
C.add("no open person comes in there, though the main origin has open sign-in",
      isinstance(lc, dict) and not lc.get("open") and admit.mode_of(lc, "x@example.test", "", True) is None)


class Browser:
    def __init__(s, cookie): s.headers = {"Cookie": cookie}


def open_cookie(cfg):
    return sealed_values.seal(cfg["k_session"], {"g": cfg["gen"], "p": str(uuid.uuid4()), "e": "x@example.test", "hd": "", "m": "c", "x": int(time.time()) + 600, "s": "z"})


before = confirm.CFG; confirm.CFG = lc
own, main = open_cookie(lc), open_cookie(loop)
C.add("an open cookie sealed with its own key has no caller there", confirm.session_caller(Browser("%s=%s" % (lc["session_cookie"], own))) is None)
C.add("the main origin's open cookie has none either, under either name", confirm.session_caller(Browser("%s=%s" % (lc["session_cookie"], main))) is None
      and confirm.session_caller(Browser("%s=%s" % (loop["session_cookie"], main))) is None)
confirm.CFG = before
C.done("confirm origin")
