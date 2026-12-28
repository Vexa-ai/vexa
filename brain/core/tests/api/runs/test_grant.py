"""Automation.v1 rule 24 (the grant step) run for real in the worker against stand-ins: get_node answers
who sees, may change and last wrote each node; act records what the step would write. Each run-time refusal, and the one write
it may make: `see`, from the account group at the Person's own key, on one node run_as wrote, with no until.

  python3 core/tests/api/runs/test_grant.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker
from core.api.connections import grants
from core.api.language import check as language_check
from core.api.records import keys
from core.api.limits import limits
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import step_kinds
from core.api.runs import worker
from core.tests.api.stand_in import stand_in, library
import copy, json, os, sys, types

ROOT = BRAIN

OP = "99999999-0000-4000-8000-00000000000a"; ME = "11111111-1111-4111-8111-111111111111"; OUT = "88888888-8888-4888-8888-888888888888"
PERSON = "66666666-6666-4666-8666-666666666666"; OTHER = "99999999-9999-4999-8999-999999999999"
SPACE = "44444444-4444-4444-8444-444444444444"; ALL = "00000000-0000-0000-0000-000000000001"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:500]))


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


NODES = {}                     # id -> {body, by, can_change, grants, seen_by}
def get_node(caller, nid, q=None):
    n = NODES.get(nid)
    if not n or caller not in n["seen_by"]: raise Fail(404)
    return dict({"id": nid, "rev": 1, "body": n["body"], "by": n["by"], "can_change": caller in n.get("changers", ()), "grants": n.get("grants", []),
                 "facts": n.get("facts", [])}, **{k: n[k] for k in ("at", "ended") if k in n})   # at, ended: a Grant node's (requests below)


S = types.SimpleNamespace(get_node=get_node, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP, ALL=ALL, erased=lambda p: False, stopped=lambda p: False,
                          AGENT=types.SimpleNamespace(v=None), psycopg=types.SimpleNamespace(Error=Exception))
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
stand_in(S)
WRITES = []
TX = {}                        # the target as the write's own transaction sees it: id -> {body, by, changers}
PRES = []
class Cur:
    """the write's transaction: set_config, then the target row FOR UPDATE under core_may_change"""
    def __init__(s): s.who = None; s.r = None
    def execute(s, sql, p=()):
        if "core_act(" in sql or "'core.caller'" in sql: s.who = json.loads(p[0])["caller"] if "core_act(" in sql else p[0]; s.r = None
        elif "FOR UPDATE" in sql and "core_may_change" in sql:
            n = TX.get(p[0], NODES.get(p[0])); s.r = (n["body"], n["by"]) if n and s.who in n.get("changers", ()) else None
        else: raise AssertionError("unexpected SQL in the grant's transaction: " + sql)
        return s
    def fetchone(s): return s.r
def _act(caller, ops, cause=None, pre=None):
    if pre: PRES.append(caller); pre(Cur())
    WRITES.append((caller, ops))
step_kinds.act = _act
w = object.__new__(worker.Worker); w.op = OP

GROUP = keys.key_id(PERSON, "account-group:" + PERSON)
TGT = {"key": {"copy": "fact.body.account"}, "space": SPACE, "prefix": "account"}
NID = keys.space_key_id(SPACE, "account:42")
STEP = {"action": "grant", "on": TGT, "to": {"account_group": {"copy": "fact.body.person"}}, "kind": "see"}
HOOK = {"trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"}}
FACT = {"connection": "vexa-meetings", "event_id": "connect:x", "body": {"event_type": "grant.connected", "person": PERSON, "account": "42"}}


def world(target=None, group=None, tx=None):
    NODES.clear(); WRITES.clear(); TX.clear(); PRES.clear()
    NODES[NID] = dict({"body": json.dumps({"kind": "BillingAccount"}), "by": ME, "seen_by": {ME, OP}, "changers": {ME}, "grants": []}, **(target or {}))
    if group is not False:
        NODES[GROUP] = dict({"body": json.dumps({"kind": "Group"}), "by": PERSON, "seen_by": {OP, PERSON}}, **(group or {}))
    if tx is not None: TX[NID] = dict(NODES[NID], **tx)


