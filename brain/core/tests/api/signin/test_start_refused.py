"""A sign-in set wrong never starts: each unsafe setting is refused at start, and the safe shapes start. No database.
  python3 core/tests/api/signin/test_start_refused.py"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))

from core.api.signin import config
from core.tests import client
from core.api.records import keys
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
C.add("no client id and nothing else set: sign-in is off", config.configure({}) is None)
C.add("a sign-in setting without its client id is refused", isinstance(conf(BRAIN_GOOGLE_CLIENT_ID=None), str))
C.add("the production shape starts", isinstance(conf(), dict))
for why, change in [
        ("an http origin outside loopback", {"PANEL_ORIGIN": "http://brain.example.com"}),
        ("an origin with a path", {"PANEL_ORIGIN": "https://brain.example.com/x"}),
        ("an origin with userinfo", {"PANEL_ORIGIN": "https://a@brain.example.com"}),
        ("no origin", {"PANEL_ORIGIN": None}),
        ("no secret file", {"BRAIN_GOOGLE_SECRET_FILE": None}),
        ("a secret file that cannot be read", {"BRAIN_GOOGLE_SECRET_FILE": TMP + "/none"}),
        ("an empty allow-list", {"BRAIN_GOOGLE_ALLOW": ""}),
        ("a wildcard in the allow-list", {"BRAIN_GOOGLE_ALLOW": "*@example.com"}),
        ("an allowed address outside the domain", {"BRAIN_GOOGLE_ALLOW": "operator@example.com,x@gmail.com"}),
        ("no domain", {"BRAIN_GOOGLE_HD": None}),
        ("a wildcard domain", {"BRAIN_GOOGLE_HD": "*"}),
        ("an operator not on the allow-list", {"BRAIN_GOOGLE_OPERATOR": "boss@example.com"}),
        ("a token door not the provider's", {"BRAIN_GOOGLE_TOKEN_URL": "https://evil.example/token"}),
        ("a loopback token door without the test flag", {"PANEL_ORIGIN": "http://127.0.0.1:1", "BRAIN_GOOGLE_TOKEN_URL": "http://127.0.0.1:2/token"}),
        ("the test flag on a public origin", {"BRAIN_GOOGLE_TEST": "1"}),
        ("a loopback token door with userinfo", {"BRAIN_GOOGLE_TEST": "1", "PANEL_ORIGIN": "http://127.0.0.1:1", "BRAIN_GOOGLE_TOKEN_URL": "http://127.0.0.1@evil:2/t"}),
        ("a session longer than 30 days without use", {"BRAIN_SESSION_SECONDS": "2678400"})]:
    r = conf(**change)
    C.add("refused at start: " + why, isinstance(r, str), r)
r = conf(BRAIN_GOOGLE_TEST="1", PANEL_ORIGIN="http://127.0.0.1:1", BRAIN_GOOGLE_TOKEN_URL="http://127.0.0.1:2/token")
C.add("a stand starts with the test flag, a loopback origin and a loopback token door", isinstance(r, dict), r)
C.done("sign-in start")
