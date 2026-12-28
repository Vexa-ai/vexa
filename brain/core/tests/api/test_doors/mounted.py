"""The test doors are served only where a stand asks for them (BRAIN_TEST_DOORS=1), and one owner never holds more than
TEST_PEOPLE_MOST live test people, in count mode too. No database: the module's writers are stand-ins.
python3 core/tests/api/test_doors/mounted.py"""
import contextlib, os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")))
from core.api.request import errors
from core.api.test_doors import accounts_for_tests as a
from core.api.test_doors import doors

bad = 0
def check(what, ok, got=None):
    global bad
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else "  got %r" % (got,)))
    bad += 0 if ok else 1

def status(f, *args):
    try: return f(*args)
    except errors.Fail as e: return e.status

class S(doors.TestDoors):
    sent = None
    def send(s, st, obj, headers=None): s.sent = (st, obj); return st
    def wbody(s): return {}, None, False
    def no_dry(s, dry): pass
    def at_api(s, m, p, q): return s.send(404, {"error": "no such call"})

a.test_accounts = lambda: {"accounts": []}
a.test_new = lambda args, rid=None: {"person": "tp"}
a.test_enter = lambda person, rid=None: {"person": person}
a.config.CFG = {"count_only": True}
os.environ.pop("BRAIN_TEST_DOORS", None)
for name, call in (("POST /v1/test-account", lambda: S().v_test_new("POST", ["test-account"], {}, "me")),
                   ("GET /v1/test-accounts", lambda: S().v_test_list("GET", ["test-accounts"], {}, "me")),
                   ("POST /v1/test-account/{id}/enter", lambda: S().v_test_enter("POST", ["test-account", "x", "enter"], {}, "me")),
                   ("POST /api/auth/test/new", lambda: S().auth_test("POST", "/api/auth/test/new", {}))):
    check("unasked, %s is not mounted: 404" % name, status(call) == 404, status(call))
os.environ["BRAIN_TEST_DOORS"] = "1"
check("a stand that asks: GET /v1/test-accounts answers", status(lambda: S().v_test_list("GET", ["test-accounts"], {}, "me")) == 200)
os.environ.pop("BRAIN_TEST_DOORS")

class C:
    def execute(s, q, args=None): pass
@contextlib.contextmanager
def tx(me): yield C()
a.transaction.tx = tx
a.admit.writes_ok = lambda cfg, me, n, count=True, at=None: True
a.admit.writes_back = lambda *x: None
for live, want in ((a.TEST_PEOPLE_MOST, 429), (a.TEST_PEOPLE_MOST + 5, 429)):
    a.live_of = lambda c, me, live=live: live
    st, why, n = a.test_make({"count_only": True}, "me", {"kind": "x"})
    check("count mode, %d live: refused at the ceiling of %d" % (live, a.TEST_PEOPLE_MOST), st == want, (st, why))
a.limits.get = lambda key: 1000
a.live_of = lambda c, me: a.TEST_PEOPLE_MOST
st, why, n = a.test_make({"count_only": False}, "me", {"kind": "x"})
check("limit mode with a Limits record of 1000: still refused at %d" % a.TEST_PEOPLE_MOST, st == 429, (st, why))
print("mounted: %d wrong" % bad); sys.exit(1 if bad else 0)
