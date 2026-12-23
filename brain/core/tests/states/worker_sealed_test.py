"""worker_sealed_test.py · automation.v1 snapshot, put_copies and verify (generic copies of node bodies) and the sealed automation's
self-held identity, run for real in worker.py against an in-memory stand-in of brain-api's get_node (grants, filed_in, facts by
kind, per-caller sight and change) and write (keyed nodes, `in` links, the caller's own id, edits at the revision read, facts; a
whole write applies or nothing). The database's own check (nobody else may change a handed-over node, the operator's token
included) is proven on the image by shared/deploy/test/worker_test.py (J1..J14).

  python3 core/tests/states/worker_sealed_test.py"""
import copy, hashlib, itertools, json, os, sys, types

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "core", "api"))
import seedkeys
sys.path.insert(0, os.path.join(ROOT, "core", "api"))
import seedkeys

OP = "4f889674-9e85-4813-800b-e1ee54a3aa36"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:500]))


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


class Store:
    """nodes {id: {body text, rev, by, facts, grants {holder: kind}, filed_in [ids]}}; a caller sees a node it holds a grant on"""
    def __init__(s): s.n = {}; s.fid = itertools.count(1); s.writes = []
    def add(s, nid, body, by=OP, rev=1, grants=None, filed_in=()):
        s.n[nid] = {"body": body if isinstance(body, str) else json.dumps(body), "rev": rev, "by": by, "facts": [],
                    "grants": dict(grants or {by: "change"}), "filed_in": list(filed_in)}
    def get_node(s, caller, nid, q=None):
        q = q or {}
        x = s.n.get(nid)
        if not x or caller not in x["grants"]: raise Fail(404)
        kinds = (q.get("fact_kinds", [""])[0] or "").split(",") if q.get("fact_kinds") else None
        fs = [f for f in reversed(x["facts"]) if kinds is None or (isinstance(f["body"], dict) and f["body"].get("kind") in kinds)]
        return {"id": nid, "body": x["body"], "rev": x["rev"], "by": x["by"], "can_change": x["grants"].get(caller) == "change",
                "facts": copy.deepcopy(fs[:200]), "grants": [{"holder": h, "kind": k, "until": None} for h, k in x["grants"].items()],
                "filed_in": [{"dst": d, "by": OP} for d in x["filed_in"]]}
    def write(s, caller, ops, pre=None, post=None):
        staged = copy.deepcopy(s.n); out = []; refs = {}
        for o in ops:
            if o["op"] == "node" and "key" in o:
                nid = seedkeys.key_id(caller, o["key"])
                if nid in staged: return [{"id": nid, "existing": True}]          # the whole write applies nothing
                staged[nid] = {"body": json.dumps(o["body"]), "rev": 1, "by": caller, "facts": [], "grants": {caller: "change"}, "filed_in": []}
                refs[o.get("as")] = nid; out.append({"id": nid, "rev": 1})
            elif o["op"] == "link":
                src = refs.get(o["src"], o["src"])
                if o.get("kind", "in") in ("in", 5): staged[src]["filed_in"].append(o["dst"])
                else: staged[src].setdefault("links", []).append((o["dst"], o["kind"]))   # an owner link (kind 6, C7): not a filing
                out.append({})
            elif o["op"] == "node":
                if o.get("id") != caller: raise Fail(403)
                if o["id"] in staged: raise Fail(409)
                staged[o["id"]] = {"body": json.dumps(o["body"]), "rev": 1, "by": caller, "facts": [], "grants": {caller: "change"}, "filed_in": []}
                out.append({"id": o["id"], "rev": 1})
            elif o["op"] == "edit":
                x = staged[o["id"]]
                if x["grants"].get(caller) != "change": raise Fail(403)
                if x["rev"] != o["rev"]: raise Fail(409)
                x["body"] = o["body"] if isinstance(o["body"], str) else json.dumps(o["body"]); x["rev"] += 1; x["by"] = caller
                out.append({"id": o["id"], "rev": x["rev"]})
            elif o["op"] == "fact":
                x = staged[o["node"]]
                if x["grants"].get(caller) != "change": raise Fail(403)
                x["facts"].append({"id": next(s.fid), "body": o["body"], "source": o["source"], "by": caller}); out.append({})
        s.n = staged; s.writes.append((caller, ops))
        return out




