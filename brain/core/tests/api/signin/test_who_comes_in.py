"""Only the admitted come in: the allow-list with its domain proof, anyone only with open sign-in on and never through the MCP
connector, within the open sign-in's rates; the install root is never a person; an erased person comes back new. No database.
  python3 core/tests/api/signin/test_who_comes_in.py"""

import os
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))

from core.api.signin import admit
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
keys.OPERATOR = OPERATOR   # the install root this test names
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
cfg, opened = conf(), conf(BRAIN_OPEN_SIGNIN="1")

# ---- the allow-list -----------------------------------------------------------------------------------------------------------
C.add("an allowed address with its domain's proof comes in, in any case of letters", admit.admitted(cfg, "Operator@Example.COM", "example.com"))
for addr, hd in (("operator@example.com", ""), ("operator@example.com", "gmail.com"), ("operator@example.com", "example.com "),
                 ("bob@example.com", "example.com"), ("a@b@example.com", "example.com"), (None, "example.com")):
    C.add("not admitted: %r with domain proof %r" % (addr, hd), not admit.admitted(cfg, addr, hd))

# ---- open sign-in -------------------------------------------------------------------------------------------------------------
C.add("open sign-in is off unless set", cfg["open"] is False and admit.mode_of(cfg, "someone@example.test", "", True) is None)
C.add("with open sign-in on, anyone's address comes in as an open person", admit.mode_of(opened, "someone@example.test", "", True) == "c")
C.add("never through the MCP connector, open sign-in or not", admit.mode_of(opened, "someone@example.test", "", False) is None)
C.add("the allow-list goes first: the operator's address with its proof is an allow-list person", admit.mode_of(opened, "operator@example.com", "example.com", True) == "a")
C.add("our own domain without its proof is neither", admit.mode_of(opened, "operator@example.com", "", True) is None)
for v in ("bob@example.com", "x@sub.example.com", "a b@example.test", "a@b@example.test", "@example.test", "x@localhost", None, "a@example.test\n"):
    C.add("never an open person: %r" % (v,), not admit.open_person(opened, v))
for why, change in (("not 0 or 1", {"BRAIN_OPEN_SIGNIN": "yes"}), ("a node budget of 0", {"BRAIN_OPEN_NODES": "0"}),
                    ("a rate per address of 0", {"BRAIN_OPEN_RATE_ADDRESS": "0"}), ("a huge rate a minute", {"BRAIN_OPEN_RATE_MINUTE": "99999"})):
    r = conf(**dict({"BRAIN_OPEN_SIGNIN": "1"}, **change)); C.add("open sign-in refused at start: " + why, isinstance(r, str), r)

# ---- its rates ----------------------------------------------------------------------------------------------------------------
rated = conf(BRAIN_OPEN_SIGNIN="1", BRAIN_OPEN_RATE_ADDRESS="2", BRAIN_OPEN_RATE_MINUTE="3")
admit.RATE.clear()
C.add("one address signs in twice a minute, the third is refused", [admit.rate_ok(rated, "r@example.test", False) for _ in range(3)] == [True, True, False])
C.add("three new people a minute in all, the fourth is refused", [admit.rate_ok(rated, "n%d@example.test" % i, True) for i in range(4)] == [True, True, True, False])
C.add("a refusal is counted by its kind", dict(admit.REFUSED).get("new", 0) >= 1, admit.REFUSED)
C.add("a person coming back is not counted as new", admit.rate_ok(rated, "back@example.test", False))
admit.RATE.clear()
writes = conf(BRAIN_OPEN_SIGNIN="1", BRAIN_OPEN_WRITES_MINUTE="5")
C.add("an open person writes 5 a minute, each op of a batch counted, each person apart",
      [admit.writes_ok(writes, "p1", 3), admit.writes_ok(writes, "p1", 2), admit.writes_ok(writes, "p1", 1), admit.writes_ok(writes, "p2", 5)] == [True, True, False, True])
admit.RATE.clear()

# ---- who the person is --------------------------------------------------------------------------------------------------------
ana = admit.person_of(cfg, "ana@example.com", "222", OPERATOR)
C.add("the operator's address signs in as a person of its own, never as the install root",
      admit.person_of(cfg, "operator@example.com", "111", OPERATOR) == str(uuid.uuid5(config.PERSON_NS, OPERATOR + ":111")) != OPERATOR)
C.add("the same address at another provider account is another person", admit.person_of(cfg, "ana@example.com", "333", OPERATOR) != ana)
C.add("the install root is never signed in as", admit.after_erase(OPERATOR) is None)
C.add("a live person keeps its id", admit.after_erase(ana) == ana)
Server.ERASED.add(ana); again = admit.after_erase(ana)
C.add("an erased person signs in again as a new person", again not in (None, ana, OPERATOR), again)
C.add("...the same new person on every later sign-in", admit.after_erase(ana) == again)
Server.ERASED.add(again)
C.add("erased twice: a third person", admit.after_erase(ana) not in (None, ana, again))
Server.ERASED.clear()
C.done("who comes in")
