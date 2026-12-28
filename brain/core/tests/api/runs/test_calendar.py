"""What the calendar integration added to automation.v1, mapping.v1 and the worker, run for real in
the language and the worker against in-memory stand-ins (get_node, find, write): the for_each schedule (what it picks, once per slot,
the FOR_EACH_MAX bound), {new: uuid} (stable on a retry), answer.* after a request step, {copy: node}, the epoch_ms and url converters,
a per_person mapping with carry (the key holds the person; the person, the node and the carried arguments are the worker's own),
rule 23's mapped Person (the load check and the run check), and the require step. The database's own walls are proven on the image (shared/deploy/proofs/test/worker_test.py).

  python3 core/tests/api/runs/test_calendar.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker
from core.api.connections import declared_accounts
from core.api.language import check as language_check
from core.api.language import automation_limits
from core.api.language import clock as language_clock
from core.api.language import convert
from core.api.language import forms
from core.api.language import mapping as language_mapping
from core.api.language import pipeline as language_steps
from core.api.language import values
from core.api.records import keys
from core.api.limits import limits
from core.api.request import context
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs.step_kinds import step_values
from core.api.runs import worker
from core.api.request import errors
from core.tests.api.stand_in import stand_in, library
import copy, json, os, sys, types, uuid
from core.api.records import nodes as records_nodes
from core.api.runs import step_kinds as runs_steps

ROOT = BRAIN

OP = "99999999-0000-4000-8000-00000000000a"; ME = "11111111-1111-4111-8111-111111111111"; PERSON = "66666666-6666-4666-8666-666666666666"
OTHER = "77777777-7777-4777-8777-777777777777"; SCOPE = "44444444-4444-4444-8444-444444444444"; MID = "99999999-9999-4999-8999-999999999999"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:500]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


Fail = errors.Fail   # the core's own refusal, with its extra (reason, id): the worker reads them


class Store:
    def __init__(s): s.n = {}; s.scope = []; s.writes = []; s.walk_fail = False; s.hidden = set(); s.walks = []
    def add(s, nid, body, by=OP, scope=True):
        s.n[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": by, "facts": []}
        if scope: s.scope.append(nid)
    def get_node(s, caller, nid, q=None):
        if nid not in s.n or (caller == ME and nid in s.hidden): raise Fail(404, "")
        return copy.deepcopy(s.n[nid])
    def find(s, caller, q):   # find as the core answers it: the kind, as caller sees it, oldest first, lim, a cursor bound to its query
        s.walks.append((caller, q))
        if s.walk_fail: raise Fail(403, "")
        key = repr([caller] + [q.get(k) for k in ("kind", "in", "held_by", "held", "where")])
        c = (q.get("cursor") or [None])[0]
        if c and not c.startswith(key + "@"): raise Fail(400, "cursor belongs to another find or caller")
        i, lim = int(c.rsplit("@", 1)[1]) if c else 0, int(q["lim"][0])
        ids = [x for x in s.scope if not (caller == ME and x in s.hidden) and json.loads(s.n[x]["body"]).get("kind") == q["kind"][0]]
        r = {"results": [{"id": x, "body": json.loads(s.n[x]["body"])} for x in ids[i:i + lim]]}
        if i + lim < len(ids): r["cursor"] = "%s@%d" % (key, i + lim)
        return r
    def write(s, caller, ops, pre=None, post=None):
        s.writes.append((caller, ops))
        return [{"id": u(1000 + len(s.writes))} for _ in ops]


st = Store()
S = types.SimpleNamespace(limit=lambda n: loading.LIMS[n], get_node=st.get_node, write=st.write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP, ALL="x",
                          AGENT=types.SimpleNamespace(v=None), reads=types.SimpleNamespace(find=st.find), erased=lambda p: False)
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
stand_in(S)
T = [1_800_000_000.0]
language_clock.now = lambda: T[0]
import time as real_time
for folder in ("runs", "language"): library(folder, "time", types.SimpleNamespace(time=lambda: T[0], sleep=lambda x: None, monotonic=real_time.monotonic))


def auto(trigger, steps, **kw):
    return dict({"kind": "Automation", "name": "t", "run_as": ME, "scope": SCOPE, "trigger": trigger, "steps": steps}, **kw)


# ---- load checks: for_each ---------------------------------------------------------------------------------------------------------
FE = {"kind": "PlannedJoin", "when": {"all": [{"path": "record.state", "op": "eq", "value": "planned"}]}, "due": {"field": "at", "lead": 120}}
STEP = {"action": "set_field", "on": "record", "field": "state", "value": "joining"}
good = auto({"every": 60, "for_each": FE}, [STEP])
check("for_each: kind, when and due fit", language_check.check_automation(good) is None, language_check.check_automation(good))
check("for_each: kind alone fits", language_check.check_automation(auto({"every": 60, "for_each": {"kind": "Watch"}}, [STEP])) is None)
check("for_each: a space (a Group's id or a @seed: key) fits", language_check.check_automation(auto({"every": 60, "for_each": {"kind": "Watch", "space": SCOPE}}, [STEP])) is None
      and language_check.check_automation(auto({"every": 60, "for_each": {"kind": "Watch", "space": "@seed:base:service-accounts-group"}}, [STEP])) is None)
# {now: time, plus_days}: a bounded window end for a request argument (a calendar read's timeMax)
def CHK(b):
    """the shape check, then the seeded Limits record (the numbers live in the record)"""
    return language_check.check_automation(b) or automation_limits.within(b, loading.LIMS, loading.CEILS)
import datetime as _dt
RQ = lambda args: auto({"every": 60}, [{"action": "request", "connection": "c", "call": "x.list", "args": args}])
check("now: plain now fits a request argument", language_check.check_automation(RQ({"timeMin": {"now": "time"}})) is None, language_check.check_automation(RQ({"timeMin": {"now": "time"}})))
check("now: plus_days 1 and 366 fit", language_check.check_automation(RQ({"timeMax": {"now": "time", "plus_days": 1}})) is None and language_check.check_automation(RQ({"timeMax": {"now": "time", "plus_days": 366}})) is None)
for what, v in (("0", 0), ("367", 367), ("-1", -1), ("a string", "60"), ("true", True), ("a float", 1.5)):
    check("now: plus_days %s is refused" % what, CHK(RQ({"timeMax": {"now": "time", "plus_days": v}})) is not None)
check("now: another key beside now is refused", language_check.check_automation(RQ({"timeMax": {"now": "time", "plus": 1}})) is not None)
ok0, t0 = values.value({"now": "time"}, {}); ok60, t60 = values.value({"now": "time", "plus_days": 60}, {})
p_ = lambda t: _dt.datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ")
check("now: plus_days 60 is the worker's time 60 days ahead, RFC 3339 UTC to the second", ok0 and ok60 and abs((p_(t60) - p_(t0)).total_seconds() - 60 * 86400) <= 2, (t0, t60))
check("now: a body that slipped past the check is never evaluated out of bounds", values.value({"now": "time", "plus_days": 999}, {}) == (False, None))
# {now: time, plus_minutes}: N whole minutes ahead, at most the Limits record's now_plus_minutes; not with plus_days
check("now: plus_minutes 1 and the record's top fit", CHK(RQ({"until": {"now": "time", "plus_minutes": 1}})) is None
      and CHK(RQ({"until": {"now": "time", "plus_minutes": loading.LIMS["now_plus_minutes"]}})) is None, CHK(RQ({"until": {"now": "time", "plus_minutes": 1}})))
check("now: plus_minutes above now_plus_minutes is refused", "now_plus_minutes" in (CHK(RQ({"until": {"now": "time", "plus_minutes": loading.LIMS["now_plus_minutes"] + 1}})) or ""))
for what, v in (("0", 0), ("-1", -1), ("a string", "5"), ("true", True), ("a float", 1.5)):
    check("now: plus_minutes %s is refused" % what, language_check.check_automation(RQ({"until": {"now": "time", "plus_minutes": v}})) is not None)
check("now: plus_days with plus_minutes is refused", "not both" in (language_check.check_automation(RQ({"until": {"now": "time", "plus_days": 1, "plus_minutes": 5}})) or ""))
ok15, t15 = values.value({"now": "time", "plus_minutes": 15}, {})
check("now: plus_minutes 15 is the worker's time 15 minutes ahead", ok15 and abs((p_(t15) - p_(t0)).total_seconds() - 15 * 60) <= 2, (t0, t15))
_old = limits_record()
_old["values"] = {k: x for k, x in _old["values"].items() if k != "now_plus_minutes"}
_ol, _oc, _ow = limits.check(_old)
check("limits: a record without now_plus_minutes passes check as before, and reads 60", _ow is None and _ol["now_plus_minutes"] == 60, _ow)
check("now: under such a record plus_minutes 60 fits and 61 is refused",
      automation_limits.within(RQ({"until": {"now": "time", "plus_minutes": 60}}), _ol, _oc) is None and "now_plus_minutes" in (automation_limits.within(RQ({"until": {"now": "time", "plus_minutes": 61}}), _ol, _oc) or ""))
check("limits: now_plus_minutes 0, when present, is refused", limits.check(dict(_old, values=dict(_old["values"], now_plus_minutes=0)))[2] is not None)
check("now: both, slipped past the check, are never evaluated", values.value({"now": "time", "plus_days": 1, "plus_minutes": 5}, {}) == (False, None))
check("for_each: a space that is not an id or a @seed: key is refused", language_check.check_automation(auto({"every": 60, "for_each": {"kind": "Watch", "space": "group"}}, [STEP])) is not None
      and language_check.check_automation(auto({"every": 60, "for_each": {"kind": "Watch", "space": 5}}, [STEP])) is not None)
BADFE = [("not an object", "x"), ("no kind", {}), ("a kind that is no name", {"kind": "a b"}), ("an unknown key", {"kind": "W", "each": 1}),
         ("a bad when", {"kind": "W", "when": {"all": []}}), ("when that is not a condition", {"kind": "W", "when": 5}),
         ("due not an object", {"kind": "W", "due": 5}), ("due without lead", {"kind": "W", "due": {"field": "at"}}),
         ("due with an extra key", {"kind": "W", "due": {"field": "at", "lead": 1, "x": 1}}), ("a negative lead", {"kind": "W", "due": {"field": "at", "lead": -1}}),
         ("a lead over 30 days", {"kind": "W", "due": {"field": "at", "lead": 2592001}}), ("a lead that is no integer", {"kind": "W", "due": {"field": "at", "lead": 1.5}}),
         ("a due field that is no name", {"kind": "W", "due": {"field": "a.b", "lead": 1}})]
for name, fe in BADFE:
    check("for_each refused: %s" % name, CHK(auto({"every": 60, "for_each": fe}, [STEP])) is not None)
check("for_each belongs to a schedule: on a change trigger it is refused", language_check.check_automation(auto({"on": "change", "kind": "W", "for_each": FE}, [STEP])) is not None)
check("for_each lead 0 and 2592000 are the bounds that fit", all(CHK(auto({"every": 60, "for_each": {"kind": "W", "due": {"field": "at", "lead": n}}}, [STEP])) is None for n in (0, 2592000)))
check("a schedule of 59 seconds is still refused", CHK(auto({"every": 59, "for_each": FE}, [STEP])) is not None)
check("for_each_nodes is 200 in the seeded Limits record", loading.LIMS["for_each_nodes"] == 200)

# ---- A.due ------------------------------------------------------------------------------------------------------------------------
clock = lambda: 1_800_000_000
d = {"due": {"field": "at", "lead": 120}}
check("due: no due holds", language_check.due({}, {}) is True)
check("due: a time within the lead holds", language_check.due(d, {"at": 1_800_000_100}, clock) is True and language_check.due(d, {"at": "2027-01-15T08:10:00Z"}, clock) is False)
check("due: already past holds (a missed slot still runs)", language_check.due(d, {"at": 1_700_000_000}, clock) is True)
check("due: exactly at the lead holds, one second later does not", language_check.due(d, {"at": 1_800_000_120}, clock) is True and language_check.due(d, {"at": 1_800_000_121}, clock) is False)
check("due: a field that is no time, or absent, does not hold", language_check.due(d, {"at": "soon"}, clock) is False and language_check.due(d, {}, clock) is False and language_check.due(d, {"at": None}, clock) is False)

# ---- for_each_nodes and schedules ----------------------------------------------------------------------------------------------------
WA, WB, WC, WD, WE, WF = u(21), u(22), u(23), u(24), u(25), u(26)
pj = lambda state="planned", at=1_800_000_060, end=1_800_003_600: {"kind": "PlannedJoin", "state": state, "at": at, "end": end}
st.add(WA, pj()); st.add(WB, pj(state="joined")); st.add(WC, pj(at=1_800_009_999)); st.add(WD, {"kind": "Card", "state": "planned", "at": 1_800_000_060})
st.add(WE, pj(at=1_700_000_000)); st.add(WF, pj()); st.hidden.add(WF)
AID = u(50); st.add(AID, auto({"every": 60, "for_each": FE}, [STEP]), scope=False)
wk = worker.Worker(OP); wk.autos = {AID: st.n[AID]}; wk.vals = {}
Q = []; wk.enqueue = lambda a, key, inp, depth, chain=None: Q.append((key, inp, depth))
got = wk.for_each_nodes(st.n[AID], FE)
check("for_each_nodes: kind, when and due pick the nodes; another kind, another state, not yet due are left; a past due still runs", got == [WA, WE], got)
check("for_each_nodes: a node run_as may not see is left out, and the find is read as run_as, never the operator", WF not in got and st.walks[-1][0] == ME and st.walks[-1][1]["in"] == [SCOPE], st.walks[-1])
check("for_each_nodes: the find is a page of the kind in the scope, oldest first, with no condition", st.walks[-1][1]["kind"] == ["PlannedJoin"] and st.walks[-1][1]["desc"] == ["0"]
      and st.walks[-1][1]["lim"] == [str(loading.LIMS["list_nodes"])] and "held_by" not in st.walks[-1][1], st.walks[-1])
st.walk_fail = True; check("for_each_nodes: a find that fails runs nothing", wk.for_each_nodes(st.n[AID], FE) == []); st.walk_fail = False
check("for_each_nodes: without when and due every node of the kind is picked", set(wk.for_each_nodes(st.n[AID], {"kind": "PlannedJoin"})) == {WA, WB, WC, WE})
# ---- a due lead read from a field ({on, field, default}) --------------------------------------------------------------
LF = lambda on, field="lead", default=120: {"kind": "PlannedJoin", "when": {"all": [{"path": "record.state", "op": "eq", "value": "planned"}]},
                                            "due": {"field": "at", "lead": {"on": on, "field": field, "default": default}}}
check("due lead {on, field, default} fits (record, a copy, a keyed node)", all(CHK(auto({"every": 60, "for_each": LF(o)}, [STEP])) is None for o in
      ("record", {"copy": "record.account"}, {"key": {"copy": "record.account"}, "space": "@seed:connectors:group", "prefix": "account"})))
for name, ld in [("a lead object without default", {"on": "record", "field": "lead"}), ("a lead object with an extra key", {"on": "record", "field": "lead", "default": 1, "x": 1}),
                 ("a negative default", {"on": "record", "field": "lead", "default": -1}), ("a default that is no integer", {"on": "record", "field": "lead", "default": 1.5}),
                 ("a lead field that is no name", {"on": "record", "field": "a.b", "default": 1}), ("a lead on that is no target", {"on": 5, "field": "lead", "default": 1}),
                 ("a default over 30 days", {"on": "record", "field": "lead", "default": 2592001}), ("a lead that is a string", "120")]:
    check("due lead refused: " + name, CHK(auto({"every": 60, "for_each": {"kind": "W", "due": {"field": "at", "lead": ld}}}, [STEP])) is not None)
LIM2 = dict(loading.LIMS, due_lead_seconds=600); CEIL2 = dict(loading.CEILS, due_lead_seconds=1200)
NB = lambda lead, needs=None: dict(auto({"every": 60, "for_each": {"kind": "W", "due": {"field": "at", "lead": lead}}}, [STEP]), **({"needs": needs} if needs else {}))
check("within() checks a lead against the automation's own due_lead_seconds (needs applied), the top the worker caps a read lead at",
      automation_limits.within(NB(900, {"due_lead_seconds": 900}), LIM2, CEIL2) is None and automation_limits.within(NB({"on": "record", "field": "lead", "default": 900}, {"due_lead_seconds": 900}), LIM2, CEIL2) is None
      and automation_limits.within(NB(900), LIM2, CEIL2) is not None and automation_limits.within(NB(1000, {"due_lead_seconds": 900}), LIM2, CEIL2) is not None)
check("an id with a trailing newline is no id", forms.UUID.match(ME + "\n") is None and forms.UUID.match(ME) is not None)
dl = {"due": {"field": "at", "lead": {"on": "record", "field": "lead", "default": 120}}}
check("A.due: a {on, field, default} lead with nothing read uses the default", language_check.due(dl, {"at": 1_800_000_120}, clock) is True and language_check.due(dl, {"at": 1_800_000_121}, clock) is False)
check("A.due: the lead read is used", language_check.due(dl, {"at": 1_800_000_300}, clock, lead=300) is True and language_check.due(dl, {"at": 1_800_000_301}, clock, lead=300) is False)
check("A.lead_read: whole seconds (an integer or decimal digits) as read", language_check.lead_read(dl["due"], 300, 2592000) == 300 and language_check.lead_read(dl["due"], "300", 2592000) == 300 and language_check.lead_read(dl["due"], 0, 2592000) == 0)
check("A.lead_read: absent, negative, fractional, a word or a bool -> the default", all(language_check.lead_read(dl["due"], v, 2592000) == 120 for v in (None, -5, 1.5, "soon", True, {"x": 1})))
check("A.lead_read: above the top -> the top", language_check.lead_read(dl["due"], 9_999_999, 2592000) == 2592000)
lw = Store(); S.reads.find = lw.find; LREADS = []
def _lget(caller, nid, q=None): LREADS.append((caller, nid)); return lw.get_node(caller, nid, q)
S.get_node = _lget
ACC1, ACC2, ACC3 = u(31), u(32), u(33)
lw.add(ACC1, {"kind": "CalendarAccount", "lead": 600}, scope=False); lw.add(ACC2, {"kind": "CalendarAccount"}, scope=False); lw.add(ACC3, {"kind": "CalendarAccount", "lead": 600}, scope=False); lw.hidden.add(ACC3)
J1, J2, J3, J4, J5 = u(41), u(42), u(43), u(44), u(45)
pa = lambda at, acc=None, **k: dict({"kind": "PlannedJoin", "state": "planned", "at": at}, **({"acc": acc} if acc else {}), **k)
lw.add(J1, pa(1_800_000_500, ACC1)); lw.add(J2, pa(1_800_000_700, ACC1)); lw.add(J3, pa(1_800_000_500, ACC2)); lw.add(J4, pa(1_800_000_500, ACC3)); lw.add(J5, pa(1_800_000_500, "not-an-id"))
J6 = u(46); lw.add(J6, pa(1_800_000_250, None, lead=300))
AL = u(51); lw.add(AL, auto({"every": 60, "for_each": LF({"copy": "record.acc"})}, [STEP]), scope=False)
wl = worker.Worker(OP); wl.autos = {AL: lw.n[AL]}; wl.vals = {}
A_now = language_clock.now; language_clock.now = lambda: 1_800_000_000
try:
    got = wl.for_each_nodes(lw.n[AL], LF({"copy": "record.acc"}))
    check("for_each_nodes: a lead read from the node the record names: 600 s picks a join 500 s away, not one 700 s away", J1 in got and J2 not in got, got)
    check("for_each_nodes: that node without the field, unreadable to run_as, or not named -> the default 120 s", not ({J3, J4, J5} & set(got)), got)
    check("for_each_nodes: the named node is read once a slot, as run_as", [x for x in LREADS if x[1] == ACC1] == [(ME, ACC1)], LREADS)
    J7 = u(47); lw.add(J7, pa(1_800_000_100, "k1", sp=ACC1 + "\n"))
    LK = LF({"key": {"copy": "record.acc"}, "space": {"copy": "record.sp"}, "prefix": "account"})
    try: got = wl.for_each_nodes(lw.n[AL], LK); ok7 = J7 in got
    except Exception as x: ok7 = False; got = repr(x)
    check("a keyed lead whose copied space is an id with a trailing newline never raises out of the slot (default 120 s)", ok7, got)
    got = wl.for_each_nodes(lw.n[AL], LF("record"))
    check("for_each_nodes: a lead read from the record itself (on: record)", J6 in got and J1 not in got, got)
finally:
    language_clock.now = A_now

many = Store(); S.reads.find = many.find; S.get_node = many.get_node
for i in range(loading.LIMS["for_each_nodes"] + 30): many.add(u(5000 + i), {"kind": "Watch"})
many.add(AID, auto({"every": 60, "for_each": {"kind": "Watch"}}, [STEP]), scope=False)
check("for_each_nodes: at most FOR_EACH_MAX nodes in one slot", len(wk.for_each_nodes(many.n[AID], {"kind": "Watch"})) == loading.LIMS["for_each_nodes"])
S.reads.find = st.find; S.get_node = st.get_node
# for_each space (the list read every 6 hours): the nodes keyed in a Group's key space (the Group's change links out), not the scope
GRP = u(60); SP = Store(); S.get_node = SP.get_node
MEMBER_OF = [GRP]
def sp_find(caller, q):
    if q.get("held_by") == [caller] or q.get("in") == [caller]: raise Fail(404, "")   # as live: an Identity's own node is the operator's alone
    return SP.find(caller, q)
S.reads.find = sp_find
GROUPS_READ = []
class _Groups:                                  # core_groups() as run_as: run_as itself, its groups (closure kind 1) and "all"
    def __init__(s, me): s.me = me
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, args=None):
        GROUPS_READ.append((s.me, sql))
        return types.SimpleNamespace(fetchall=lambda: [(s.me,)] + [(g,) for g in MEMBER_OF] + [(S.ALL,)])
S.tx = _Groups
from core.api.request import transaction as _transaction; _transaction.tx = _Groups   # stand_in(S) put the empty tx there, S having none then
VA, VB, VC = u(61), u(62), u(63)
SP.add(VA, {"kind": "Thing", "person": PERSON}); SP.add(VB, {"kind": "Thing", "person": OTHER}); SP.add(VC, {"kind": "Other"}); SP.hidden.add(VB)
SP.add(AID, auto({"every": 60, "for_each": {"kind": "Thing", "space": GRP}}, [STEP]), scope=False)
got = wk.for_each_nodes(SP.n[AID], {"kind": "Thing", "space": GRP})
check("for_each space: the Group's keyed nodes of the kind, as run_as sees them", got == [VA], got)
check("for_each space: the find is the nodes the Group holds with change, read as run_as", SP.walks[-1][0] == ME and SP.walks[-1][1]["held_by"] == [GRP]
      and SP.walks[-1][1]["held"] == ["change"] and "in" not in SP.walks[-1][1], SP.walks[-1])
SP.walk_fail = True; check("for_each space: a find that fails runs nothing", wk.for_each_nodes(SP.n[AID], {"kind": "Thing", "space": GRP}) == []); SP.walk_fail = False
n0 = len(SP.walks)
MEMBER_OF[:] = []; check("for_each space: run_as not a member of the Group: nothing runs, and the Group is never read",
                         wk.for_each_nodes(SP.n[AID], {"kind": "Thing", "space": GRP}) == [] and len(SP.walks) == n0); MEMBER_OF[:] = [GRP]
check("for_each space: membership is core_groups() read as run_as, never a read of run_as's own node (404 live)",
      GROUPS_READ and GROUPS_READ[-1][0] == ME and "core_groups()" in GROUPS_READ[-1][1] and not any(c in (q.get("held_by") or []) + (q.get("in") or []) for c, q in SP.walks), SP.walks[-2:])
for i in range(loading.LIMS["for_each_nodes"] + 50): SP.add(u(7000 + i), {"kind": "Thing", "person": PERSON})
s0 = wk.for_each_nodes(SP.n[AID], {"kind": "Thing", "space": GRP}, 0); s1 = wk.for_each_nodes(SP.n[AID], {"kind": "Thing", "space": GRP}, 1)
check("for_each space: every match is visited over the slots, none twice",
      len(s0) == loading.LIMS["for_each_nodes"] and len(s1) == 51 and not set(s0) & set(s1)
      and set(s0) | set(s1) == {VA} | {u(7000 + i) for i in range(loading.LIMS["for_each_nodes"] + 50)}, (len(s0), len(s1)))
S.reads.find = st.find; S.get_node = st.get_node

T[0] = 1_800_000_000.0 + 7
wk.slots = {}; Q.clear(); wk.schedules()
slot = int(T[0] // 60)
check("schedules: one item per picked node, keyed by the slot and the node, carrying the node and on: each",
      [(k, i["node"], i["on"], dp) for k, i, dp in Q] == [("every/60/%d/%s" % (slot, n), n, "each", 1) for n in (WA, WE)] and all(i["slot"] == slot and i["at"] == slot * 60 for _, i, _ in Q), Q)
n0 = len(Q); wk.schedules()
check("schedules: the same slot again queues nothing", len(Q) == n0)
T[0] += 60; wk.schedules()
check("schedules: the next slot queues again", len(Q) == n0 * 2 and Q[-1][0].startswith("every/60/%d/" % (slot + 1)))
plain = auto({"every": 120}, [STEP]); PID = u(51); st.add(PID, plain, scope=False); wk.autos = {PID: st.n[PID]}; wk.slots = {}; Q.clear(); wk.schedules()
check("schedules: an every without for_each is one item for the slot, no node", len(Q) == 1 and Q[0][0] == "every/120/%d" % int(T[0] // 120) and "node" not in Q[0][1], Q)
wk.autos = {AID: st.n[AID]}

# ---- {new: uuid} and bind_new ----------------------------------------------------------------------------------------------------------
check("new: {new: uuid} and {new, name} fit as a value and as a create key", language_check.check_automation(auto({"every": 60}, [
      {"action": "create", "in": SCOPE, "key": {"new": "uuid"}, "body": {"kind": "Watch", "channel": {"new": "uuid", "name": "ch"}}}])) is None)
for name, v in (("an unknown type", {"new": "int"}), ("an extra key", {"new": "uuid", "x": 1}), ("a bad name", {"new": "uuid", "name": "a b"}), ("a bare new", {"new": 5})):
    check("new refused: %s" % name, language_check.check_automation(auto({"every": 60}, [{"action": "write_fact", "on": "record", "body": {"kind": "k", "v": v}}])) is not None)
NS = broker.NS
s1 = {"action": "request", "args": {"channel_id": {"new": "uuid"}, "other": {"new": "uuid"}, "same": {"new": "uuid", "name": "ch"}, "n": 5}}
b1 = values.bind_new(s1, NS, "item-1", 2); b1r = values.bind_new(s1, NS, "item-1", 2)
check("bind_new: a retry (the same item and step) gets the same ids", b1 == b1r and b1["args"]["n"] == 5, (b1, b1r))
check("bind_new: two places in one step get different ids", b1["args"]["channel_id"] != b1["args"]["other"])
check("bind_new: another item, or another step, gets other ids", values.bind_new(s1, NS, "item-2", 2)["args"]["channel_id"] != b1["args"]["channel_id"] and values.bind_new(s1, NS, "item-1", 3)["args"]["channel_id"] != b1["args"]["channel_id"])
check("bind_new: a name is one id across the steps of an item, and across items it differs",
      values.bind_new(s1, NS, "item-1", 2)["args"]["same"] == values.bind_new(s1, NS, "item-1", 9)["args"]["same"] != values.bind_new(s1, NS, "item-2", 2)["args"]["same"])
check("bind_new: every id is a uuid, and a step with none is returned as it is", all(forms.UUID.match(b1["args"][k]) for k in ("channel_id", "other", "same")) and values.bind_new(STEP, NS, "i", 0) == STEP)
check("bind_new: a dict that only looks like new (extra keys) is left alone", values.bind_new({"v": {"new": "uuid", "x": 1}}, NS, "i", 0) == {"v": {"new": "uuid", "x": 1}})
check("bind_new: it reaches into lists", all(forms.UUID.match(x) for x in values.bind_new({"l": [{"new": "uuid"}, {"new": "uuid"}]}, NS, "i", 0)["l"]) and
      len(set(values.bind_new({"l": [{"new": "uuid"}, {"new": "uuid"}]}, NS, "i", 0)["l"])) == 2)
check("bind_new: the same uuid5 on every call (no clock, no randomness)", values.bind_new({"v": {"new": "uuid"}}, NS, "i", 0) == values.bind_new({"v": {"new": "uuid"}}, NS, "i", 0))
# the step the worker runs binds first
WR = []; S.write = lambda caller, ops, pre=None, post=None: WR.append((caller, ops)) or [{"id": u(7)} for _ in ops]
cst = {"action": "write_fact", "on": "record", "body": {"kind": "k", "id": {"new": "uuid"}}}
for _ in range(2): wk.step(0, cst, {"run_as": ME, "node": u(1)}, {"run_as": ME}, "a1", "item-9", {"automation": "a1", "rev": 1, "item": "item-9", "depth": 1})
ids = [w[1][0]["body"]["id"] for w in WR]
check("a step run twice for one item writes the same id (a retry reuses it)", len(ids) == 2 and ids[0] == ids[1] and forms.UUID.match(ids[0]), ids)

# ---- values: {copy: node}, epoch_ms, answer.*, url -------------------------------------------------------------------------------------
check("copy node: the trigger node's id, missing without one", values.value({"copy": "node"}, {"node": u(3)}) == (True, u(3)) and values.value({"copy": "node"}, {}) == (False, None))
check("copy node: fits as a create key's copy and as a value", language_check.check_automation(auto({"on": "create", "kind": "W"}, [{"action": "create", "in": SCOPE, "key": {"copy": "node"}, "body": {"kind": "K", "w": {"copy": "node"}}}])) is None)
em = lambda x: values.value({"copy": "record.t", "as": "epoch_ms"}, {"record": {"t": x}})
check("epoch_ms: whole milliseconds become an RFC 3339 UTC time", em(1_800_000_000_000) == (True, "2027-01-15T08:00:00Z") and em("1800000000000") == (True, "2027-01-15T08:00:00Z"), em(1_800_000_000_000))
check("epoch_ms: truncated to the second", em(1_800_000_000_999) == (True, "2027-01-15T08:00:00Z"))
for name, x in (("zero", 0), ("negative", -5), ("beyond year 3000", 32503680000000), ("text", "soon"), ("a float with a fraction", 1.5), ("a bool", True), ("None", None), ("a list", [1])):
    check("epoch_ms: %s is absent, never a guess" % name, em(x) == (False, None), em(x))
check("epoch_ms: a missing path is absent", values.value({"copy": "record.nope", "as": "epoch_ms"}, {"record": {}}) == (False, None))
check("epoch_ms: fits as a value, an unknown converter name is refused", language_check.check_automation(auto({"on": "create", "kind": "W"}, [{"action": "set_field", "on": "record", "field": "f", "value": {"copy": "record.t", "as": "epoch_ms"}}])) is None
      and language_check.check_automation(auto({"on": "create", "kind": "W"}, [{"action": "set_field", "on": "record", "field": "f", "value": {"copy": "record.t", "as": "ms"}}])) is not None)
check("answer.*: a path a step may copy from (after a request step), and it reads the kept answer",
      language_check.check_automation(auto({"on": "create", "kind": "W"}, [{"action": "set_field", "on": "record", "field": "f", "value": {"copy": "answer.nextSyncToken"}}])) is None
      and values.value({"copy": "answer.nextSyncToken"}, {"answer": {"nextSyncToken": "S2"}}) == (True, "S2") and values.value({"copy": "answer.nextSyncToken"}, {}) == (False, None))
cv = lambda x: convert.convert("url", x)
check("url: the first https link in a text", cv("Join: https://meet.google.com/abc-defg-hij now") == (True, "https://meet.google.com/abc-defg-hij"))
check("url: closing punctuation is not part of it", cv("(see https://zoom.us/j/123456789?pwd=a.)") == (True, "https://zoom.us/j/123456789?pwd=a") and cv("go to https://x.example/a, then") == (True, "https://x.example/a"))
check("url: the first of two", cv("https://a.example/1 and https://b.example/2") == (True, "https://a.example/1"))
check("url: http, a bare host and no link are absent", cv("http://a.example/x") == (False, None) and cv("meet.google.com/abc") == (False, None) and cv("no link here") == (False, None) and cv("") == (False, None))
check("url: a value that is not text is absent", cv(None) == (False, None) and cv(5) == (False, None) and cv(["https://a.example"]) == (False, None))
check("url: stops at whitespace and angle brackets and quotes", cv('<a href="https://a.example/x">') == (True, "https://a.example/x") and cv("https://a.example/x\nmore") == (True, "https://a.example/x"))
check("url: a link of at most 253 host characters and a bounded path; a longer path is cut at 1000", len(cv("https://a.example/" + "p" * 2000)[1]) == len("https://a.example/") + 1000)
m_url = {"kind": "Mapping", "each": "items[*]", "key": "id", "node": {"in": SCOPE, "kind": "E", "match": "eid"}, "fields": {"eid": "id", "u": "description"}, "as": {"u": "url"}}
check("url: fits as a mapping converter, and maps the first link out of a text field", language_check.check_mapping(m_url) is None
      and language_mapping.apply_mapping(m_url, {"items": [{"id": "e1", "description": "call https://zoom.us/j/9 ok"}, {"id": "e2", "description": "nothing"}]}, 500)[1][0][1] == {"eid": "e1", "u": "https://zoom.us/j/9"}
      and language_mapping.apply_mapping(m_url, {"items": [{"id": "e2", "description": "nothing"}]}, 500)[1][0][2] == ["u"])

# ---- require ------------------------------------------------------------------------------------------------------------------------
REQ = {"action": "require", "on": {"copy": "record.watch"}, "field": "state", "value": "active"}
check("require: fits with a literal value (string, bool, number, null)", all(language_check.check_automation(auto({"every": 60, "for_each": {"kind": "W"}}, [dict(REQ, value=v)])) is None for v in ("active", True, 3, None)))
for name, bad in (("a copied value", dict(REQ, value={"copy": "record.x"})), ("a new value", dict(REQ, value={"new": "uuid"})), ("an object value", dict(REQ, value={"a": 1})), ("a list", dict(REQ, value=[1])),
                  ("no value", {k: v for k, v in REQ.items() if k != "value"}), ("no field", {k: v for k, v in REQ.items() if k != "field"}), ("no on", {k: v for k, v in REQ.items() if k != "on"}),
                  ("an extra key", dict(REQ, extra=1)), ("a field that is no name", dict(REQ, field="a.b"))):
    check("require refused: %s" % name, language_check.check_automation(auto({"every": 60, "for_each": {"kind": "W"}}, [bad])) is not None)
TGT, st2 = u(60), Store()
st2.add(TGT, {"kind": "Watch", "state": "active", "bots_join": True}); S.get_node = st2.get_node
WR.clear(); ctx = {"run_as": ME, "record": {"watch": TGT}}
def req_step(step):
    try: wk.step(0, step, ctx, {"run_as": ME}, "a1", "i1", {"automation": "a1", "rev": 1, "item": "i1", "depth": 1}); return None
    except outcomes.Refused as e: return str(e)
check("require: the field holds the literal -> the run goes on, nothing is written", req_step(REQ) is None and WR == [], WR)
check("require: a bool and a number are compared exactly (True is not 'true')", req_step(dict(REQ, field="bots_join", value=True)) is None and req_step(dict(REQ, field="bots_join", value="true")) is not None)
r = req_step(dict(REQ, value="paused"))
check("require: another value -> Refused, the run stops here, nothing is written", r and "state is not" in r and WR == [], (r, WR))
check("require: a missing field is a refusal, not a pass for a literal null", req_step(dict(REQ, field="nope", value="x")) is not None)
st2.hidden.add(TGT)
check("require: a node run_as may not see -> Refused, nothing written", (req_step(REQ) or "").startswith("run_as may not see") and WR == [])
check("require: no node named (a copy that holds no id) -> Refused", req_step(REQ) is not None and outcomes.reason_word(req_step(dict(REQ, on={"copy": "record.nope"})) or "", "refused") is not None)
S.get_node = st.get_node

# ---- a per_person mapping with carry ----------------------------------------------------------------------------------------------------
MP = {"kind": "Mapping", "each": "items[*]", "key": "id", "per_person": True, "carry": ["resource"], "node": {"in": SCOPE, "kind": "EventRow", "match": "event_id"},
      "fields": {"event_id": "id", "title": "summary"}}
check("per_person+carry: fits", language_check.check_mapping(MP) is None, language_check.check_mapping(MP))
for name, m in (("per_person false", dict(MP, per_person=False)), ("per_person a string", dict(MP, per_person="yes")),
                ("a field named person", dict(MP, fields={"event_id": "id", "person": "who"})), ("a field named on", dict(MP, fields={"event_id": "id", "on": "x"})),
                ("carry without per_person", {k: v for k, v in dict(MP, carry=["resource"]).items() if k != "per_person"}), ("carry empty", dict(MP, carry=[])),
                ("carry not a list", dict(MP, carry="resource")), ("carry of five", dict(MP, carry=["a", "b", "c", "d", "e"])), ("carry twice", dict(MP, carry=["r", "r"])),
                ("carry naming a mapped field", dict(MP, carry=["title"])), ("carry naming person", dict(MP, carry=["person"])), ("carry naming on", dict(MP, carry=["on"])),
                ("carry naming a reserved word", dict(MP, carry=["kind"])), ("carry a bad name", dict(MP, carry=["a b"]))):
    check("per_person refused: %s" % name, language_check.check_mapping(m) is not None)
check("per_person: four carried names fit", language_check.check_mapping(dict(MP, carry=["a", "b", "c", "d"])) is None)

wk.newest = lambda *a, **k: None
BROKER = []
def broker_call(req):
    BROKER.append(req)
    return {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": {"items": [{"id": "e1", "summary": "Sync"}, {"id": "e2", "summary": "Plan"}]}}
broker.broker_call = broker_call
wk.check_grant = lambda *a: "u72"   # the Grant read again before each send is worker_grant_test's; here a piece's mapping only
def piece(mapping, person=PERSON, args=None, cause=None):
    WR.clear(); BROKER.clear()
    stp = {"action": "request", "connection": "google-calendar", "call": "calendar.events"}
    return wk.piece(stp, {"run_as": ME}, "a1", ME, u(70), mapping, MID, u(71), args or {"resource": "primary", "maxResults": 5}, person, (u(72) if person else None), cause or {"automation": u(73), "rev": 1, "item": u(74), "depth": 1}, u(74))   # the item the answer goes on
def rows():   # (node key, body, fact body, fact source) per mapped row
    out = []
    for caller, ops in WR:
        if ops[0].get("op") == "node": out.append([ops[0]["key"], ops[0]["body"], None, None])
        elif ops[0].get("op") == "fact" and ops[0]["body"].get("kind") == "mapped": out[-1][2:] = [ops[0]["body"], ops[0]["source"]]
    return out
piece(MP)
rs = rows()
check("per_person: the node key holds the person, so two people's rows of one event are two nodes", [r[0] for r in rs] == ["google-calendar:event_id:%s:e1" % PERSON, "google-calendar:event_id:%s:e2" % PERSON], rs)
check("per_person: the mapped fact carries the answer's fields plus the worker's own person, on and carried args", rs[0][2]["fields"] == {"event_id": "e1", "title": "Sync", "person": PERSON, "on": u(70), "resource": "primary"}, rs[0][2])
check("per_person: the fact is the worker's own write as run_as, under the connection's source", rs[0][3] == "broker:google-calendar" and all(c == ME for c, _ in WR if _ and _[0].get("op") in ("node", "fact") and _[0].get("body", {}).get("kind") in ("EventRow", "mapped")))
piece(MP, args={"resource": ["a", "b"], "maxResults": 5}); rs = rows()
check("per_person: a carried argument that is not a scalar is not copied", "resource" not in rs[0][2]["fields"], rs[0][2])
piece(dict(MP, carry=["resource", "missing"]), args={"resource": 7}); rs = rows()
check("per_person: a carried number is kept as it is, a missing one is left out", rs[0][2]["fields"]["resource"] == 7 and "missing" not in rs[0][2]["fields"], rs[0][2])
r = None
try: piece(MP, person=None)
except outcomes.Refused as e: r = str(e)
check("per_person: a request made as nobody is refused and writes no row", r == "a per_person mapping takes only a request made as a person" and rows() == [], (r, rows()))
try: piece(MP, person="not-a-uuid")
except outcomes.Refused as e: r = str(e)
except Exception as e: r = type(e).__name__
check("per_person: a person that is no uuid is refused", r and ("per_person" in r or "request" in r), r)
mp_plain = {k: v for k, v in MP.items() if k not in ("per_person", "carry")}
piece(mp_plain); rs = rows()
check("not per_person: the key has no person and the fact carries only the mapped fields", rs[0][0] == "google-calendar:event_id:e1" and rs[0][2]["fields"] == {"event_id": "e1", "title": "Sync"}, rs)

# ---- a poll that brings nothing new writes no fact ----
class Kept:   # the nodes a poll finds again, each with its facts newest first, as get_node gives them
    def __init__(s): s.facts = {}; s.n = 0
    def write(s, caller, ops, *a, **k):
        o = ops[0]
        if o.get("op") == "node": s.old = o["key"] in s.facts; s.facts.setdefault(o["key"], [])
        elif o.get("op") == "fact" and o["body"].get("kind") == "mapped": s.n += 1; s.facts[o["node"]].insert(0, {"id": s.n, "body": o["body"], "source": o["source"]})
        return [{"id": o["key"], "existing": s.old}] if o.get("op") == "node" else [{"id": s.n}]
kept, was_act, was_read = Kept(), runs_steps.act, records_nodes.node_or_none
def poll(value, mapping=mp_plain, mid=MID, conn="google-calendar"):
    before, f = kept.n, {}; wk.write_mapping({"run_as": ME}, ME, mapping, mid, str(uuid.uuid4()), conn, {"items": [{"id": "e1", "summary": value}]}, f, {}, u(74))
    return kept.n - before, f["written"], f.get("status")
runs_steps.act = kept.write; records_nodes.node_or_none = lambda me, nid, kinds=None: {"facts": kept.facts[nid]}
try:
    check("repeat: the first poll writes its fact", poll("Sync")[:2] == (1, 1), kept.facts)
    check("repeat: a poll with the same values writes no fact and says written 0", [poll("Sync")[:2] for _ in range(5)] == [(0, 0)] * 5, kept.n)
    check("repeat: a changed value is written", poll("Plan")[:2] == (1, 1))
    check("repeat: a value that comes back is a change, and is written", poll("Sync")[:2] == (1, 1))
    check("repeat: true is not 1", poll(1)[0] == 1 and poll(True)[0] == 1 and poll(True)[0] == 0)
    check("repeat: another mapping's fact stands for itself", poll(True, mid=u(75))[0] == 1 and poll(True, mid=u(75))[0] == 0)
    check("repeat: another connection's fact is no answer for this one", poll(True)[0] == 0 and len(kept.facts) == 1)
finally: runs_steps.act, records_nodes.node_or_none = was_act, was_read
ans = piece(MP)
check("a piece returns the answer (what answer.* copies from)", ans == {"items": [{"id": "e1", "summary": "Sync"}, {"id": "e2", "summary": "Plan"}]})

# ---- rule 23: the mapped Person ----------------------------------------------------------------------------------------------------------
ACC = {"account": "meetings", "of": {"copy": "fact.fields.person"}, "grant": "google-calendar"}
CREATE = {"action": "create", "in": ACC, "key": "m:1", "body": {"kind": "Meeting"}}
MAPPED = {"on": "fact", "kind": "EventRow", "fact_kind": "mapped"}; HOOK = {"on": "fact", "kind": "Connection", "fact_kind": "hook"}
def load(trigger, steps, **kw): return language_check.check_automation(auto(trigger, steps, **kw))
check("rule 23 load: a create in an account named by fact.fields.person fits a mapped-fact trigger", load(MAPPED, [CREATE]) is None, load(MAPPED, [CREATE]))
check("rule 23 load: it fits the broker's hook trigger as before (a copy of any path)", load(HOOK, [dict(CREATE, **{"in": dict(ACC, of={"copy": "fact.body.person"})})]) is None)
check("rule 23 load: another copied path under a mapped trigger is refused (only fact.fields.person)", load(MAPPED, [dict(CREATE, **{"in": dict(ACC, of={"copy": "fact.fields.other"})})]) is not None
      and load(MAPPED, [dict(CREATE, **{"in": dict(ACC, of={"copy": "fact.body.person"})})]) is not None)
check("rule 23 load: a mix of the mapped path and another copy is refused", load(MAPPED, [CREATE, dict(CREATE, key="m:2", **{"in": dict(ACC, of={"copy": "record.person"})})]) is not None)
check("rule 23 load: fact.fields.person under a create or change trigger, or a schedule, is refused",
      load({"on": "create", "kind": "EventRow"}, [CREATE]) is not None and load({"on": "change", "kind": "EventRow"}, [CREATE]) is not None and load({"every": 60}, [CREATE]) is not None)
check("rule 23 load: a mapped trigger on another fact_kind (answer) is refused", load({"on": "fact", "kind": "EventRow", "fact_kind": "answer"}, [CREATE]) is not None)
check("rule 23 load: the same holds in on_fail", load(MAPPED, [STEP], on_fail=[CREATE]) is None and load({"on": "create", "kind": "EventRow"}, [STEP], on_fail=[CREATE]) is not None)
check("copied_of(only): exactly that path", language_steps.copied_of(auto(MAPPED, [CREATE]), language_steps.MAPPED_PERSON) and not language_steps.copied_of(auto(MAPPED, [STEP]), language_steps.MAPPED_PERSON) and language_steps.copied_of(auto(MAPPED, [CREATE])))

PM = {"kind": "Mapping", "name": "x", "each": "items[*]", "key": "id", "per_person": True, "node": {"in": SCOPE, "kind": "EventRow", "match": "event_id"}, "fields": {"event_id": "id"}}
NMAP = {"kind": "Mapping", "name": "y", "each": "items[*]", "key": "id", "node": {"in": SCOPE, "kind": "EventRow", "match": "event_id"}, "fields": {"event_id": "id"}}
def run_check(ctx_over=None, mapping=PM, mby=OP, fact_over=None, fact_by=ME):
    st3 = Store(); st3.add(MID, mapping, by=mby, scope=False); S.get_node = st3.get_node
    fact = {"kind": "mapped", "mapping": MID, "fields": {"person": PERSON, "event_id": "e1"}}; fact.update(fact_over or {})
    ctx = {"run_as": ME, "fact": fact, "fact_by": fact_by, "fact_source": "broker:google-calendar"}; ctx.update(ctx_over or {})   # a mapped fact is the broker's
    try: out = wk.account_in(ACC, ctx, ME); return out
    except outcomes.Refused as e: return str(e)
    finally: S.get_node = st.get_node
check("rule 23 run: a mapped fact under any source but the broker's names no Person", "per_person mapping of run_as wrote" in str(run_check({"fact_source": "mcp"})), run_check({"fact_source": "mcp"}))
r = run_check()
check("rule 23 run: a mapped fact of run_as's own per_person mapping names the Person; the Collection is at that Person's group's key space",
      isinstance(r, tuple) and r[0] == keys.space_key_id(keys.key_id(PERSON, declared_accounts.ACCOUNT_GROUP + PERSON), "meetings") and callable(r[1]), r)
REFUSAL = "account target: the Person is not one a per_person mapping of run_as wrote"
for name, kw in (("the fact was not written by run_as", dict(fact_by=OTHER)), ("the fact was written by nobody known", dict(fact_by=None)), ("the fact is no mapped fact", dict(fact_over={"kind": "hook"})),
                 ("the mapping is not per_person", dict(mapping=NMAP)), ("the mapping was not written by the operator", dict(mby=OTHER)),
                 ("the mapping no longer fits mapping.v1", dict(mapping=dict(PM, key="not a path!"))), ("the fact names no mapping", dict(fact_over={"mapping": None})),
                 ("the fact names a mapping that is no id", dict(fact_over={"mapping": "../x"})), ("the mapping is not readable", dict(fact_over={"mapping": u(99)}))):
    check("rule 23 run refused: %s" % name, run_check(**kw) == REFUSAL, run_check(**kw))
check("rule 23 run: a mapped fact with no Person in it is refused after the checks pass", run_check(fact_over={"fields": {"event_id": "e1"}}) == "account target: no Person to file for"
      and run_check(fact_over={"fields": {"person": "nope"}}) == "account target: no Person to file for")
check("rule 23 run: the hook path is untouched: a copy of the hook fact's Person still works without a mapping",
      isinstance(wk.account_in(dict(ACC, of={"copy": "fact.body.person"}), {"run_as": ME, "fact": {"body": {"person": PERSON}}}, ME), tuple))

# ---- trigger_fact returns who wrote the fact ------------------------------------------------------------------------------------------
FN = u(80); st4 = Store(); st4.n[FN] = {"id": FN, "body": "{}", "rev": 1, "by": OP, "facts": [{"id": 1050, "by": OTHER, "source": "worker", "body": {"kind": "mapped"}}]}
S.get_node = lambda caller, nid, q=None: dict(st4.n[nid], facts=[f for f in st4.n[nid]["facts"] if f["id"] < int(q["facts_before"][0])][-1:]) if nid in st4.n else (_ for _ in ()).throw(Fail(404, ""))
check("trigger_fact: the body and who wrote it", wk.trigger_fact(ME, FN, 1050) == ({"kind": "mapped"}, OTHER), wk.trigger_fact(ME, FN, 1050))
check("trigger_fact: nothing found is (None, None), never a bare None", wk.trigger_fact(ME, FN, 9999) == (None, None) and wk.trigger_fact(ME, u(81), 1050) == (None, None)
      and wk.trigger_fact(ME, FN, 0) == (None, None) and wk.trigger_fact(ME, FN, "x") == (None, None))
S.get_node = st.get_node

for folder in ("runs", "language"): library(folder, "time", real_time)
# a core 503 while a mapping writes its rows: one item is tried again, at most RETRY_503 times; anything else stops as before
real_write = S.write
def flaky(n, status=503):
    left = [n]
    def w(caller, ops, pre=None, post=None):
        if ops and ops[0].get("op") == "node" and left[0] > 0: left[0] -= 1; raise Fail(status, "busy, retry")
        return real_write(caller, ops, pre, post)
    return w
S.write = flaky(2); piece(MP); rs = rows()
check("503: two busy answers on one row are tried again and every row is written", [r[0] for r in rs] == ["google-calendar:event_id:%s:e1" % PERSON, "google-calendar:event_id:%s:e2" % PERSON] and all(r[2] for r in rs), rs)
S.write = flaky(loading.LIMS["busy_retries"] + 1); r = None
try: piece(MP)
except outcomes.Failed as e: r = str(e)
check("503: past RETRY_503 the mapping stops as before, naming the 503", r is not None and "the core answered 503" in r, r)
keep = loading.LIMS["busy_retries_piece"]; loading.LIMS["busy_retries_piece"] = 1; S.write = flaky(2); r = None
try: piece(MP)
except outcomes.Failed as e: r = str(e)
check("503: at most RETRY_503_PIECE retries in one piece", r is not None and "the core answered 503" in r, r)
loading.LIMS["busy_retries_piece"] = keep
S.write = flaky(1, status=403); r = None
try: piece(MP)
except outcomes.Failed as e: r = str(e)
check("503 only: a 403 is not tried again", r is not None and "the core answered 403" in r, r)
# a row key past 200 characters (an Outlook-made event id of 181 characters; the core refused the 243-character key, 400,
# and the page stopped after 37 of 52 items): the key becomes a fixed digest, found again by the next read; a 400 on one item is named
# and the rest of the page is written
def keyed(status=400):
    def w(caller, ops, pre=None, post=None):
        if ops and ops[0].get("op") == "node" and len(ops[0]["key"]) > 200: raise Fail(status, "a key is 1 to 200 characters")
        if ops and ops[0].get("op") == "node" and ops[0]["body"].get("event_id") == "bad": raise Fail(status, "a field the type refuses")
        return real_write(caller, ops, pre, post)
    return w
LONG = "_" + "x7" * 90                                       # 181 characters, as the Outlook-made id
def broker_long(req):
    BROKER.append(req)
    return {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": {"items": [{"id": "e1", "summary": "Sync"}, {"id": LONG, "summary": "Teams"}, {"id": "e3", "summary": "After"}]}}
broker.broker_call = broker_long; S.write = keyed()
piece(MP); rs = rows(); k1 = [r[0] for r in rs]
check("a 181-character event id: every row is written; the long one under a key of at most 200 characters, its body holding the full id",
      len(rs) == 3 and all(len(k) <= 200 for k in k1) and rs[1][1]["event_id"] == LONG and rs[1][2]["fields"]["event_id"] == LONG
      and k1[1] == "google-calendar:event_id:%s:h:%s" % (PERSON, __import__("hashlib").sha256(("google-calendar:event_id:%s:%s" % (PERSON, LONG)).encode()).hexdigest()[:32]), rs)
check("a short key is unchanged (rows written before keep their nodes)", k1[0] == "google-calendar:event_id:%s:e1" % PERSON and k1[2] == "google-calendar:event_id:%s:e3" % PERSON, k1)
piece(MP); k2 = [r[0] for r in rows()]
check("the next read finds the same keys (the digest is fixed)", k2 == k1, (k1, k2))
check("mapped_key: the person stays out of a not-per_person key, and the digest form keeps the head", step_values.mapped_key("c", "m", None, "y" * 300).startswith("c:m:h:") and len(step_values.mapped_key("c", "m", None, "y" * 300)) == len("c:m:h:") + 32)
def broker_bad(req):
    BROKER.append(req)
    return {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": {"items": [{"id": "e1", "summary": "Sync"}, {"id": "bad", "summary": "x"}, {"id": "e3", "summary": "After"}]}}
broker.broker_call = broker_bad
piece(MP); rs = rows()
check("a 400 on one item: the items after it are written", [r[1]["event_id"] for r in rs] == ["e1", "e3"] and all(r[2] for r in rs), rs)
ansf = [ops[0]["body"] for c, ops in WR if ops and ops[0].get("op") == "fact" and ops[0]["body"].get("kind") == "answer" and ops[0]["node"] == u(74)]   # on the item piece() passes
check("...and the answer fact counts it in its reason and names nothing of it, within its sealed keys (status ok, written 2)",
      ansf and ansf[-1]["status"] == "ok" and ansf[-1]["written"] == 2 and ansf[-1].get("reason", "") == "the core refused 1 of 3 items (400)"
      , ansf[-1:] )
context.LOCAL.run_as, context.LOCAL.applied = ME, 5; piece(MP); context.LOCAL.run_as = None   # the run fact's wrote (a run already at 5)
ansf = [ops[0]["body"] for c, ops in WR if ops and ops[0].get("op") == "fact" and ops[0]["body"].get("kind") == "answer"]
check("wrote: a piece adds what its answer fact says it wrote (its mapped facts, not their nodes and links), so the two agree",
      ansf and ansf[-1]["written"] == 2 and context.LOCAL.applied == 5 + 2, (ansf[-1:], context.LOCAL.applied))
def broker_allbad(req):
    BROKER.append(req)
    return {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": {"items": [{"id": "bad", "summary": "x"}]}}
broker.broker_call = broker_allbad; r = None
try: piece(MP)
except outcomes.Failed as e: r = str(e)
# a refused item is counted and named by nothing of its own: no key, no value, no text of the record (438a1bab)
check("every item refused (400): the piece fails, saying how many the core refused and nothing of them (never a quiet success)",
      r == "mapping: the core refused all 1 items (400)", r)
broker.broker_call = broker_call; S.write = real_write
# ---- again(): items refused for the rights reason are queued once more after a declared pass ----------
check("again: the reason it re-queues is rule 23's one fixed word", outcomes.RIGHTS_WORD == "account refused" and ("account target:", outcomes.RIGHTS_WORD) in outcomes.REASONS, outcomes.RIGHTS_WORD)
GA, GB = u(7001), u(7002)
def item(nid, aid, trig, node, ev, depth=1): st.add(nid, {"kind": "Work", "automation": aid, "trigger": trig, "input": {"node": node, "event": ev, "on": "fact"}, "depth": depth}, scope=False)
def run(it, state="refused", reason="account refused"): return {"body": {"kind": "run", "state": state, "reason": reason, "item": it}}
st.add(GA, auto({"on": "fact", "kind": "EventRow", "fact_kind": "mapped"}, []), scope=False)
st.add(GB, auto({"on": "fact", "kind": "EventRow", "fact_kind": "mapped"}, []), scope=False)
I = {i: u(7100 + i) for i in range(1, 12)}
item(I[1], GA, "fact/11", "n1", 11, 2)                    # refused for rights: queued once more, its own input and depth
item(I[2], GA, "fact/12", "n2", 12)                       # refused for another reason: left
item(I[3], GA, "fact/13", "n3", 13)                       # done: left
item(I[4], GB, "fact/14", "n4", 14)                       # its run fact sits on GA but the item names GB: left
item(I[5], GA, "fact/15/again-1-1", "n5", 15)             # itself an again item: never again (no loop)
item(I[6], GA, "fact/20", "n6", 20); item(I[7], GA, "fact/21", "n6", 21)   # refused, then a newer event of the node ran: stale, left
item(I[8], GA, "fact/30", "n7", 30); item(I[9], GA, "fact/31", "n7", 31)   # refused twice: only the newest input is queued
item(I[10], GB, "fact/40", "n8", 40)                      # GB's own refused item: queued
st.n[GA]["facts"] = [run(I[9]), run(I[1]), run(I[1]), run(I[2], reason="hop refused"), run(I[3], state="done", reason=None), run(I[4]), run(I[5]),
                     run(I[7], state="done", reason=None), run(I[6]), run(I[8]), run(u(7199))]
item(I[11], GA, "fact/50", "n9", 50)                      # refused, then the node got a newer mapped fact no GA run answered: left
st.add("n9", {"kind": "EventRow"}, scope=False); st.n["n9"]["facts"] = [{"id": 51, "body": {"kind": "mapped"}}, {"id": 50, "body": {"kind": "mapped"}}]
st.add("n1", {"kind": "EventRow"}, scope=False); st.n["n1"]["facts"] = [{"id": 11, "body": {"kind": "mapped"}}]
st.n[GA]["facts"].append(run(I[11]))
st.n[GB]["facts"] = [run(I[10])]
# runs live in the runs' own table (decision 9): an automation's newest runs, as rows.newest_of answers, are the run facts above
from core.api.runs import rows as _rows
_rows.newest_of = lambda wid, a, lim=50: [{"id": "", "body": {}, "said": f["body"]} for f in st.n[a]["facts"] if f["body"].get("kind") == "run"][:lim]
_rows.newer = lambda op, node, ev, kinds=None: any(f.get("id", 0) > ev and (not kinds or f["body"].get("kind") in kinds) for f in (st.n.get(node) or {}).get("facts", []))
wa = worker.Worker(OP); wa.autos = {GA: dict(st.n[GA], id=GA), GB: dict(st.n[GB], id=GB)}; wa.vals = {}
QA = []; wa.enqueue = lambda a, key, inp, depth, chain=None: QA.append((a["id"], key, inp, depth))
n1 = wa.again(outcomes.RIGHTS_WORD); g1 = sorted(QA, key=lambda x: x[1])
check("again: per trigger node only its newest event, and only when that run was refused for the word (dup, other reasons, done, foreign, again and stale left)",
      n1 == 3 and [(a_, k.rsplit("/again-", 1)[0], i["event"], d) for a_, k, i, d in g1] == [(GA, "fact/11", 11, 2), (GA, "fact/31", 31, 1), (GB, "fact/40", 40, 1)], g1)
check("again: the new key is the trigger plus /again-<generation>", all("/again-" in k for _, k, _, _ in g1), g1)
QA.clear(); n2 = wa.again(outcomes.RIGHTS_WORD)
check("again: a second pass queues under new keys (a new generation), never a key used before",
      n2 == 3 and not ({k for _, k, _, _ in QA} & {k for _, k, _, _ in g1}), (g1, QA))
QA.clear()
check("again: another reason word queues only its own", wa.again("hop refused") == 1 and [(a_, k.rsplit("/again-", 1)[0]) for a_, k, _, _ in QA] == [(GA, "fact/12")], QA)
print("worker calendar: %d passed, %d failed" % (OK[0], len(BAD)))
for b in BAD: print("  BAD", b)
sys.exit(1 if BAD else 0)
