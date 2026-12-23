"""test_e2e_test.py · test_e2e.py with no database and no broker: who qualifies, what the press writes and asks, the end and the
hour's sweep, over fakes of the server module and the broker call.
  python3 core/api/test_e2e_test.py"""
import calendar, json, os, sys, time, types
sys.path.insert(0, os.path.dirname(__file__))
from client import Checks
import test_e2e

C = Checks()
ME = "11111111-1111-4111-8111-111111111111"
TP = "22222222-2222-4222-8222-222222222222"
OP = "00000000-0000-4000-8000-0000000000aa"
FG = {"connection": "vexa-meetings", "automation": "auto-1", "broker": "broker-1", "days": 90}

# ---- owner_of / qualifies ----------------------------------------------------------------------------------------------------
C.add("unset: off", test_e2e.owner_of({}.get) is None)
C.add("the owner's Person", test_e2e.owner_of({"BRAIN_TEST_E2E_PERSON": ME}.get) == ME)
try: test_e2e.owner_of({"BRAIN_TEST_E2E_PERSON": "someone"}.get); C.add("a bad value refuses the start", False)
except SystemExit: C.add("a bad value refuses the start", True)
cfg = {"e2e_owner": ME}
C.add("the owner's allow-list session qualifies", test_e2e.qualifies(cfg, ME, {"m": "a"}))
C.add("someone else's does not", not test_e2e.qualifies(cfg, "33333333-3333-4333-8333-333333333333", {"m": "a"}))
C.add("an open sign-in's (mode c) does not", not test_e2e.qualifies(cfg, ME, {"m": "c"}))
C.add("a code's session does not", not test_e2e.qualifies(cfg, ME, {"m": "a", "pp": 1}))
C.add("off: nobody", not test_e2e.qualifies({"e2e_owner": None}, ME, {"m": "a"}) and not test_e2e.qualifies(None, ME, {"m": "a"}))


# ---- fakes -------------------------------------------------------------------------------------------------------------------
class Fail(Exception): pass


class Cur:
    def __init__(s, rows): s.rows = rows
    def execute(s, sql, args=None): s.sql, s.args = sql, args; return s
    def fetchone(s): return s.rows[0] if s.rows else None
    def fetchall(s): return s.rows


class Tx:
    def __init__(s, rows): s.c = Cur(rows)
    def __enter__(s): return s.c
    def __exit__(s, *a): return False


WRITES, CALLS, ROWS = [], [], {"marked": [(1,)], "due": []}
S = types.SimpleNamespace(Fail=Fail, seedkeys=types.SimpleNamespace(OPERATOR=OP),
                          write=lambda caller, ops, **k: WRITES.append((caller, ops)) or [{}],
                          tx=lambda who: Tx(ROWS["due"] if who == ME and ROWS.get("mode") == "due" else ROWS["marked"]))
test_e2e.S = S
connections = types.ModuleType("connections")
connections.CFG = {"url": "http://broker"}
connections.SIGNIN_BROKER_S = 5
connections.first_grant = lambda: FG
connections.grant_sight = lambda *a: None
connections.call = lambda cfg, role, actor, session, method, path, body=b"", key=None, timeout=20: CALLS.append(
    (role, actor, session, method, path, json.loads(body))) or (200, {"status": "requested"})
signin = types.ModuleType("signin")
signin.TEST_SOURCE = "signin"
signin.group_id = lambda p: "group-of-" + p
signin.grant_id = lambda p, d: "grant-of-" + p
ERASED = []
signin.erase_test = lambda me, tp, door: ERASED.append((me, tp, door)) or (200, {})
sys.modules["connections"], sys.modules["signin"] = connections, signin

# ---- the press ---------------------------------------------------------------------------------------------------------------
ORDER = []
test_e2e.threading = types.SimpleNamespace(Thread=lambda target, args, **k: types.SimpleNamespace(
    start=lambda: ORDER.append(("thread", len(WRITES))) or target(*args)))
