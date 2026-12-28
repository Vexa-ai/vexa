"""Automation.v1 rule 19's `by` and rule 23 (create's `in` an account), run for real in the worker against
stand-ins: get_node for the hop, and a cursor that answers rule 23's reads from a table of who sees, changes, created and wrote
what (as the walls would, per core.caller). The database's own walls and the row lock are proven on the image by
shared/deploy/proofs/test/account_worker_test.py (R1-R16).

  python3 core/tests/api/runs/test_account.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker as connections_broker
from core.api.connections import grants
from core.api.language import check as language_check
from core.api.records import keys
from core.api.limits import limits
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import step_kinds
from core.api.runs.step_kinds import step_values
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import datetime, json, os, sys, types

ROOT = BRAIN

OP = "99999999-9999-4999-8999-999999999999"; ME = "11111111-1111-4111-8111-111111111111"; BY = "55555555-5555-4555-8555-555555555555"
PERSON = "66666666-6666-4666-8666-666666666666"; BRK = "77777777-7777-4777-8777-777777777777"; OUT = "88888888-8888-4888-8888-888888888888"
ALL = "00000000-0000-0000-0000-000000000001"; SPACE = "44444444-4444-4444-8444-444444444444"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:500]))


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


class PgError(Exception): sqlstate = "XX000"   # a failure that is not the database being busy


NODES = {}                                  # id -> {body, by}
def get_node(caller, nid, q=None):
    if nid not in NODES: raise Fail(404)
    return dict(NODES[nid], id=nid, rev=1, facts=[])


S = types.SimpleNamespace(get_node=get_node, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP, ALL=ALL, erased=lambda p: False, stopped=lambda p: False,
                          AGENT=types.SimpleNamespace(v=None), psycopg=types.SimpleNamespace(Error=PgError))
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
stand_in(S)

# ---- rule 19: by ---------------------------------------------------------------------------------------------------------------
REC = keys.space_key_id(SPACE, "account_by_vexa_user:42")
HOP = {"key": "42", "space": SPACE, "prefix": "account_by_vexa_user", "via": "person"}
def hop(writer, t):
    NODES[REC] = {"body": json.dumps({"kind": "VexaUser", "vexa_user": "42", "person": PERSON}), "by": writer}
    try: return step_kinds.resolve(t, {"run_as": ME}, OP)
    except outcomes.Refused as e: return "refused: %s" % e
check("by: a record the named identity wrote is followed", hop(BY, dict(HOP, by=BY)) == PERSON, hop(BY, dict(HOP, by=BY)))
for who, w in (("the operator", OP), ("run_as", ME), ("the Person", PERSON), ("another automation", OUT)):
    r = hop(w, dict(HOP, by=BY))
    check("by: a record %s wrote is refused, one fixed word" % who, str(r).startswith("refused: hop writer:") and outcomes.reason_word(r[9:], "refused") == "hop refused", r)
check("no by: the rule of 25 Nov as it was (run_as or the operator)", hop(OP, HOP) == PERSON and hop(ME, HOP) == PERSON and str(hop(OUT, HOP)).startswith("refused: the "))
check("no by: another writer keeps its old word", outcomes.reason_word("the account_by_vexa_user:42 node was last written by someone else", "refused") == "not runnable")
check("account refusals have one fixed word, ahead of the grant words",
      outcomes.reason_word("account target: f: the grant was revoked or expired: a new connect is a new grant", "refused") == "account refused")

# ---- rule 4's tests, split out (check_grant and rule 23 f) -----------------------------------------------------------------------
NOW = datetime.datetime.now(datetime.timezone.utc)
def grant(**k):
    b = {"kind": "Grant", "connection": "vexa-meetings", "person": PERSON, "automation": BY, "expires": (NOW + datetime.timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    b.update(k.pop("body", {}))
    return dict({"body": json.dumps(b), "by": PERSON, "at": NOW.isoformat()}, **k)
ACTIVE = [{"body": {"kind": "grant", "state": "active"}, "by": BRK}]
gp = lambda g, f=ACTIVE, broker=BRK, call=None: grants.grant_problem(g, f, PERSON, "vexa-meetings", BY, broker, call)
check("grant: the Person's active grant holds", gp(grant()) is None, gp(grant()))
check("grant: missing", "no grant" in gp(None))
check("grant: written by someone else", "no grant" in gp(grant(by=OP)))
check("grant: naming another automation", "does not name" in gp(grant(body={"automation": OUT})))
check("grant: expired by the clock", gp(grant(body={"expires": "2026-01-01T00:00:00Z"})) == "the grant expired")
check("grant: revoked", "revoked" in gp(grant(), ACTIVE + [{"body": {"kind": "grant", "state": "revoked"}, "by": PERSON}]))
check("grant: not active", gp(grant(), []) == "the grant is not active")
check("grant: its node ended (C6, get_node's `ended`): no longer holds, the word «grant ended»", "its node is ended" in gp(grant(ended={"at": NOW.isoformat()}))
      and outcomes.reason_word(gp(grant(ended={"at": NOW.isoformat()})), "refused") == "grant ended")
check("grant: brought back (unend: no `ended`): holds again", gp(grant(ended=None)) is None)
check("grant: active from someone but the broker", gp(grant(), [{"body": {"kind": "grant", "state": "active"}, "by": OP}]) == "the grant is not active")
check("grant: no broker identity set", gp(grant(), broker=None) == "the grant is not active")
check("grant: a call it does not cover (requests only)", gp(grant(body={"calls": ["read"]}), call="write") == "the grant does not cover write"
      and gp(grant(body={"calls": ["read"]})) is None)

# ---- rule 23: the checks against a cursor that answers as the walls would ----------------------------------------------------
GROUP = keys.key_id(PERSON, "account-group:" + PERSON); COLL = keys.space_key_id(GROUP, "meetings")
GID = grants.grant_of(PERSON, "vexa-meetings", BY)
def world():
    return {"nodes": {GROUP: {"kind": "Group"}, COLL: {"kind": "Collection"}}, "see": {(ME, COLL), (OP, GROUP), (OP, GID)},
            "change": {(ME, COLL), (PERSON, GROUP)}, "creator": {COLL: PERSON}, "members": {GROUP: []}, "filed": [],
            "grants": [(GROUP, 3, PERSON), (ME, 3, PERSON)], "grant": grant(), "gfacts": ACTIVE, "fail_on": None, "locked": []}


class Cur:
    def __init__(s, w): s.w, s.me, s.r = w, None, None
    def execute(s, sql, p=()):
        w = s.w
        if w["fail_on"] and w["fail_on"] in sql: raise PgError("boom")
        if "core_act(" in sql or "'core.caller'" in sql: s.me = json.loads(p[0])["caller"] if "core_act(" in sql else p[0]; s.r = None; return s
        if sql.startswith("SELECT core_may_see"): s.r = [(p[0] in w["nodes"] and ((s.me, p[0]) in w["see"] or (s.me, p[0]) in w["change"]),)]
        elif "core_may_change(id) FOR UPDATE" in sql:
            ok = (s.me, p[0]) in w["change"] and p[0] in w["nodes"]; w["locked"].append((s.me, p[0]))
            s.r = [(json.dumps(w["nodes"][p[0]]),)] if ok else []
        elif sql.startswith("SELECT body FROM node WHERE id = %s AND core_may_see(id)"):
            n = p[0]; s.r = [(json.dumps(w["nodes"][n]),)] if n in w["nodes"] and ((s.me, n) in w["see"] or (s.me, n) in w["change"]) else []
        elif "FROM closure WHERE kind = 1 AND anc" in sql: s.r = [(m,) for m in w["members"].get(p[0], [])] if (s.me, p[0]) in w["change"] else []
        elif "FROM core_creator" in sql: s.r = [(1,)] if w["creator"].get(p[0]) == s.me else []
        elif "FROM link WHERE src = %s AND kind = 5" in sql: s.r = [(sum(1 for x in w["filed"] if x[0] == p[0]) if w["creator"].get(p[0]) == s.me else 0,)]
        elif "FROM link WHERE dst = %s AND kind IN (2, 3)" in sql: s.r = [(a, k, b) for a, k, b in w["grants"]] if (s.me, p[0]) in w["change"] else []
        elif "core_may_change(id) UNION ALL" in sql: s.r = [(1,)] if (s.me, p[0]) in w["change"] or s.me in w["members"].get(p[0], []) else []
        elif "SELECT body, by::text, at, core_ended_at(id) FROM node" in sql:   # core_ended_at: the Grant node's end, NULL when none
            g = w["grant"]; s.r = [(g["body"], g["by"], g["at"], g.get("ended"))] if g and (s.me, p[0]) in w["see"] else []
        elif "FROM fact WHERE node" in sql: s.r = [(f["body"], f["by"]) for f in w["gfacts"]] if (s.me, p[0]) in w["see"] else []
        else: raise AssertionError("unexpected statement: " + sql)
        return s
    def fetchone(s): return s.r[0] if s.r else None
    def fetchall(s): return list(s.r or [])


def run(w):
    c = Cur(w)
    why = step_values.account_checks(c, ME, OP, PERSON, GROUP, COLL, GID, "vexa-meetings", BY, BRK)
    return why, c.me
w0 = world(); why, last = run(w0)
check("rule 23: every check holds -> None, and the caller is set back to run_as", why is None and last == ME, (why, last))
check("rule 23: the Collection's row is locked first, as run_as", w0["locked"][:1] == [(ME, COLL)], w0["locked"])
CASES = [
    ("first: run_as does not hold change on the target", lambda w: w["change"].discard((ME, COLL)) or w["see"].add((ME, COLL)), "run_as does not hold change"),
    ("b: no Collection", lambda w: w["nodes"].pop(COLL), "b: no Collection"),
    ("a: no account group", lambda w: w["nodes"].pop(GROUP), "a: no account group"),
    ("a: the group is not a Group", lambda w: w["nodes"].__setitem__(GROUP, {"kind": "Note"}), "a: the account group is not a Group"),
    ("b: the target is not a Collection", lambda w: w["nodes"].__setitem__(COLL, {"kind": "Note"}), "b: the target is not a Collection"),
    ("c: filed in another Collection (seen by its creator)", lambda w: w["filed"].append((COLL, OUT, OP)), "c: the Collection is filed"),
    ("c: the creator cannot be read", lambda w: w["creator"].__setitem__(COLL, OUT), "c: the Collection's creator cannot be read"),
    ("d: a grant held by all", lambda w: w["grants"].append((ALL, 2, PERSON)), "d: a grant"),
    ("e: a grant written by an outsider (the operator, case 13)", lambda w: w["grants"].append((OUT, 2, OP)), "e: a grant"),
    ("e: a grant with no writer", lambda w: w["grants"].append((OUT, 2, None)), "e: a grant on the Collection has no writer"),
    ("f: no Grant", lambda w: w.__setitem__("grant", None), "f: no grant"),
    ("f: the Grant revoked", lambda w: w.__setitem__("gfacts", ACTIVE + [{"body": {"kind": "grant", "state": "revoked"}, "by": PERSON}]), "f: the grant was revoked"),
    ("f: the Grant not active", lambda w: w.__setitem__("gfacts", []), "f: the grant is not active"),
    ("f: the Grant names another automation", lambda w: w.__setitem__("grant", grant(body={"automation": OUT})), "f: the grant does not name"),
    ("f: the Grant expired", lambda w: w.__setitem__("grant", grant(body={"expires": "2026-01-01T00:00:00Z"})), "f: the grant expired"),
    ("f: the Grant written by another", lambda w: w.__setitem__("grant", grant(by=OP)), "f: no grant"),
    ("f: the Grant node ended (C6)", lambda w: w.__setitem__("grant", grant(ended=NOW)), "f: the grant was revoked or expired: its node is ended"),
    ("a read that fails is a failed check", lambda w: w.__setitem__("fail_on", "FROM core_creator"), "a check could not be read"),
]
for name, mut, want in CASES:
    w = world(); mut(w); why, _ = run(w)
    check("rule 23 %s -> refused" % name, isinstance(why, str) and why.startswith(want), why)
w = world(); w["members"][GROUP] = [OUT]; w["change"].add((OUT, COLL)); w["creator"][COLL] = OUT; w["filed"].append((COLL, SPACE, OP))
why, _ = run(w)
check("rule 23 c: a Collection made by another member of the account group is read as that creator", isinstance(why, str) and why.startswith("c: the Collection is filed"), why)
w = world(); w["members"][GROUP] = [OUT]; w["grants"].append((OUT, 2, OUT)); why, _ = run(w)
check("rule 23 e: a grant written by a member of the account group counts", why is None, why)

# ---- account_in: the Person, the two derivations; no id read from a field ------------------------------------------------------
wk = worker.Worker(OP); wk.vals = {"broker_identity": BRK}
NODES[REC] = {"body": json.dumps({"kind": "VexaUser", "vexa_user": "42", "person": PERSON, "meetings": OUT}), "by": BY}
coll, pre = wk.account_in({"account": "meetings", "of": dict(HOP, by=BY), "grant": "vexa-meetings"}, {"run_as": ME}, ME)
check("account_in: the Collection is the node at <account> in the Person's account group's key space (no field read for it)", coll == COLL, coll)
c = Cur(world()); pre(c)
check("account_in: its pre runs the checks and passes", c.me == ME)
w = world(); w["grants"].append((OUT, 2, OP)); c = Cur(w)
try: pre(c); r = None
except outcomes.Refused as e: r = str(e)
check("account_in: a failed check raises Refused «account target: ...»", r and r.startswith("account target: e:") and outcomes.reason_word(r, "refused") == "account refused", r)
NODES[REC]["by"] = OP
try: wk.account_in({"account": "meetings", "of": dict(HOP, by=BY), "grant": "vexa-meetings"}, {"run_as": ME}, ME); r = None
except outcomes.Refused as e: r = str(e)
check("account_in: a record the operator wrote names no Person (by)", r and r.startswith("account target: hop writer:"), r)
coll2, _ = wk.account_in({"account": "accounts", "of": {"copy": "fact.body.person"}, "grant": "vexa-meetings"}, {"run_as": ME, "fact": {"body": {"person": PERSON}}}, ME)
check("account_in: a copied Person (hook trigger) -> the accounts Collection", coll2 == keys.space_key_id(GROUP, "accounts"))
for bad in ({"body": {}}, {"body": {"person": "not-an-id"}}, {"body": {"person": 7}}):
    try: wk.account_in({"account": "accounts", "of": {"copy": "fact.body.person"}, "grant": "vexa-meetings"}, {"run_as": ME, "fact": bad}, ME); r = None
    except outcomes.Refused as e: r = str(e)
    check("account_in: no Person in the fact (%s) -> refused" % json.dumps(bad), r == "account target: no Person to file for", r)

# ---- the create step uses it, and the write carries the pre ---------------------------------------------------------------------
WR = []
S.write = lambda caller, ops, pre=None, post=None: WR.append((caller, ops, pre)) or [{"id": "x"}]
NODES[REC]["by"] = BY
st = {"action": "create", "in": {"account": "meetings", "of": dict(HOP, by=BY), "grant": "vexa-meetings"}, "key": "meeting:1", "body": {"kind": "Meeting"}}
check("the step validates", language_check.check("automation.schema.json#", {"kind": "Automation", "name": "m", "run_as": ME, "scope": SPACE,
      "trigger": {"on": "fact", "kind": "Connection", "fact_kind": "hook"}, "steps": [st]}) is None)
wk.step(0, st, {"run_as": ME}, {"run_as": ME}, "a1", "i1", {"automation": "a1", "rev": 1, "item": "i1", "depth": 1})
check("create in an account: one write, the node and its `in` link to the derived Collection, with the checks as its pre",
      len(WR) == 1 and WR[0][1][1] == {"op": "link", "src": "n", "dst": COLL, "kind": "in"} and callable(WR[0][2]), WR)

# ---- sign-in steps 5 and 6: the door's own request and stream call, under the owner's Grant, no run_as and no cause ---------------
S.seedkeys = keys; stand_in(S)
GD = grants.grant_of(PERSON, "vexa-meetings", BY)
NODES[GD] = dict(grant(), facts=[]); NODES[GD]["facts"] = list(ACTIVE)
_gn = S.get_node
S.get_node = lambda caller, nid, q=None: (dict(NODES[nid], id=nid, rev=1) if nid in NODES else (_ for _ in ()).throw(Fail(404)))
SENTB = []
_bc_real = connections_broker.broker_call
connections_broker.broker_call = lambda req: SENTB.append(req) or {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": {"n": 1}}
st_, a_ = connections_broker.door_request(PERSON, "vexa-meetings", "lines", {"m": 1}, BY, BRK)
rq = SENTB[-1] if SENTB else {}
check("door request: as the owner, under their Grant, with no run_as and no cause, a broker.v1 request", st_ == 200 and a_ == {"status": "ok", "answer": {"n": 1}}
      and rq.get("as") == PERSON and rq.get("grant") == GD and "run_as" not in rq and "cause" not in rq
      and language_check.check("broker.schema.json#/$defs/request", rq) is None, (st_, a_, rq))
connections_broker.broker_call = lambda req: SENTB.append(req) or {"v": 1, "request_id": req["request_id"], "status": "refused", "reason": "not listed"}
check("door request: a call the Connection does not list: the broker's refusal, 409", connections_broker.door_request(PERSON, "vexa-meetings", "nope", {}, BY, BRK)[0] == 409)
connections_broker.broker_call = lambda req: SENTB.append(req) or {"v": 1, "request_id": req["request_id"], "status": "failed", "reason": "rate_limited", "retry_after": 60}
check("door request: the broker's «failed» (try later) is 503 with its reason and retry_after, not a bad gateway", connections_broker.door_request(PERSON, "vexa-meetings", "lines", {}, BY, BRK) == (503, {"status": "failed", "reason": "rate_limited", "retry_after": 60}))
connections_broker.broker_call = lambda req: SENTB.append(req) or {"v": 1, "request_id": req["request_id"], "status": "weird"}
check("door request: an answer of no known status is still 502", connections_broker.door_request(PERSON, "vexa-meetings", "lines", {}, BY, BRK)[0] == 502)
connections_broker.broker_call = lambda req: SENTB.append(req) or {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": {"n": 1}}
PK = "3f2a9c1e-7b4d-4e8a-9c2f-1a2b3c4d5e6f"
connections_broker.door_request(PERSON, "vexa-meetings", "lines", {}, BY, BRK, press=PK, by=PERSON); connections_broker.door_request(PERSON, "vexa-meetings", "lines", {}, BY, BRK, press=PK, by=PERSON)
r1, r2 = SENTB[-2]["request_id"], SENTB[-1]["request_id"]
check("door request: one press sent twice is one request_id (the broker answers the second with the first's kept answer)", r1 == r2, (r1, r2))
connections_broker.door_request(PERSON, "vexa-meetings", "lines", {}, BY, BRK, press="4f2a9c1e-7b4d-4e8a-9c2f-1a2b3c4d5e6f", by=PERSON)
check("door request: another press, another request_id", SENTB[-1]["request_id"] != r1)
connections_broker.door_request(PERSON, "vexa-meetings", "lines", {}, BY, BRK, press=PK, by=OUT)
check("door request: the same press id from another caller, another request_id", SENTB[-1]["request_id"] != r1)
connections_broker.door_request(PERSON, "vexa-meetings", "lines", {}, BY, BRK); connections_broker.door_request(PERSON, "vexa-meetings", "lines", {}, BY, BRK)
check("door request: no press, a fresh request_id each time", SENTB[-1]["request_id"] != SENTB[-2]["request_id"])
n = len(SENTB); NODES[GD]["facts"] = []
check("door request: no active Grant -> 409 connect first, nothing sent", connections_broker.door_request(PERSON, "vexa-meetings", "lines", {}, BY, BRK) == (409, {"status": "refused", "reason": "connect first"}) and len(SENTB) == n)
check("door stream: no active Grant -> 409 connect first, nothing sent", connections_broker.door_stream(PERSON, "vexa-meetings", "lines", {}, BY, BRK)[0] == 409 and len(SENTB) == n)
NODES[GD]["facts"] = list(ACTIVE)
import os as _os
_os.environ.pop("BRAIN_BROKER_URL", None)
st_, a_ = connections_broker.door_stream(PERSON, "vexa-meetings", "lines", {}, BY, BRK, after=3)
check("door stream: no broker configured -> refused, nothing opened", st_ == 409 and "no broker" in a_.get("reason", ""), (st_, a_))
S.get_node = _gn
# the broker.v1 key (BRAIN_BROKER_SIGNING_KEY) unset or a missing file: every request and stream call is refused with a fixed
# reason, nothing is sent and nothing crashes; it is read only when a call is signed (never at start)
import inspect as _insp
S.get_node = lambda caller, nid, q=None: (dict(NODES[nid], id=nid, rev=1) if nid in NODES else (_ for _ in ()).throw(Fail(404)))
connections_broker.broker_call = _bc_real
_os.environ["BRAIN_BROKER_URL"] = "http://127.0.0.1:9"
for name, val in (("unset", None), ("a missing file", "/nonexistent/broker.key"), ("a file that is not a key", __file__)):
    if val is None: _os.environ.pop("BRAIN_BROKER_SIGNING_KEY", None)
    else: _os.environ["BRAIN_BROKER_SIGNING_KEY"] = val
    try: r1 = connections_broker.door_request(PERSON, "vexa-meetings", "lines", {}, BY, BRK); r2 = connections_broker.door_stream(PERSON, "vexa-meetings", "lines", {}, BY, BRK); err = None
    except Exception as e: r1 = r2 = None; err = repr(e)
    check("broker key %s: the door's request and stream call are refused (409, «the core has no broker signing key»), no crash" % name,
          err is None and r1 == (409, {"status": "refused", "reason": "the core has no broker signing key"}) and r2 and r2[0] == 409 and "signing key" in r2[1]["reason"], (r1, r2, err))
    a_ = connections_broker.broker_call({"request_id": "11111111-1111-4111-8111-111111111111"})
    check("broker key %s: an automation's request is refused with the same word, nothing sent" % name, a_.get("status") == "refused" and "signing key" in a_.get("reason", ""), a_)
# BRAIN_BROKER_SIGNING_KEY_PQ: the ML-DSA-65 half (Brain-Signature-PQ) over the same bytes, domain brain/request/v2; a set but unreadable key refuses
import base64 as _b64, tempfile as _tf
from cryptography.hazmat.primitives import serialization as _ser
from cryptography.hazmat.primitives.asymmetric import mldsa as _ml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as _Ed
with _tf.TemporaryDirectory() as _d:
    for _n, _k in (("ed", _Ed.generate()), ("pq", _ml.MLDSA65PrivateKey.generate())):
        open(_d + "/" + _n, "wb").write(_k.private_bytes(_ser.Encoding.PEM, _ser.PrivateFormat.PKCS8, _ser.NoEncryption()))
        if _n == "pq": _pqpub = _k.public_key()
    _os.environ["BRAIN_BROKER_SIGNING_KEY"] = _d + "/ed"
    _r = connections_broker.signed("/request", {"v": 1})
    check("no PQ key: Ed25519 header only", "Brain-signature-pq" not in _r.headers and _r.headers["Brain-signature"].startswith("ed25519="))
    _os.environ["BRAIN_BROKER_SIGNING_KEY_PQ"] = _d + "/pq"
    _r = connections_broker.signed("/request", {"v": 1}); _h = _r.headers.get("Brain-signature-pq", "")
    _sig = _b64.urlsafe_b64decode(_h[8:] + "=" * (-len(_h[8:]) % 4)) if _h.startswith("mldsa65=") else b""
    try: _pqpub.verify(_sig, _r.data, b"brain/request/v2"); _ok = len(_sig) == 3309
    except Exception: _ok = False
    check("PQ key set: Brain-Signature-PQ is ML-DSA-65 over the exact body under brain/request/v2", _ok and "=" not in _h[8:], _h[:40])
    for _name, _val in (("a missing file", "/nonexistent/pq.key"), ("an Ed25519 key", _d + "/ed")):
        _os.environ["BRAIN_BROKER_SIGNING_KEY_PQ"] = _val
        try: connections_broker.signed("/request", {"v": 1}); _e = None
        except connections_broker.NoBroker as e: _e = str(e)
        check("PQ key %s: refused, never sent with one half" % _name, _e == "the core has no broker signing key", _e)
    _os.environ.pop("BRAIN_BROKER_SIGNING_KEY_PQ", None)
_os.environ.pop("BRAIN_BROKER_SIGNING_KEY", None); _os.environ.pop("BRAIN_BROKER_URL", None)
_src = open(connections_broker.__file__).read()
check("the keys are read only when a call is signed (broker.signed), never at import or start", _src.count("_signing_key(") - _src.count("def _signing_key(") == 2 and _insp.getsource(connections_broker.signed).count("_signing_key(") == 2)
S.get_node = _gn

print("worker account: %d passed, %d failed" % (OK[0], len(BAD)))
for b in BAD: print("  FAIL " + b)
sys.exit(1 if BAD else 0)