def run(step=None, ab=None, fact=FACT, extra=None, **kw):
    world(**kw)
    ctx = dict({"fact": copy.deepcopy(fact) if fact is not None else None, "run_as": ME}, **(extra or {}))
    try: w.grant(step or STEP, ctx, ab or HOOK, ME, None); return "done"
    except outcomes.Refused as e: return "refused: %s" % e


# the one write
r = run()
check("ok: one write, as run_as: see from the Person's account group on the target, no until", r == "done" and WRITES == [(ME, [{"op": "link", "src": GROUP, "dst": NID, "kind": "see"}])], (r, WRITES))
r = run(target={"grants": [{"holder": GROUP, "kind": "see", "until": None}]})
check("a live see the group holds already: done, nothing written", r == "done" and WRITES == [], (r, WRITES))
r = run(target={"grants": [{"holder": GROUP, "kind": "see", "until": "2027-01-01T00:00:00Z"}]})
check("until: a see that ends is not taken as held; the step writes a see with no until", r == "done" and len(WRITES) == 1 and "until" not in WRITES[0][1][0], (r, WRITES))
r = run(target={"grants": [{"holder": OTHER, "kind": "see", "until": None}]})
check("another holder's see does not count as the group's", r == "done" and len(WRITES) == 1, (r, WRITES))

check("ok: the target's checks ran in the write's own transaction, as run_as", run() == "done" and PRES == [ME], PRES)

# the target's kind, and the checks in the write's own transaction
def refused(name, r, word):
    check(name, isinstance(r, str) and r.startswith("refused: grant:") and word in r and WRITES == [], (r, WRITES))
f = copy.deepcopy(FACT); del f["body"]["person"]
refused("wrong Person: the fact names none", run(fact=f), "no Person")
f = copy.deepcopy(FACT); f["body"]["person"] = "not-a-uuid"
refused("wrong Person: not a node id", run(fact=f), "no Person")
f = copy.deepcopy(FACT); f["body"]["person"] = OTHER
refused("wrong Person: one with no account group at its own key", run(fact=f), "no account group")
refused("wrong Person: the node at account-group:<person> is not a Group", run(group={"body": json.dumps({"kind": "Note"})}), "no account group")
refused("wrong Person: the account group is missing", run(group=False), "no account group")

# wrong target
for k in ("Collection", "Group"):
    refused("the target is a %s run_as wrote: refused" % k, run(target={"body": json.dumps({"kind": k})}), "Collection or a Group")
refused("a revision by another writer between the read and the write: refused in the write's transaction", run(tx={"by": OUT}), "another than run_as")
refused("the target became a Collection before the write: refused in the write's transaction", run(tx={"body": json.dumps({"kind": "Collection"})}), "Collection or a Group")
refused("run_as lost change before the write: refused in the write's transaction", run(tx={"changers": set()}), "may not change")
refused("wrong target: run_as may not see it", run(target={"seen_by": {OP}}), "may not see")
refused("wrong target: run_as sees it but may not change it", run(target={"changers": set()}), "may not change")
NODES.clear()
st = dict(STEP, on={"key": {"copy": "fact.body.account"}, "space": SPACE, "prefix": "elsewhere"})
refused("wrong target: no node at the key", run(step=st), "may not see")

# writer not run_as
for who, wr in (("the operator", OP), ("the Person", PERSON), ("another automation", OUT)):
    refused("writer not run_as: the target last written by %s" % who, run(target={"by": wr}), "another than run_as")