st = Store()
JOINED = {}
S = types.SimpleNamespace(get_node=st.get_node, write=st.write, Fail=Fail, seedkeys=seedkeys, op_writer=lambda by: by == OP,
                          AGENT=types.SimpleNamespace(v=None), joined_into=lambda caller, nid: JOINED.get(nid, 0))
import automations as A
import worker as W
import json as _json, limits as LM   # the seeded Limits record (stand-seed/product/operator/limits.json): the values the core had in code
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)
W.LIMS, W.CEILS, _ = LM.check(_json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json"))))
W.S = S
w = W.Worker(OP)
h = lambda t: hashlib.sha256(t.encode()).hexdigest()
SN_AID, PUT_AID = u(1), u(2); SNAP, PUTTER = W.identity_of(OP, SN_AID), W.identity_of(OP, PUT_AID); ITEM = u(3)
COLL, SCOPE = u(4), u(5)
SNS = {"action": "snapshot", "list": {"of": "record", "field": "items"}, "kind": "Copy", "index_kind": "CopySet", "key": {"copy": "fact.key"}, "in": COLL, "carry": ["uses"], "report": "record"}
PUTS = {"action": "put_copies", "list": {"of": {"copy": "fact.index"}, "field": "items"}, "report": "record"}
VERS = {"action": "verify", "list": {"of": {"copy": "fact.index"}, "field": "items"}, "report": "record"}
auto = lambda run_as, steps: {"kind": "Automation", "name": "a", "run_as": run_as, "scope": SCOPE, "trigger": {"on": "fact", "kind": "Set", "fact_kind": "request"}, "steps": steps}
w.autos = {SN_AID: {"id": SN_AID, "rev": 1, "by": OP, "body": json.dumps(auto(SNAP, [SNS]))}, PUT_AID: {"id": PUT_AID, "rev": 1, "by": OP, "body": json.dumps(auto(PUTTER, [PUTS, VERS]))}}
w.load = lambda: None
for _aid, _me in ((SN_AID, SNAP), (PUT_AID, PUTTER)): st.add(_aid, w.autos[_aid]["body"], grants={OP: "change", _me: "see"})   # its identity sees it (C7: the owner link needs it)
CS = lambda aid: {"automation": aid, "rev": 1, "item": ITEM, "depth": 1}


def step(stp, ab_id, ctx):
    me = SNAP if ab_id == SN_AID else PUTTER
    try: w.step(0, stp, ctx, {"run_as": me, "steps": [stp]}, ab_id, ITEM, CS(ab_id)); return None
    except W.Refused as e: return str(e)


def facts(n, kind): return [f for f in st.n[n]["facts"] if f["body"].get("kind") == kind]


# ---- the contract ---------------------------------------------------------------------------------------------------------
check("a sealed automation validates", A.check_automation(auto(SNAP, [SNS])) is None and A.check_automation(auto(PUTTER, [PUTS, VERS])) is None)
check("a sealed automation with a set_field beside it is refused", A.check_automation(auto(SNAP, [SNS, {"action": "set_field", "on": "record", "field": "x", "value": 1}])) is not None)
check("verify alone does not seal", not A.is_sealed({"steps": [VERS]}) and A.is_sealed({"steps": [VERS], "on_fail": [PUTS]}))
check("carry may not name a field snapshot writes", A.check_automation(auto(SNAP, [dict(SNS, carry=["items"])])) is not None)

# ---- the self-held identity -----------------------------------------------------------------------------------------------
for me, aid in ((SNAP, SN_AID), (PUTTER, PUT_AID)):
    check("a sealed automation's identity is made by the worker as itself", w.sealed(aid, me, CS(aid)) is None and st.n[me]["by"] == me and st.n[me]["grants"] == {me: "change"}, st.n.get(me))
check("its body names the automation and says sealed", json.loads(st.n[SNAP]["body"]) == {"kind": "Identity", "automation": SN_AID, "sealed": True})
JOINED[PUTTER] = 1
check("someone joined it: refused", "joined" in (w.sealed(PUT_AID, PUTTER, CS(PUT_AID)) or ""))
JOINED.clear()
A2 = u(6); M2 = W.identity_of(OP, A2); st.add(M2, {"kind": "Identity", "automation": A2}, by=OP, grants={OP: "change", M2: "see"})
check("an identity the operator made never runs a sealed automation", "self-held" in (w.sealed(A2, M2, CS(A2)) or ""))
A3 = u(7); M3 = W.identity_of(OP, A3); st.add(M3, {"kind": "Identity", "automation": A3, "sealed": True}, by=M3, grants={M3: "change", OP: "change"})
check("a self-held identity others also change: refused", "others" in (w.sealed(A3, M3, CS(A3)) or ""))

# ---- snapshot -------------------------------------------------------------------------------------------------------------
B1, B2 = '{"kind":"Type","name":"Card","v":1}', '{"kind":"Template","name":"page","content":"<p>x</p>"}'
N1, N2, SET, T1, T2 = u(10), u(11), u(12), u(13), u(14)
st.add(N1, B1, grants={OP: "change", SNAP: "see"}); st.add(N2, B2, grants={OP: "change", SNAP: "see"})
st.add(SET, {"kind": "Set", "uses": ["x"], "state": "Open", "items": [{"name": "type:Card", "node": N1, "target": T1}, {"name": "template:page", "node": N2, "target": T2, "sha256": "forged"}]},
       grants={OP: "change", SNAP: "change", PUTTER: "change"})
st.add(COLL, {"kind": "Collection"}, grants={OP: "change", SNAP: "change"})
r = step(SNS, SN_AID, {"node": SET, "record": {}, "fact": {"key": "set-1"}}); IDX = seedkeys.key_id(SNAP, "set-1")
ib = json.loads(st.n[IDX]["body"]) if IDX in st.n else {}
check("snapshot: an index at the key under its identity, rev 1", r is None and st.n.get(IDX, {}).get("by") == SNAP and st.n[IDX]["rev"] == 1, (r, ib))
check("snapshot: the index lists each copy with its name, sha256 and the item's other fields (never the item's own sha256)",
      [(e["name"], e["node"], e["sha256"], e.get("target")) for e in ib.get("items", [])] == [("type:Card", seedkeys.key_id(SNAP, "set-1/type:Card"), h(B1), T1), ("template:page", seedkeys.key_id(SNAP, "set-1/template:page"), h(B2), T2)], ib)
cp = [st.n.get(e["node"]) for e in ib.get("items", [])]
check("snapshot: each copy holds the body text byte for byte, its sha256 and where it came from",
      all(c and c["by"] == SNAP and c["rev"] == 1 for c in cp) and [json.loads(c["body"]) for c in cp] == [{"kind": "Copy", "from": N1, "name": "type:Card", "sha256": h(B1), "body": B1}, {"kind": "Copy", "from": N2, "name": "template:page", "sha256": h(B2), "body": B2}], cp)
check("snapshot: copies and index are in the collection", st.n[IDX]["filed_in"] == [COLL] and all(c["filed_in"] == [COLL] for c in cp))
check("snapshot: carry keeps the named list fields only", ib.get("uses") == ["x"] and "state" not in ib and ib.get("from") == SET, ib)
check("snapshot: the report {index, count} on the list's node", facts(SET, "snapshot")[-1]["body"] == {"kind": "snapshot", "index": IDX, "count": 2}, st.n[SET]["facts"])
check("snapshot: all in one write", sum(1 for c, o in st.writes if any(x["op"] == "node" and "key" in x for x in o)) == 1)
n_w = len(st.writes); r = step(SNS, SN_AID, {"node": SET, "record": {}, "fact": {"key": "set-1"}})
check("snapshot: an existing key is refused, nothing new written", r and "never written twice" in r and not any(x["op"] == "node" for c, o in st.writes[n_w:] for x in o), r)
check("snapshot: the refusal is reported", facts(SET, "snapshot_refused"))
st.n[N2]["grants"] = {OP: "change"}
check("snapshot: an item node it may not see: refused, nothing written", "may not see" in (step(SNS, SN_AID, {"node": SET, "record": {}, "fact": {"key": "set-2"}}) or "") and seedkeys.key_id(SNAP, "set-2") not in st.n)
st.n[N2]["grants"] = {OP: "change", SNAP: "see"}

# ---- put_copies -----------------------------------------------------------------------------------------------------------
st.add(T1, {"kind": "Type", "name": "Card", "v": 0}, rev=5, grants={PUTTER: "change", u(70): "see"}); st.add(T2, {"kind": "Template", "name": "page"}, grants={PUTTER: "change", OP: "change"})
st.n[IDX]["grants"][PUTTER] = "see"
for c in ib["items"]: st.n[c["node"]]["grants"][PUTTER] = "see"
put = lambda idx=IDX: step(PUTS, PUT_AID, {"node": SET, "record": {}, "fact": {"index": idx}})
r = put()
check("put: one target the operator still changes -> refused, no target written, the refusal reported",
      r and "not only run_as" in r and st.n[T1]["rev"] == 5 and not facts(T1, "put") and facts(SET, "put_refused")[-1]["body"]["reason"] == "not handed over", r)
del st.n[T2]["grants"][OP]
n_w = len(st.writes); r = put()
check("put: every copy onto its target, byte for byte", r is None and st.n[T1]["body"] == B1 and st.n[T2]["body"] == B2 and st.n[T1]["rev"] == 6, (r, st.n[T1]))
check("put: the edits, their put facts, the first put's owner links (C7) and the report are one write",
      [o["op"] for o in st.writes[n_w][1]] == ["edit", "fact", "link", "edit", "fact", "link", "fact"], st.writes[n_w])
check("put: a first put ties each target to run_as with an owner link (kind 6, C7)",
      [(o["src"], o["dst"], o["kind"]) for o in st.writes[n_w][1] if o["op"] == "link"] == [(T1, PUTTER, 6), (T2, PUTTER, 6)], st.writes[n_w])
check("put: {copy, sha256, from_rev, to_rev}, by run_as, source automation:<id>",
      facts(T1, "put")[-1]["body"] == {"kind": "put", "copy": ib["items"][0]["node"], "sha256": h(B1), "from_rev": 5, "to_rev": 6} and facts(T1, "put")[-1]["by"] == PUTTER and facts(T1, "put")[-1]["source"] == "automation:" + PUT_AID)
check("put: the report {count, written}", facts(SET, "put_report")[-1]["body"] == {"kind": "put_report", "count": 2, "written": 2})
n_w = len(st.writes); put()
check("put: the same copies again write only the report", [o["op"] for o in st.writes[n_w][1]] == ["fact"], st.writes[n_w:])
# a second snapshot, then drift
B1b = B1.replace('"v":1', '"v":2'); st.n[N1]["body"] = B1b
step(SNS, SN_AID, {"node": SET, "record": {}, "fact": {"key": "set-3"}}); IDX3 = seedkeys.key_id(SNAP, "set-3")
st.n[IDX3]["grants"][PUTTER] = "see"
for c in json.loads(st.n[IDX3]["body"])["items"]: st.n[c["node"]]["grants"][PUTTER] = "see"
r = put(IDX3)
check("put: the next snapshot goes on (upgrade), and back is the previous index (rollback)", r is None and st.n[T1]["body"] == B1b and put(IDX) is None and st.n[T1]["body"] == B1, r)
st.n[T1]["body"] = '{"kind":"Type","name":"Card","v":"hand"}'; st.n[T1]["rev"] += 1
rv = st.n[T1]["rev"]; r = put(IDX3)
check("put: drift (a body that is not what was last put) -> refused, nothing written, one fixed word", r and r.startswith("drift") and st.n[T1]["rev"] == rv and W.reason_word(r, "refused") == "drift", r)
st.n[T1]["body"] = B1
# a part refused inside the write leaves every target as it was
real = st.write
def failing(caller, ops, pre=None, post=None):
    if any(o["op"] == "edit" and o["id"] == T2 for o in ops): raise Fail(409)
    return real(caller, ops, pre, post)
B2b = B2.replace("x", "z"); st.n[N2]["body"] = B2b; step(SNS, SN_AID, {"node": SET, "record": {}, "fact": {"key": "set-4"}}); IDX4 = seedkeys.key_id(SNAP, "set-4")
st.n[IDX4]["grants"][PUTTER] = "see"
for c in json.loads(st.n[IDX4]["body"])["items"]: st.n[c["node"]]["grants"][PUTTER] = "see"
st.write = S.write = failing
try: put(IDX4); r = None
except Fail as f: r = f.status
st.write = S.write = real
check("put: an item refused inside the write -> no target changes (one transaction)", r == 409 and st.n[T1]["body"] == B1 and st.n[T2]["body"] == B2, r)
# the copy must be snapshot's
FAKE_A = u(30); FAKE = W.identity_of(OP, FAKE_A); st.add(FAKE, {"kind": "Identity", "automation": FAKE_A, "sealed": True}, by=FAKE, grants={FAKE: "change"})
FC = u(31); st.add(FC, {"kind": "Copy", "sha256": h(B1), "body": B1}, by=FAKE, grants={FAKE: "change", PUTTER: "see"})
FI = u(32); st.add(FI, {"kind": "CopySet", "items": [{"name": "x", "node": FC, "target": T1}]}, grants={OP: "change", PUTTER: "see"})
check("put: a copy by a self-held identity that is no current sealed automation's: refused", "copy" in (put(FI) or ""))
OC = u(33); st.add(OC, {"kind": "Copy", "sha256": h(B1), "body": B1}, by=OP, grants={OP: "change", PUTTER: "see"}); st.n[FI]["body"] = json.dumps({"kind": "CopySet", "items": [{"name": "x", "node": OC, "target": T1}]})
check("put: a copy the operator wrote by hand: refused", "copy" in (put(FI) or ""))
EC = json.loads(st.n[IDX]["body"])["items"][0]["node"]; st.n[EC]["rev"] = 2
check("put: a copy edited after the snapshot: refused", "copy" in (put(IDX) or ""))
st.n[EC]["rev"] = 1
G = u(34); st.add(G, {"kind": "Type", "name": "G"}, grants={PUTTER: "change"}, filed_in=[u(35)])
st.n[FI]["body"] = json.dumps({"kind": "CopySet", "items": [{"name": "x", "node": EC, "target": G}]})
check("put: a target in a collection: refused", "collection" in (put(FI) or ""))
K = u(36); st.add(K, {"kind": "Note", "name": "K"}, grants={PUTTER: "change"}); st.n[FI]["body"] = json.dumps({"kind": "CopySet", "items": [{"name": "x", "node": EC, "target": K}]})
check("put: a copy never alters a node's kind", "kind" in (put(FI) or "") and not facts(K, "put"))
st.n[FI]["body"] = json.dumps({"kind": "CopySet", "items": [{"name": "x", "node": EC, "target": PUTTER}]})
check("put: never onto its own identity", "own identity" in (put(FI) or ""))

# ---- verify ---------------------------------------------------------------------------------------------------------------
ver = lambda idx=IDX: (step(VERS, PUT_AID, {"node": SET, "record": {}, "fact": {"index": idx}}), st.n[SET]["facts"][-1]["body"])[1]
check("verify: targets = copies -> verified", ver() == {"kind": "verified", "count": 2}, ver())
st.n[T2]["body"] = B2.replace("x", "y")
check("verify: a target that differs -> drift naming it", ver() == {"kind": "drift", "names": ["template:page"], "count": 1}, ver())
st.n[T2]["body"] = B2

print("worker sealed: %d checked, %d wrong" % (OK[0] + len(BAD), len(BAD)))
for b in BAD: print("  RED " + b)
sys.exit(1 if BAD else 0)