connections.CFG = None
test_e2e.start(ME, TP, "n1", "sid-1")
C.add("no broker configured: no marker, nothing asked", WRITES == [] and CALLS == [] and ORDER == [])
connections.CFG = {"url": "http://broker"}
real_write = S.write
S.write = lambda caller, ops, **k: (_ for _ in ()).throw(Fail("down"))
test_e2e.start(ME, TP, "n1", "sid-1")
C.add("a marker that cannot be written: nothing asked, the sign-in goes on", WRITES == [] and CALLS == [] and ORDER == [])
S.write = real_write
test_e2e.start(ME, TP, "n1", "sid-1")
C.add("the marker is written before the press answers, the rest after", ORDER == [("thread", 1)], ORDER)
mark = WRITES[0]
C.add("the marker is the owner's, on the test person", mark[0] == ME and mark[1][0]["node"] == TP
      and mark[1][0]["body"] == {"kind": test_e2e.MARK, "by": ME, "n": "n1"} and mark[1][0]["source"] == "signin")
g = WRITES[1]
body = g[1][0]["body"]
exp = calendar.timegm(time.strptime(body["expires"], "%Y-%m-%dT%H:%M:%SZ"))
C.add("the Grant is the test person's own, on the meetings Connection", g[0] == TP and body["person"] == TP and body["connection"] == "vexa-meetings")
C.add("the Grant ends within the hour", 0 < exp - time.time() <= test_e2e.TTL + 1, exp - time.time())
C.add("the Grant's rights are a sign-up's", [(o["src"], o["dst"], o["kind"]) for o in g[1][1:]] ==
      [("broker-1", "t", "change"), (OP, "t", "see"), (OP, "group-of-" + TP, "see"), ("auto-1", TP, "see")])
C.add("the broker is asked as the test person, in its new session",
      CALLS[0] == ("human", TP, "sid-1", "POST", "/api/broker-grants/grant-of-%s/e2e" % TP, {"owner": ME}), CALLS[0])

# ---- marked: the doors that would act as the test person --------------------------------------------------------------------
C.add("a marked test person is refused", test_e2e.marked(ME, TP) is True)
ROWS["marked"] = []
C.add("any other test person is not", test_e2e.marked(ME, TP) is False)
real_tx = S.tx
S.tx = lambda who: (_ for _ in ()).throw(OSError("down"))
C.add("unsure (a read that fails): refused", test_e2e.marked(ME, TP) is True)
S.tx = real_tx
ROWS["marked"] = [(1,)]
C.add("read as the owner, by the marker's source, writer and kind", test_e2e.MARKED.count("%s") == 4 and "by = %s::uuid" in test_e2e.MARKED)

# ---- the end -----------------------------------------------------------------------------------------------------------------
del CALLS[:]
test_e2e.end(ME, TP)
C.add("the end is asked for a marked test person", CALLS == [("human", TP, "erase:" + TP, "POST", "/api/broker-grants/grant-of-%s/e2e" % TP,
                                                              {"owner": ME, "end": True})], CALLS)
del CALLS[:]
ROWS["marked"] = []
test_e2e.end(ME, TP)
C.add("no end asked for any other test person", CALLS == [])
connections.call = lambda *a, **k: (_ for _ in ()).throw(OSError("down"))
ROWS["marked"] = [(1,)]
try: test_e2e.end(ME, TP); C.add("a broker that does not answer never stops the erase", True)
except Exception as e: C.add("a broker that does not answer never stops the erase", False, e)

# ---- the hour ----------------------------------------------------------------------------------------------------------------
ROWS.update(mode="due", due=[(TP,), ("44444444-4444-4444-8444-444444444444",)])
C.add("the sweep erases each due test person as the delete button does", test_e2e.sweep_once(ME) == 2
      and ERASED == [(ME, TP, "test-e2e-hour"), (ME, "44444444-4444-4444-8444-444444444444", "test-e2e-hour")], ERASED)
C.add("the sweep runs only where the owner is named", test_e2e.sweeper({"e2e_owner": None}) is None and test_e2e.sweeper(None) is None)
C.add("the due query skips the erased and waits the hour", "e.body->>'op' = 'erase'" in test_e2e.DUE and "make_interval(secs => %(ttl)s)" in test_e2e.DUE)
C.done("test_e2e")