# a non-hook trigger
for label, ab in (("a create trigger", {"trigger": {"on": "create", "kind": "Meeting"}}), ("a change trigger", {"trigger": {"on": "change", "kind": "Card"}}),
                  ("a fact trigger that is not hook", {"trigger": {"on": "fact", "kind": "Connection", "fact_kind": "note"}}), ("a schedule", {"trigger": {"every": 3600}})):
    refused("non-hook trigger at run time: %s" % label, run(ab=ab), "hook fact")
refused("a hook trigger with no fact in hand", run(fact=None), "hook fact")

# change, member, in
for k in ("change", "member", "in", 2, 3):
    refused("kind %s at run time" % k, run(step=dict(STEP, kind=k)), "see only")

# a literal holder, and a Person from the trigger node
refused("a literal holder (a group id, not a copy)", run(step=dict(STEP, to={"account_group": GROUP})), "hook fact only")
for p in ("record.person", "prev.person"):
    refused("the Person copied from %s" % p, run(step=dict(STEP, to={"account_group": {"copy": p}})), "hook fact only")
refused("a multiplied copy", run(step=dict(STEP, to={"account_group": {"copy": "fact.body.person", "times": 10}})), "hook fact only")

# cal.2: a see grant on a mapped fact, under rule 23's own test
MID = "77777777-7777-4777-8777-777777777777"
MAPB = {"kind": "Mapping", "each": "items[*]", "key": "id", "per_person": True, "node": {"in": SPACE, "kind": "CalendarRow", "match": "calendar_id"}, "fields": {"calendar_id": "id"}}
MAPPED = {"trigger": {"on": "fact", "kind": "CalendarRow", "fact_kind": "mapped"}}
MFACT = {"kind": "mapped", "mapping": MID, "request_id": "r", "fields": {"calendar_id": "c", "person": PERSON, "account": "42"}}
MSTEP = {"action": "grant", "on": {"key": {"copy": "fact.fields.account"}, "space": SPACE, "prefix": "account"}, "to": {"account_group": {"copy": "fact.fields.person"}}, "kind": "see"}
GOOD = {"fact_by": ME, "fact_source": "broker:google-calendar"}
def mrun(step=MSTEP, fact=MFACT, extra=GOOD, mapping=MAPB, mby=OP):
    world(); NODES[MID] = {"body": json.dumps(mapping), "by": mby, "seen_by": {ME, OP}}
    ctx = dict({"fact": copy.deepcopy(fact), "run_as": ME}, **(extra or {}))
    try: w.grant(step, ctx, MAPPED, ME, None); return "done"
    except outcomes.Refused as e: return "refused: %s" % e
r = mrun()
check("cal.2 ok: a mapped row run_as wrote from an operator per_person mapping: one see from that Person's group", r == "done" and WRITES == [(ME, [{"op": "link", "src": GROUP, "dst": NID, "kind": "see"}])], (r, WRITES))
for name, r, word in (("cal.2: a mapped fact written by an automation (source automation:*)", mrun(extra=dict(GOOD, fact_source="automation:x")), "per_person mapping"),
                      ("cal.2: a mapped fact another identity wrote", mrun(extra=dict(GOOD, fact_by=OUT)), "per_person mapping"),
                      ("cal.2: the Person copied from an answer field (fact.fields.title)", mrun(step=dict(MSTEP, to={"account_group": {"copy": "fact.fields.title"}})), "per_person mapping"),
                      ("cal.2: a mapping that is not per_person", mrun(mapping={k: v for k, v in MAPB.items() if k != "per_person"}), "per_person mapping"),
                      ("cal.2: a mapping no operator wrote", mrun(mby=OUT), "per_person mapping"),
                      ("cal.2: a fact that is not kind mapped", mrun(fact=dict(MFACT, kind="note")), "per_person mapping")):
    check(name + ": refused, nothing written", isinstance(r, str) and r.startswith("refused: grant:") and word in r and WRITES == [], (r, WRITES))

