"""Test_e2e.py with no database and no broker: who qualifies, what the press writes and asks, the end and the
hour's sweep, over fakes of the server module and the broker call.
  python3 core/tests/api/signin/test_end_to_end_person.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.test_doors import end_to_end_person
from core.api.connections import calls
from core.api.connections import grants
from core.api.records import keys as records_keys
from core.api.signin import new_account
from core.api.signin import test_people
from core.api.test_doors import accounts_for_tests
from core.tests import client
from core.tests.api.stand_in import stand_in
import calendar, json, os, sys, time, types

C = client.Checks()
ME = "11111111-1111-4111-8111-111111111111"
TP = "22222222-2222-4222-8222-222222222222"
OP = "00000000-0000-4000-8000-0000000000aa"
FG = {"connection": "vexa-meetings", "automation": "auto-1", "broker": "broker-1", "days": 90}

# ---- owner_of / qualifies ----------------------------------------------------------------------------------------------------
C.add("unset: off", test_people.e2e_owner({}.get) is None)
C.add("the owner's Person", test_people.e2e_owner({"BRAIN_TEST_E2E_PERSON": ME}.get) == ME)
try: test_people.e2e_owner({"BRAIN_TEST_E2E_PERSON": "someone"}.get); C.add("a bad value refuses the start", False)
except SystemExit: C.add("a bad value refuses the start", True)
cfg = {"e2e_owner": ME}
C.add("the owner's allow-list session qualifies", end_to_end_person.qualifies(cfg, ME, {"m": "a"}))
C.add("someone else's does not", not end_to_end_person.qualifies(cfg, "33333333-3333-4333-8333-333333333333", {"m": "a"}))
C.add("an open sign-in's (mode c) does not", not end_to_end_person.qualifies(cfg, ME, {"m": "c"}))
C.add("a code's session does not", not end_to_end_person.qualifies(cfg, ME, {"m": "a", "pp": 1}))
C.add("off: nobody", not end_to_end_person.qualifies({"e2e_owner": None}, ME, {"m": "a"}) and not end_to_end_person.qualifies(None, ME, {"m": "a"}))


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
                          write=lambda caller, ops, **k: WRITES.append((caller, ops)) or [{"id": "grant-of-" + caller}],
                          tx=lambda who: Tx(ROWS["due"] if who == ME and ROWS.get("mode") == "due" else ROWS["marked"]))
stand_in(S)
calls.CFG = {"url": "http://broker"}
calls._operator = lambda: OP   # the database's operator, as write_grant reads it
records_keys.OPERATOR = OP   # the install root this test names
grants.SIGNIN_BROKER_S = 5
grants.first_grant = lambda: FG
grants.grant_sight = types.SimpleNamespace(grant_sight=lambda *a: None)
calls.call = lambda cfg, role, actor, session, method, path, body=b"", key=None, timeout=20: CALLS.append(
    (role, actor, session, method, path, json.loads(body))) or (200, {"status": "requested"})
new_account.group_id = lambda p: "group-of-" + p
grants.grant_of = lambda p, c, a: "grant-of-" + p
ERASED = []
accounts_for_tests.erase_test = lambda me, tp, door: ERASED.append((me, tp, door)) or (200, {})

# ---- the press ---------------------------------------------------------------------------------------------------------------
ORDER = []
end_to_end_person.threading = types.SimpleNamespace(Thread=lambda target, args, **k: types.SimpleNamespace(
    start=lambda: ORDER.append(("thread", len(WRITES))) or target(*args)))
calls.CFG = None
end_to_end_person.start(ME, TP, "n1", "sid-1")
C.add("no broker configured: no marker, nothing asked", WRITES == [] and CALLS == [] and ORDER == [])
calls.CFG = {"url": "http://broker"}
real_write = S.write
S.write = lambda caller, ops, **k: (_ for _ in ()).throw(Fail("down"))
end_to_end_person.start(ME, TP, "n1", "sid-1")
C.add("a marker that cannot be written: nothing asked, the sign-in goes on", WRITES == [] and CALLS == [] and ORDER == [])
S.write = real_write
end_to_end_person.start(ME, TP, "n1", "sid-1")
C.add("the marker is written before the press answers, the rest after", ORDER == [("thread", 1)], ORDER)
mark = WRITES[0]
C.add("the marker is the owner's, on the test person", mark[0] == ME and mark[1][0]["node"] == TP
      and mark[1][0]["body"] == {"kind": test_people.E2E_MARK, "by": ME, "n": "n1"} and mark[1][0]["source"] == "signin")
g = WRITES[1]
body = g[1][0]["body"]
exp = calendar.timegm(time.strptime(body["expires"], "%Y-%m-%dT%H:%M:%SZ"))
C.add("the Grant is the test person's own, on the meetings Connection", g[0] == TP and body["person"] == TP and body["connection"] == "vexa-meetings")
C.add("the Grant ends within the hour", 0 < exp - time.time() <= end_to_end_person.TTL + 1, exp - time.time())
C.add("the Grant's rights are a sign-up's", [(o["src"], o["dst"], o["kind"]) for o in g[1][1:]] ==
      [("broker-1", "t", "change"), (OP, "t", "see"), (OP, "group-of-" + TP, "see"), ("auto-1", TP, "see")])
C.add("the broker is asked as the test person, in its new session",
      CALLS[0] == ("human", TP, "sid-1", "POST", "/api/broker-grants/grant-of-%s/e2e" % TP, {"owner": ME}), CALLS[0])

# ---- marked: the doors that would act as the test person --------------------------------------------------------------------
C.add("a marked test person is refused", test_people.e2e_marked(ME, TP) is True)
ROWS["marked"] = []
C.add("any other test person is not", test_people.e2e_marked(ME, TP) is False)
real_tx = S.tx
S.tx = lambda who: (_ for _ in ()).throw(OSError("down"))
C.add("unsure (a read that fails): refused", test_people.e2e_marked(ME, TP) is True)
S.tx = real_tx
ROWS["marked"] = [(1,)]
C.add("read as the owner, by the marker's source, writer and kind", test_people.MARKED.count("%s") == 4 and "by = %s::uuid" in test_people.MARKED)

# ---- the end -----------------------------------------------------------------------------------------------------------------
del CALLS[:]
end_to_end_person.end(ME, TP)
C.add("the end is asked for a marked test person", CALLS == [("human", TP, "erase:" + TP, "POST", "/api/broker-grants/grant-of-%s/e2e" % TP,
                                                              {"owner": ME, "end": True})], CALLS)
del CALLS[:]
ROWS["marked"] = []
end_to_end_person.end(ME, TP)
C.add("no end asked for any other test person", CALLS == [])
calls.call = lambda *a, **k: (_ for _ in ()).throw(OSError("down"))
ROWS["marked"] = [(1,)]
try: end_to_end_person.end(ME, TP); C.add("a broker that does not answer never stops the erase", True)
except Exception as e: C.add("a broker that does not answer never stops the erase", False, e)

# ---- the hour ----------------------------------------------------------------------------------------------------------------
ROWS.update(mode="due", due=[(TP,), ("44444444-4444-4444-8444-444444444444",)])
C.add("the sweep erases each due test person as the delete button does", end_to_end_person.sweep_once(ME) == 2
      and ERASED == [(ME, TP, "test-e2e-hour"), (ME, "44444444-4444-4444-8444-444444444444", "test-e2e-hour")], ERASED)
C.add("the sweep runs only where the owner is named", end_to_end_person.sweeper({"e2e_owner": None}) is None and end_to_end_person.sweeper(None) is None)
C.add("the due query skips the erased and waits the hour", "e.body->>'op' = 'erase'" in end_to_end_person.DUE and "make_interval(secs => %(ttl)s)" in end_to_end_person.DUE)
C.done("test_e2e")
