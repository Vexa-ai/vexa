"""The map step: a Mapping applied to the broker's hook fact, and a Mapping that writes the node's own fields at a keyed
node. The same Mapping applied to a request's answer, through the same write path, and literal fields. No stand: the worker's own step over fakes (like require_fact_test): a store of nodes at keys, a core that answers a node at a
key that is there already with `existing` (the batch rolled back, as the core does), and a 409 stale_revision on demand.
Run: python3 core/tests/api/runs/test_map_step.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker
from core.api.connections import grants
from core.api.language import check as language_check
from core.api.records import nodes as records_nodes
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import state
from core.api.runs import steps
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import copy, os, sys, types

ok = [True]
def check(name, cond, got=None):
    ok[0] = ok[0] and bool(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: %r" % (got,)))

OP, ME, WID, ITEM, HOOKNODE = "op", "me", "wid", "00000000-0000-4000-8000-0000000000f1", "00000000-0000-4000-8000-0000000000c0"
MID = "00000000-0000-4000-8000-0000000000a1"
COLL = "00000000-0000-4000-8000-0000000000b1"
GROUP = "00000000-0000-4000-8000-0000000000e1"
PERSON = "00000000-0000-4000-8000-0000000000d1"


class Fail(Exception):
    def __init__(s, status, extra=None): s.status, s.extra, s.msg = status, extra, "core %d" % status


ST = {}            # state, set by reset()
def reset(mapping, nodes=None, may=(ME,), stale=0, refuse_create=None):
    ST.clear(); ST.update(mapping=mapping, nodes=copy.deepcopy(nodes or {}), may=set(may), stale=stale, refuse_create=refuse_create,
                          writes=[], records=[], pres=[])

def nid_of(op):
    return "id:%s@%s" % (op["key"], op.get("space") or ME)

def fake_act(caller, ops, cause=None, pre=None):
    if pre: ST["pres"].append(pre)
    first = ops[0]
    if first["op"] == "fact" and first.get("source") == "worker":
        ST["records"].append((first["node"], first["body"])); return [{"id": 1}]
    if first["op"] == "node":
        if ST["refuse_create"]: raise Fail(ST["refuse_create"])
        nid = nid_of(first)
        if nid in ST["nodes"]: return [{"id": nid, "existing": True}] + [{} for _ in ops[1:]]   # rolled back whole
        ST["nodes"][nid] = {"body": dict(first["body"]), "rev": 1, "facts": [], "in": [o["dst"] for o in ops[1:] if o["op"] == "link"]}
        ST["writes"].append(("create", nid, dict(first["body"]), cause)); return [{"id": nid}] + [{} for _ in ops[1:]]
    if first["op"] == "edit":
        n = ST["nodes"][first["id"]]
        if ST["stale"]:
            ST["stale"] -= 1; n["rev"] += 1                   # another write landed between the read and this edit
            raise Fail(409, {"reason": "stale_revision"})
        if first["rev"] != n["rev"]: raise Fail(409, {"reason": "stale_revision"})
        n["body"], n["rev"] = dict(first["body"]), n["rev"] + 1
        ST["writes"].append(("edit", first["id"], dict(first["body"]), cause)); return [{"id": first["id"]}]
    if first["op"] == "fact":
        ST["nodes"][first["node"]]["facts"].append(first["body"]); ST["writes"].append(("fact", first["node"], first["body"], cause))
        return [{"id": 2}]
    raise AssertionError(first)

AWAY = {}   # node -> how many of its next reads are refused for now

def fake_read(caller, nid, kinds=None):
    if AWAY.get(nid): AWAY[nid] -= 1; raise Fail(503)
    if nid == MID: return {"id": MID, "by": OP, "body": ST["mapping"]}
    if nid == ITEM:
        return {"id": ITEM, "facts": [{"source": "worker", "body": b} for node, b in ST["records"][::-1] if node == ITEM
                                      and (not kinds or b.get("kind") in kinds)]}
    n = ST["nodes"].get(nid)
    if not n or caller not in ST["may"]: return None
    return {"id": nid, "rev": n["rev"], "body": dict(n["body"]), "can_change": True,
            "facts": [{"body": b} for b in n["facts"] if not kinds or b.get("kind") in kinds]}

stand_in(types.SimpleNamespace(Fail=Fail, op_writer=lambda by: by == OP, AGENT=types.SimpleNamespace(v=None),
                            seedkeys=types.SimpleNamespace(key_id=lambda w, k: "key:%s:%s" % (w, k),
                                                           space_key_id=lambda sp, k: "skey:%s:%s" % (sp, k))))
steps.act, records_nodes.node_or_none = fake_act, fake_read
loading.LIMS = {"mapping_items_default": 500, "busy_retries": 2, "busy_retries_piece": 20, "request_retries": 2}
s = object.__new__(worker.Worker); s.op, s.wid, s.autos = OP, WID, {}
LIM = {"mapping_items": 1000, "request_pieces": 50, "chain_seen": 1000, "chain_revisits": 50}
HOOK = {"on": "fact", "kind": "Connection", "fact_kind": "hook"}
AB = {"run_as": ME, "trigger": HOOK, "steps": []}
CHAIN = {"id": "hook:1", "by": HOOKNODE, "seen": []}

def ctx_of(fact_body, source, event):
    return {"node": HOOKNODE, "run_as": ME, "lim": LIM, "chain": CHAIN, "seen": [], "fact": fact_body, "fact_source": source,
            "item_body": {"input": {"on": "fact", "node": HOOKNODE, "event": event}}}

def run(fact_body, st=None, ab=AB, event=41, source="broker:svc", i=0):
    """-> 'pass', or the class name and text of what the step raised"""
    ctx = ctx_of(fact_body, source, event)
    st = st or {"action": "map", "mapping": MID, "from": {"copy": "fact.body.data"}}
    try: s.step(i, st, ctx, ab, "aut", ITEM, {"automation": "aut", "rev": 1, "item": ITEM, "depth": 1, "event": event}); return "pass"
    except outcomes.Refused as e: return "Refused:" + str(e)
    except outcomes.Failed as e: return "Failed:" + str(e)
    except Fail as f: return "Fail:%d" % f.status

def answer(): return [b for node, b in ST["records"] if node == ITEM and b.get("kind") == "answer"]

FIELDS = {"kind": "Mapping", "key": "item.id", "write": "fields",
          "node": {"in": COLL, "kind": "Item", "match": "outside_id", "key": {"space": GROUP, "prefix": "item"}},
          "fields": {"status": "item.status", "since": "item.since", "lang": "item.lang", "segments": "item.segments", "outside_id": "item.id"},
          "as": {"since": "time", "segments": "int"},
          "rules": {"status": {"newer": "status_at", "at": "at"}, "lang": {"once": True}}}
KEYED = "id:item:m1@%s" % GROUP
def hook(**item): return {"kind": "hook", "connection": "svc", "event_id": "e1", "body": {"data": dict({"at": "2026-12-12T10:00:00Z", "item": dict({"id": "m1"}, **item)})}}
def hook_at(at, **item): h = hook(**item); h["body"]["data"]["at"] = at; return h

check("the fields mapping fits mapping.v1", language_check.check_mapping(FIELDS) is None, language_check.check_mapping(FIELDS))

# 1. a new node at the keyed key: null and missing fields are not written, the rest are, in one write
reset(FIELDS)
r = run(hook(status="open", since="2026-12-12T09:00:00+01:00", lang=None))
n = ST["nodes"].get(KEYED)
check("a hook maps one item onto a new node at core_space_key_id(space, prefix:key)", r == "pass" and n is not None, (r, list(ST["nodes"])))
check("null (lang) and missing (segments) fields are not written; the rest are, with the newer guard", n and n["body"] ==
      {"kind": "Item", "outside_id": "m1", "status": "open", "since": "2026-12-12T08:00:00Z", "status_at": "2026-12-12T10:00:00Z"}, n and n["body"])
check("the node is filed in node.in", n and n["in"] == [COLL], n and n["in"])
check("the answer fact on the work item: call map, the hook's connection, written 1", [(a["call"], a["connection"], a["written"], a["status"], a["skipped_older"]) for a in answer()] == [("map", "svc", 1, "ok", 0)], answer())
check("every write carries the automation and the hook fact id (cause)", all(w[3].get("automation") == "aut" and w[3].get("event") == 41 for w in ST["writes"]), ST["writes"])
check("the match field is never set by fields (outside_id stays the key)", n and n["body"]["outside_id"] == "m1")

# 2. the same hook again: maps once, nothing written
before = copy.deepcopy(ST["nodes"]); nw = len(ST["writes"])
r = run(hook(status="closed"))
check("the same hook (fact id, step) maps once: nothing written again", r == "pass" and ST["nodes"] == before and len(ST["writes"]) == nw and len(answer()) == 1, (r, ST["writes"][nw:]))

# 2b. a node at the item's key, not read now, is read again: a fact this request already wrote on it is not written twice
state.BUSY_WAITS = (0.0,) * len(state.BUSY_WAITS)
reset({k: v for k, v in FIELDS.items() if k not in ("write", "rules")})
r = run(hook(status="open")); wrote = [w[0] for w in ST["writes"]]; del ST["records"][:]
AWAY[KEYED] = 2; r2 = run(hook(status="open"))
check("a mapped node refused for now: read again, and its fact stands once", (r, r2) == ("pass", "pass") and AWAY[KEYED] == 0 and wrote == ["create", "fact"]
      and len(ST["writes"]) == 2 and len(ST["nodes"][KEYED]["facts"]) == 1, (r, r2, ST["writes"]))

# 3. a later hook on an existing node: once keeps, newer older is skipped, newer later writes
NODE = {KEYED: {"body": {"kind": "Item", "outside_id": "m1", "status": "open", "status_at": "2026-12-12T10:00:00Z", "lang": "en"}, "rev": 3, "facts": [], "in": [COLL]}}
reset(FIELDS, NODE)
r = run(hook_at("2026-12-12T09:00:00Z", status="stale", lang="de", segments="7"), event=42)
b = ST["nodes"][KEYED]["body"]
check("once: a held value stays (lang en), never refused", r == "pass" and b["lang"] == "en", (r, b))
check("newer older: the field and its guard are skipped, counted in skipped_older", b["status"] == "open" and b["status_at"] == "2026-12-12T10:00:00Z" and answer()[-1]["skipped_older"] == 1, (b, answer()))
check("the other fields are written in ONE edit at the revision read", b["segments"] == 7 and [w[0] for w in ST["writes"]] == ["edit"] and ST["nodes"][KEYED]["rev"] == 4, ST["writes"])
reset(FIELDS, NODE)
r = run(hook_at("2026-12-12T10:00:00Z", status="same"), event=43)
check("newer equal: skipped; an item whose every field is skipped writes nothing and is not counted", r == "pass" and ST["writes"] == [] and answer()[-1]["written"] == 0 and answer()[-1]["skipped_older"] == 1, (r, ST["writes"], answer()))
reset(FIELDS, NODE)
r = run(hook_at("2026-12-12T11:00:00Z", status="closed"), event=44)
b = ST["nodes"][KEYED]["body"]
check("newer later: the field and its guard are written", r == "pass" and b["status"] == "closed" and b["status_at"] == "2026-12-12T11:00:00Z", (r, b))
reset(FIELDS, NODE)
r = run(hook_at("not a time", status="closed"), event=45)
check("newer whose at is not a time: that field is left out, nothing refused", r == "pass" and ST["nodes"][KEYED]["body"]["status"] == "open", (r, ST["nodes"][KEYED]["body"]))

# 4. a 409 is read and tried once more; a second refuses
reset(FIELDS, NODE, stale=1)
r = run(hook_at("2026-12-12T11:00:00Z", status="closed"), event=46)
check("a 409 stale_revision: the item is read again and its edit tried once more", r == "pass" and ST["nodes"][KEYED]["body"]["status"] == "closed" and len([w for w in ST["writes"] if w[0] == "edit"]) == 1, (r, ST["writes"]))
reset(FIELDS, NODE, stale=2)
r = run(hook_at("2026-12-12T11:00:00Z", status="closed"), event=47)
check("a second 409: refused (conflict), nothing written, no answer fact", r == "Refused:" + outcomes.STALE and ST["nodes"][KEYED]["body"]["status"] == "open" and answer() == [], (r, answer()))

# 5. run_as cannot create in the space: the core's refusal stops the step, nothing written
reset(FIELDS, refuse_create=403)
r = run(hook(status="open"), event=48)
check("run_as may not create in the space: the core's 403 stops the step, nothing written, the answer fact names it", r.startswith("Failed:") and "403" in r and ST["nodes"] == {} and [a["status"] for a in answer()] == ["failed"], (r, ST["nodes"], answer()))

# 6. an account target in: the node lands in the Collection at <account> in the Person's own account group, with rule 23's checks
ACC = copy.deepcopy(FIELDS); ACC["node"]["in"] = {"account": "items", "of": {"copy": "fact.body.person"}, "grant": "svc"}
check("an account node.in fits mapping.v1", language_check.check_mapping(ACC) is None, language_check.check_mapping(ACC))
saved = s.account_in
calls = []
def account_in(t, ctx, me):
    calls.append((t, ctx.get("fact", {}).get("body", {}).get("person"), me)); return saved(t, ctx, me)
s.account_in = account_in
grants.grant_of = lambda person, connection, run_as: "grant:%s:%s:%s" % (person, connection, run_as)
s.broker = lambda: "the-identity"
reset(ACC)
h = hook(status="open"); h["body"]["person"] = PERSON
r = run(h, event=49)
want = "skey:key:%s:account-group:%s:items" % (PERSON, PERSON)
check("account target: the node is filed in the Person's own account Collection (rule 23)", r == "pass" and ST["nodes"][KEYED]["in"] == [want], (r, ST["nodes"]))
check("account target: rule 23's checks run in the create's own transaction", len(ST["pres"]) == 1 and calls and calls[0][1] == PERSON and calls[0][2] == ME, (ST["pres"], calls))
s.account_in = saved

# 7. write facts (the default): today's mapped fact, at <connection>:<match>:<key>, source broker:<connection>
FACTS = {"kind": "Mapping", "key": "id", "each": "recs[*]", "node": {"in": COLL, "kind": "Rec", "match": "outside_id"}, "fields": {"v": "v"}}
reset(FACTS)
r = run({"kind": "hook", "body": {"data": {"recs": [{"id": "a", "v": 1}, {"id": "b", "v": None}, {"v": 3}]}}}, event=50)
ka, kb = "id:svc:outside_id:a@me", "id:svc:outside_id:b@me"
check("write facts: one mapped fact per keyed item at <connection>:<match>:<key>, the connection from the hook's source", r == "pass" and
      [f["fields"] for f in ST["nodes"][ka]["facts"]] == [{"v": 1}] and ST["nodes"][kb]["facts"][0].get("skipped") == ["v"] and answer()[-1]["written"] == 2,
      (r, ST["nodes"], answer()))
check("write facts keeps today's rules: a null is a value that does not convert (skipped), no skipped_older", "skipped_older" not in answer()[-1], answer())
r = run({"kind": "hook", "body": {"data": {"recs": [{"id": "a", "v": 2}]}}}, event=50)
check("write facts: the same hook maps once", r == "pass" and len(ST["nodes"][ka]["facts"]) == 1 and len(answer()) == 1, (r, ST["nodes"][ka]))

# 8. refusals at run time
for k, v in (("next", {"more": "more", "offset": "offset"}), ("cursor", "c"), ("per_person", True)):
    m = dict(FACTS, **{k: v}); reset(m)
    r = run({"kind": "hook", "body": {"data": {"recs": []}}})
    check("a map step's mapping with %s is refused, nothing written" % k, r.startswith("Refused:") and k in r and ST["writes"] == [] and answer() == [], r)
reset(FACTS)
r = run({"kind": "hook", "body": {"data": {}}}, ab={"run_as": ME, "trigger": {"on": "change", "kind": "Item"}, "steps": []})
check("a map step under another trigger is refused at run time too", r.startswith("Refused:") and "hook" in r, r)
reset(FACTS)
r = run({"kind": "hook", "body": {"data": {}}}, source="automation:x")
check("a hook fact whose source is not broker:<connection> is refused", r.startswith("Refused:") and "connection" in r, r)

# 9. one Mapping, whatever its input: the same Mapping applied to a request's answer writes exactly as on a hook fact,
#    through the same write path (write_mapping), with every check above
ANS = {}
SENT = []
def answers(req):
    SENT.append(req["request_id"])
    a = ANS["chunks"][int(req["args"].get("offset", 0))] if "chunks" in ANS else ANS["answer"]
    return {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": a}
broker.broker_call = answers
language_check.check_request = lambda r: None   # the fakes' run_as is no uuid; the request's shape is checked elsewhere
def req(answer=None, ab=AB, step=None, chunks=None, fact=None):
    ANS.clear(); ANS.update({"chunks": chunks} if chunks else {"answer": answer})
    ctx = ctx_of(fact or {}, "", 60)
    st = dict({"action": "request", "connection": "svc", "call": "list", "mapping": MID}, **(step or {}))
    try: s.step(0, st, ctx, ab, "aut", ITEM, {"automation": "aut", "rev": 1, "item": ITEM, "depth": 1, "event": 60}); return "pass"
    except outcomes.Refused as e: return "Refused:" + str(e)
    except outcomes.Failed as e: return "Failed:" + str(e)
    except Fail as f: return "Fail:%d" % f.status
LIT = copy.deepcopy(FIELDS); LIT["fields"]["origin"] = {"value": "listed"}; LIT["fields"]["flag"] = {"value": None}
check("a mapping with literal fields fits mapping.v1", language_check.check_mapping(LIT) is None, language_check.check_mapping(LIT))
reset(LIT)
r = req(hook(status="open", since="2026-12-12T09:00:00+01:00", lang=None)["body"]["data"])
n = ST["nodes"].get(KEYED) or {}
check("request answer, write fields at node.key: the same body a hook writes, plus the literal; a null literal writes nothing", r == "pass" and n and n["body"] ==
      {"kind": "Item", "outside_id": "m1", "status": "open", "since": "2026-12-12T08:00:00Z", "status_at": "2026-12-12T10:00:00Z", "origin": "listed"}, (r, n))
check("request answer: the answer fact names the request's connection and call, written 1, skipped_older 0",
      [(a["call"], a["connection"], a["written"], a["status"], a.get("skipped_older")) for a in answer()] == [("list", "svc", 1, "ok", 0)], answer())
check("request answer: every write is run_as's with the run's cause", all(w[3].get("automation") == "aut" for w in ST["writes"]) and n["in"] == [COLL], ST["writes"])
reset(LIT, NODE)
r = req(hook_at("2026-12-12T09:00:00Z", status="stale", lang="de", segments="7")["body"]["data"])
b = ST["nodes"][KEYED]["body"]
check("request answer: once keeps, newer older skipped (not refused), the rest in one edit", r == "pass" and b["lang"] == "en" and b["status"] == "open"
      and b["segments"] == 7 and b["origin"] == "listed" and answer()[-1]["skipped_older"] == 1 and [w[0] for w in ST["writes"]] == ["edit"], (r, b, answer()))
reset(LIT, NODE, stale=1)
r = req(hook_at("2026-12-12T11:00:00Z", status="closed")["body"]["data"])
check("request answer: a 409 is read and tried once more", r == "pass" and ST["nodes"][KEYED]["body"]["status"] == "closed", (r, ST["writes"]))
reset(LIT, NODE, stale=2)
r = req(hook_at("2026-12-12T11:00:00Z", status="closed")["body"]["data"])
check("request answer: a second 409 refuses (conflict), nothing written", r == "Refused:" + outcomes.STALE and ST["nodes"][KEYED]["body"]["status"] == "open", r)
reset(LIT, NODE, may=())
r = req(hook_at("2026-12-12T11:00:00Z", status="closed")["body"]["data"])
check("request answer: run_as may not see the node at the key: refused, nothing written", r.startswith("Refused:") and "may not see" in r and ST["writes"] == [], r)
other = copy.deepcopy(NODE); other[KEYED]["body"]["kind"] = "Other"
reset(LIT, other)
r = req(hook_at("2026-12-12T11:00:00Z", status="closed")["body"]["data"])
check("request answer: the node at the key is of another kind: refused, nothing written", r.startswith("Refused:") and "not a Item" in r and ST["writes"] == [], r)
reset(ACC)
h = hook(status="open"); h["body"]["person"] = PERSON
r = req(h["body"]["data"], fact=h)
check("request answer, a Person's node.in under the hook trigger: filed in the Person's Collection, its checks in the create",
      r == "pass" and ST["nodes"][KEYED]["in"] == [want] and len(ST["pres"]) == 1, (r, ST["nodes"]))
reset(ACC)
r = req(h["body"]["data"], fact=h, ab={"run_as": ME, "trigger": {"on": "change", "kind": "Item"}, "steps": []})
check("request answer, a copied Person in node.in under another trigger: refused, nothing written", r.startswith("Refused:") and "node.in" in r and ST["writes"] == [], r)
CHUNKS = {"kind": "Mapping", "key": "id", "each": "recs[*]", "write": "fields", "next": {"more": "more", "offset": "offset"},
         "node": {"in": COLL, "kind": "Rec", "match": "outside_id"}, "fields": {"v": "v", "got": {"value": True}}}
check("write fields with next fits mapping.v1", language_check.check_mapping(CHUNKS) is None, language_check.check_mapping(CHUNKS))
reset(CHUNKS)
r = req(chunks={0: {"recs": [{"id": "a", "v": 1}, {"id": "b", "v": 2}], "more": True}, 2: {"recs": [{"id": "c", "v": None}], "more": False}})
cur = [b for node, b in ST["records"] if node == "aut" and b.get("kind") == "cursor"]
check("request next with write fields: every piece written as fields, the offset kept per piece, empty at the end",
      r == "pass" and sorted((k, v["body"].get("v"), v["body"]["got"]) for k, v in ST["nodes"].items()) ==
      [("id:svc:outside_id:a@me", 1, True), ("id:svc:outside_id:b@me", 2, True), ("id:svc:outside_id:c@me", None, True)]
      and [c["value"] for c in cur] == ["2", ""] and [a["written"] for a in answer()] == [2, 1], (r, ST["nodes"], cur, answer()))
# a failed answer is not done: the same item again writes. The repeat check counts only an ok answer; S6 keeps it once
import time; time.sleep = lambda x: None                                   # busy_retries' pauses, in no time
reset(FIELDS, refuse_create=503)
r = run(hook(status="open"), event=70)
check("a hook step past its 503 retries: failed, its answer fact says so, nothing written", r.startswith("Failed:") and "503" in r
      and [a["status"] for a in answer()] == ["failed"] and ST["nodes"] == {}, (r, answer()))
ST["refuse_create"] = None
r = run(hook(status="open"), event=70)
check("the same hook item again after a failed answer: written, an ok answer after the failed one", r == "pass" and ST["nodes"].get(KEYED, {}).get("body", {}).get("status") == "open"
      and [a["status"] for a in answer()] == ["failed", "ok"], (r, answer()))
r = run(hook(status="closed"), event=70)
check("and once ok, the same hook item writes no more", r == "pass" and ST["nodes"][KEYED]["body"]["status"] == "open" and len(answer()) == 2, (r, answer()))
reset(LIT, refuse_create=503); SENT.clear()
r = req(hook(status="open")["body"]["data"])
check("a request whose writes failed (503 past its retries): failed answer fact, nothing written", r.startswith("Failed:") and [a["status"] for a in answer()] == ["failed"] and ST["nodes"] == {}, (r, answer()))
ST["refuse_create"] = None
r = req(hook(status="open")["body"]["data"])
check("the same request item again after its failed writes (the service answered ok both times, same request id): written this time",
      r == "pass" and len(SENT) == 2 and SENT[0] == SENT[1] and ST["nodes"].get(KEYED, {}).get("body", {}).get("origin") == "listed"
      and [a["status"] for a in answer()] == ["failed", "ok"], (r, answer()))
r = req(hook(status="closed")["body"]["data"])
check("and once ok, the same request item writes no more", r == "pass" and ST["nodes"].get(KEYED, {}).get("body", {}).get("status") == "open" and len(answer()) == 2, (r, answer()))
reset(dict(FIELDS, fields=dict(FIELDS["fields"], origin={"value": 7})))
r = run(hook(status="open"), event=62)
check("a hook fact with a literal field: written as it is", r == "pass" and ST["nodes"][KEYED]["body"].get("origin") == 7, (r, ST["nodes"]))

# 10. the checkers
for st, trig, want in (({"action": "map", "mapping": MID, "from": {"copy": "fact.body"}}, HOOK, True),
                       ({"action": "map", "mapping": "@seed:x:y", "from": {"copy": "fact.body.data"}}, HOOK, True),
                       ({"action": "map", "mapping": MID, "from": {"copy": "record.body"}}, HOOK, False),
                       ({"action": "map", "mapping": MID, "from": {"copy": "answer.x"}}, HOOK, False),
                       ({"action": "map", "mapping": MID, "from": "fact.body"}, HOOK, False),
                       ({"action": "map", "mapping": MID, "from": {"copy": "fact.body"}}, {"on": "change", "kind": "Item"}, False),
                       ({"action": "map", "mapping": MID, "from": {"copy": "fact.body"}}, {"on": "fact", "kind": "Item", "fact_kind": "mapped"}, False)):
    b = {"kind": "Automation", "name": "m", "run_as": "11111111-1111-4111-8111-111111111111", "scope": "@seed:c", "trigger": trig, "steps": [st]}
    check("automation checker: %s under %s -> %s" % (st["from"], trig.get("fact_kind") or trig.get("on"), want), (language_check.check_automation(b) is None) == want, language_check.check_automation(b))
for name, m, want in (("rules naming no field", dict(FIELDS, rules={"nope": {"once": True}}), False),
                      ("a newer guard that is a mapped field", dict(FIELDS, rules={"status": {"newer": "lang", "at": "at"}}), False),
                      ("a newer guard that is the match field", dict(FIELDS, rules={"status": {"newer": "outside_id", "at": "at"}}), False),
                      ("rules with write facts", dict(FIELDS, write="facts"), False),
                      ("write fields with next (a request reads it in pieces)", dict(FIELDS, each="items[*]", next={"more": "m", "offset": "o"}), True),
                      ("a literal object", dict(FIELDS, fields=dict(FIELDS["fields"], x={"value": {"a": 1}})), False),
                      ("a literal list", dict(FIELDS, fields=dict(FIELDS["fields"], x={"value": [1]})), False),
                      ("a literal string past 120", dict(FIELDS, fields=dict(FIELDS["fields"], x={"value": "a" * 121})), False),
                      ("a literal with another key", dict(FIELDS, fields=dict(FIELDS["fields"], x={"value": 1, "copy": "y"})), False),
                      ("a literal setting kind", dict(FIELDS, fields=dict(FIELDS["fields"], kind={"value": "Other"})), False),
                      ("a literal number, bool and null", dict(FIELDS, fields=dict(FIELDS["fields"], x={"value": 1.5}, y={"value": False}, z={"value": None})), True),
                      ("a node.key whose space is a copy", dict(FIELDS, node=dict(FIELDS["node"], key={"space": {"copy": "fact.x"}, "prefix": "item"})), False),
                      ("write facts with no rules (today's mapping)", FACTS, True)):
    check("mapping checker: %s -> %s" % (name, want), (language_check.check_mapping(m) is None) == want, language_check.check_mapping(m))
print("map step: %s" % ("ok" if ok[0] else "FAILED")); sys.exit(0 if ok[0] else 1)