# the same cases refused by automations.check (the stored automation never fits)
BASE = {"kind": "Automation", "name": "opener", "run_as": ME, "scope": SPACE, "trigger": HOOK["trigger"], "steps": [STEP]}
def static(name, mut):
    b = copy.deepcopy(BASE); mut(b); why = language_check.check("automation.schema.json#", b)
    check("check refuses: " + name, why is not None, why)
check("check accepts the approved shape", language_check.check("automation.schema.json#", BASE) is None, language_check.check("automation.schema.json#", BASE))
static("a non-hook trigger", lambda b: b.update(trigger={"on": "create", "kind": "Meeting"}))
for k in ("change", "member", "in"): static("kind " + k, lambda b, k=k: b["steps"][0].update(kind=k))
static("a literal holder", lambda b: b["steps"][0].update(to={"account_group": GROUP}))
static("record.*", lambda b: b["steps"][0].update(to={"account_group": {"copy": "record.person"}}))
static("prev.*", lambda b: b["steps"][0].update(to={"account_group": {"copy": "prev.person"}}))
static("until on the step", lambda b: b["steps"][0].update(until="2027-01-01T00:00:00Z"))
static("an each_linked target", lambda b: b["steps"][0].update(on={"each_linked": {"to": "record", "link": 109, "direction": "in", "kind": "Charge"}}))

# ---- a request step under a Grant, run for real through request() and piece() with a stand-in broker ----------------
# Bug 2: rights are checked on every write as run_as, but the request went out on the Grant alone. Now run_as must still change the
# node the item works on (the trigger node, read as run_as: the write path's own test, can_change) before each request is sent.
import datetime as _dt
BRK = "77777777-7777-4777-8777-777777777777"; AID = "22222222-2222-4222-8222-222222222222"; ITEM = "33333333-3333-4333-8333-333333333333"
_NOW = _dt.datetime.now(_dt.timezone.utc)
GID = grants.grant_of(PERSON, "vexa-meetings", ME)
def grant_node(**k):
    b = {"kind": "Grant", "connection": "vexa-meetings", "person": PERSON, "automation": ME, "expires": (_NOW + _dt.timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    return dict({"body": json.dumps(b), "by": PERSON, "at": _NOW.isoformat(), "seen_by": {OP, keys.OPERATOR},
                 "facts": [{"body": {"kind": "grant", "state": "active"}, "by": BRK}]}, **k)
SENT = []
broker.broker_call = lambda req: SENT.append(req) or {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": {"n": 1}}
w.vals = {"broker_identity": BRK}; w.wid = "55555555-5555-4555-8555-555555555555"; w.newest = lambda *a, **k: None
if hasattr(worker.Worker, "wrote"): w.wrote = lambda ctx, cause, *a: cause   # the chain's loop check is worker_chain_test's
RSTEP = {"action": "request", "connection": "vexa-meetings", "call": "lines", "as": PERSON}
ON_CHANGE = {"run_as": ME, "trigger": {"on": "change", "kind": "BillingAccount"}, "steps": [RSTEP]}
ON_HOOK = {"run_as": ME, "trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"}, "steps": [RSTEP]}
def req(target=None, grant=None, ab=ON_CHANGE, node=True, step=RSTEP):
    world(target=target, group=False); SENT.clear()
    NODES[GID] = grant or grant_node()
    try: w.request(0, step, {"node": NID if node else None, "run_as": ME}, ab, AID, ITEM, {"automation": AID, "rev": 1, "item": ITEM, "depth": 1}); return "done"
    except outcomes.Refused as e: return "refused: %s" % e
r = req()
check("request: the Grant holds and run_as may change the item's node: one request sent, under the Grant", r == "done" and len(SENT) == 1
      and SENT[0].get("grant") == GID and SENT[0].get("as") == PERSON, (r, SENT))
r = req(target={"changers": set()})
check("bug 2: run_as lost change on the item's node (a package taken back): refused, nothing sent, the word «no rights»",
      r.startswith("refused: ") and "may not change" in r and SENT == [] and outcomes.reason_word(r[9:], "refused") == "no rights", (r, SENT))
r = req(target={"seen_by": {OP}, "changers": set()})
check("bug 2: run_as may no longer see the item's node: refused, nothing sent", r.startswith("refused: ") and SENT == [] and outcomes.reason_word(r[9:], "refused") == "no rights", (r, SENT))
r = req(target={"changers": set()}, step=dict(RSTEP, on="record"))
check("with `on` the record: refused by the existing `on` check (B2) before anything is sent", r.startswith("refused: ") and SENT == [], (r, SENT))
r = req(node=False)
check("request: an item with no node (a schedule) is checked on the Grant alone, as before", r == "done" and len(SENT) == 1, (r, SENT))
r = req(target={"changers": set()}, ab=ON_HOOK)
check("request: the broker's hook item (its node is the operator's Connection, which run_as only sees) is not held to change", r == "done" and len(SENT) == 1, (r, SENT))
r = req(grant=grant_node(facts=[{"body": {"kind": "grant", "state": "active"}, "by": BRK}, {"body": {"kind": "grant", "state": "revoked"}, "by": PERSON}]))
check("request: a revoked Grant is refused as before, nothing sent", r.startswith("refused: ") and SENT == [] and outcomes.reason_word(r[9:], "refused") == "grant ended", (r, SENT))
# Bug 1: a Grant node ended with the core's end op (C6; get_node answers `ended`) no longer signs: refused like a revoked one
r = req(grant=grant_node(ended={"at": _NOW.isoformat()}))
check("bug 1: an ended Grant node: the request is refused, nothing sent, the word «grant ended»",
      r.startswith("refused: ") and SENT == [] and outcomes.reason_word(r[9:], "refused") == "grant ended", (r, SENT))
_g = grant_node(ended={"at": _NOW.isoformat()})
why = grants.grant_problem(_g, _g["facts"], PERSON, "vexa-meetings", ME, BRK, "lines")
check("bug 1: grant_problem names an ended Grant node, one fixed word", isinstance(why, str) and outcomes.reason_word(why, "refused") == "grant ended", why)
_g = grant_node()
check("bug 1: the same Grant not ended still holds", grants.grant_problem(_g, _g["facts"], PERSON, "vexa-meetings", ME, BRK, "lines") is None)
world(group=False); NODES[GID] = grant_node(ended={"at": _NOW.isoformat()})
got = broker.door_grant(PERSON, "vexa-meetings", ME, BRK, "lines")
check("bug 1: the door's own request under an ended Grant is refused too (door_grant)", got[0] is None and outcomes.reason_word(got[1] or "", "refused") == "grant ended", got)

# A Grant that holds but whose calls leave the call out is no missing connection: connecting again writes the same calls
_g = grant_node(); _b = json.loads(_g["body"]); _b["calls"] = ["meta"]; _g["body"] = json.dumps(_b)
world(group=False); NODES[GID] = _g; SENT.clear()
dc0 = grants.declared_covers; grants.declared_covers = lambda c, a, call: False
got = broker.door_request(PERSON, "vexa-meetings", "lines", {}, ME, BRK)
grants.declared_covers = dc0
check("door: a call the person's Grant does not cover and no declaration names: 403 not_covered, naming the call, nothing sent",
      got == (403, {"status": "refused", "reason": "not_covered: this connection does not allow lines"}) and SENT == [], (got, SENT))
dc0 = grants.declared_covers; grants.declared_covers = lambda c, a, call: True   # the declaration names the call now: a consent widens the Grant
world(group=False); NODES[GID] = _g; SENT.clear()
got = broker.door_request(PERSON, "vexa-meetings", "lines", {}, ME, BRK)
grants.declared_covers = dc0
check("door: ...but a call the declaration names now is 409 connect first: a new consent widens the Grant", got == (409, {"status": "refused", "reason": "connect first"}), got)
world(group=False); SENT.clear()
got = broker.door_request(PERSON, "vexa-meetings", "lines", {}, ME, BRK)
check("door: no Grant at all: 409 connect first, nothing sent", got == (409, {"status": "refused", "reason": "connect first"}) and SENT == [], (got, SENT))

# Unend takes the end away: get_node no longer answers `ended`, and the same Grant signs again
r = req(grant=grant_node())
check("unend: the Grant brought back (no `ended`) signs again, one request sent", r == "done" and len(SENT) == 1, (r, SENT))
# Hostile: the caller ends (or revokes, or takes run_as's rights back) while a request is in flight. The worker reads the Grant and
# run_as's change again right before each send, so a retry after the end goes nowhere: only the send checked before the end left.
library("runs", "time", types.SimpleNamespace(sleep=lambda *_: None))
def race(mutate):
    calls = []
    def brk(req_):
        calls.append(req_)
        if len(calls) == 1: mutate(); return {"v": 1, "request_id": req_["request_id"], "status": "failed", "reason": "busy", "retry_after": 0}
        return {"v": 1, "request_id": req_["request_id"], "status": "ok", "answer": {"n": 1}}
    keep = broker.broker_call; broker.broker_call = brk
    try: return req(), calls
    finally: broker.broker_call = keep
r, calls = race(lambda: NODES[GID].update(ended={"at": _NOW.isoformat()}))
check("race: the Grant ended between a send and its retry: the retry is refused, only the first send left",
      r.startswith("refused: ") and len(calls) == 1 and outcomes.reason_word(r[9:], "refused") == "grant ended", (r, len(calls)))
r, calls = race(lambda: NODES[GID]["facts"].append({"body": {"kind": "grant", "state": "revoked"}, "by": PERSON}))
check("race: the Grant revoked between a send and its retry: the retry is refused", r.startswith("refused: ") and len(calls) == 1, (r, len(calls)))
r, calls = race(lambda: NODES[NID].update(changers=set()))
check("race: run_as's change on the item's node taken back between a send and its retry: refused, the word «no rights»",
      r.startswith("refused: ") and len(calls) == 1 and outcomes.reason_word(r[9:], "refused") == "no rights", (r, len(calls)))
r, calls = race(lambda: None)
check("race control: nothing changes between the two sends: the retry goes out and the step is done", r == "done" and len(calls) == 2, (r, len(calls)))

# declared_covers itself: only a provider's declared Grant widens at a consent; the first Grant, which sign-in only narrows, does not
_dn = grants.calls.declared_now
_c, _a = "vexa-meetings", "00000000-0000-4000-8000-0000000000aa"
grants.calls.declared_now = lambda: {"account.first_grant": {"connection": _c, "automation": _a, "days": 30, "calls": ["meta", "lines"]}}
check("covers: a call only the first Grant's declaration names is not widened by any consent: not covered", grants.declared_covers(_c, _a, "lines") is False)
grants.calls.declared_now = lambda: {"account.first_grant": {"connection": _c, "automation": _a, "days": 30, "calls": ["meta"]},
                                     "account.grant:google": {"connection": _c, "automation": _a, "days": 30, "calls": ["meta", "lines"]}}
check("covers: a provider's declared Grant on the same connection and automation names it: a consent widens", grants.declared_covers(_c, _a, "lines") is True)
check("covers: ...but not a call it leaves out", grants.declared_covers(_c, _a, "other") is False)
def _busy(): raise RuntimeError("busy")
grants.calls.declared_now = _busy
check("covers: declarations not read now: taken as covered (connect first, never a false refusal)", grants.declared_covers(_c, _a, "lines") is True)
grants.calls.declared_now = _dn

for b in BAD: print("  RED", b)
print("worker grant: %d/%d" % (OK[0], OK[0] + len(BAD)))
sys.exit(1 if BAD else 0)
