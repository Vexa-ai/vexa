"""Automation.v1 reduce (an aggregate over one node's links, written to its own fields), run for real in
the worker against an in-memory stand-in of brain-api's get_node (ends, link_kind, links_after paging, per-caller sight) and write
(edit at a revision). Neutral fixtures: kinds A and B, link 120, fields f, t, s.

  python3 core/tests/api/runs/test_reduce.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import bounds
from core.api.records import keys
from core.api.records import limits
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import worker
from core.api.language import reduce
from core.api.language import paths
from core.tests.api.stand_in import stand_in
import copy, datetime, json, os, sys, time, types

ROOT = BRAIN

OP = "99999999-9999-4999-8999-999999999999"; ME = "11111111-1111-4111-8111-111111111111"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:300]))


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


class Store:
    """hidden: never listed to ME, nor to OP (the operator is not omniscient either); veiled: listed to ME, its node not readable;
    gone: ended nodes"""
    def __init__(s): s.n = {}; s.links = []; s.hidden = set(); s.veiled = set(); s.deny = set(); s.gone = set(); s.edits = 0; s.reads = []
    def get_nodes(s, caller, q):
        s.reads.append((caller, "nodes", copy.deepcopy(q)))
        fs = (q.get("fields", [""])[0] or "").split(",")
        out, miss = [], []
        for i in q["ids"][0].split(","):
            if caller == ME and (i in s.hidden or i in s.veiled): miss.append(i); continue
            b = json.loads(s.n[i]["body"]); x = {"id": i, "rev": 1, "body": {k: v for k, v in b.items() if k in fs}}
            if i in s.gone: x["ended"] = True
            out.append(x)
        return {"nodes": out, "missing": miss, "unread": []}
    def add(s, nid, body): s.n[nid] = {"id": nid, "body": json.dumps(body), "rev": 1}
    def link(s, a, b, k): s.links.append((a, b, k))
    def get_node(s, caller, nid, q=None):
        q = q or {}; s.reads.append((caller, nid, copy.deepcopy(q)))
        if nid not in s.n or nid in s.hidden: raise Fail(404)
        x = copy.deepcopy(s.n[nid]); x["can_change"] = not (caller == ME and nid in s.deny)
        lk = q.get("link_kind", [None])[0]
        ls = [{"id": b, "kind": k, "dir": "out"} for a, b, k in s.links if a == nid] + [{"id": a, "kind": k, "dir": "in"} for a, b, k in s.links if b == nid]
        ls = [l for l in ls if (lk is None or l["kind"] == int(lk)) and l["id"] not in s.hidden]
        ls.sort(key=lambda l: (l["dir"], l["kind"], l["id"]))
        for l in ls:
            if not (caller == ME and l["id"] in s.veiled): l["node"] = {"id": l["id"], "body": s.n[l["id"]]["body"], "rev": 1}
        la = q.get("links_after", [None])[0]
        if la: d, k, i = la.split(":"); ls = [l for l in ls if (l["dir"], l["kind"], l["id"]) > (d, int(k), i)]
        lim = int(q.get("links_limit", ["1000"])[0])
        x["links"] = ls[:lim]; x["links_next"] = "%s:%s:%s" % (ls[lim - 1]["dir"], ls[lim - 1]["kind"], ls[lim - 1]["id"]) if len(ls) > lim else None
        return x
    def write(s, caller, ops, pre=None, post=None):
        for o in ops:
            assert o["op"] == "edit"
            if caller == ME and o["id"] in s.deny: raise Fail(403)
            n = s.n[o["id"]]
            if n["rev"] != o["rev"]: raise Fail(409)
            n["body"] = json.dumps(o["body"]); n["rev"] += 1; s.edits += 1
        return [{}]


st = Store()
S = types.SimpleNamespace(get_node=st.get_node, get_nodes=st.get_nodes, write=st.write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP, AGENT=types.SimpleNamespace(v=None))
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
stand_in(S)
w = worker.Worker(OP)
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)
def iso(sec_ago): return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=sec_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
SUBJ, B1, B2, B3, HID, VEIL = u(1), u(2), u(3), u(4), u(5), u(6)
def reset(bs, subj=None):
    st.n.clear(); st.links.clear(); st.hidden.clear(); st.veiled.clear(); st.deny.clear(); st.gone.clear(); st.edits = 0; st.reads.clear()
    st.add(SUBJ, subj or {"kind": "A"})
    for nid, b in bs: st.add(nid, dict(b, kind="B")); st.link(SUBJ, nid, 120)
def run(node=None, **k):
    if k.get("agg") == "count": k.setdefault("unreadable", "skip")
    step = dict({"action": "reduce", "on": "record", "link": 120, "dir": "out", "agg": "any", "where": {"path": "f", "op": "eq", "value": "y"}, "write": "s", "default": None}, **k)
    err = language_check.check_automation({"kind": "Automation", "run_as": ME, "scope": u(9), "name": "x", "trigger": {"on": "change", "kind": "A"}, "steps": [step]})
    assert err is None, err
    ctx = {"node": node or SUBJ, "record": json.loads(st.n[node or SUBJ]["body"]), "lim": bounds.effective({}, loading.LIMS, loading.CEILS)[0], "chain": w.fresh("item:I", ME)}
    ctx["seen"] = list(ctx["chain"]["seen"])
    w.step(0, step, ctx, {"run_as": ME, "steps": [step]}, u(8), u(7), {"automation": u(8), "rev": 1, "item": u(7), "depth": 1})
    return json.loads(st.n[SUBJ]["body"])

reset([(B1, {"f": "y"}), (B2, {"f": "n"})])
check("any true", run()["s"] is True, st.n[SUBJ])
check("all false", run(agg="all")["s"] is False)
check("count 1", run(agg="count")["s"] == 1)
check("ne count", run(agg="count", where={"path": "f", "op": "ne", "value": "y"})["s"] == 1)
check("in count", run(agg="count", where={"path": "f", "op": "in", "value": ["y", "n"]})["s"] == 2)
reset([(B1, {"f": 3}), (B2, {"f": 7})])
check("lt", run(agg="count", where={"path": "f", "op": "lt", "value": 5})["s"] == 1)
check("gt all", run(agg="all", where={"path": "f", "op": "gt", "value": 2})["s"] is True)
reset([])
check("empty -> default", run(default="none")["s"] == "none")
reset([(B1, {"f": "n"}), (B2, {"f": "n"})], subj={"kind": "A", "s": False})
run(); check("unchanged: no write", st.edits == 0, st.edits)
reset([(B1, {"f": "y"})]); run(); e = st.edits; run(); check("second run writes nothing", st.edits == e == 1, st.edits)
# detail: the first matching readable node's path
reset([(B1, {"f": "n", "g": "one"}), (B2, {"f": "y", "g": "two"}), (B3, {"f": "y", "g": "three"})])
b = run(detail="g", write_detail="d"); check("detail first match", b["d"] == "two" and b["s"] is True, b)
reset([(B1, {"f": "n", "g": "one"})]); b = run(detail="g", write_detail="d"); check("no match: detail null", b["d"] is None, b)
# age_over: now - t > s; boundary; missing time is over
reset([(B1, {"t": iso(100), "s": 50})]); check("age over", run(where={"age_over": {"time": "t", "span": "s"}})["s"] is True)
reset([(B1, {"t": iso(10), "s": 3600})]); check("age within", run(where={"age_over": {"time": "t", "span": "s"}})["s"] is False)
now = time.time(); ST = {"agg": "any", "where": {"age_over": {"time": "t", "span": "s"}}, "default": None}
check("boundary equal is not over", reduce.reduce_of(ST, [{"t": int(now) - 60, "s": 60}], int(now))[0] is False)
check("boundary +1 is over", reduce.reduce_of(ST, [{"t": int(now) - 61, "s": 60}], int(now))[0] is True)
reset([(B1, {"s": 60})]); check("missing time is over", run(where={"age_over": {"time": "t", "span": "s"}})["s"] is True)
reset([(B1, {"t": iso(10)})]); check("missing span is over, as a missing time", run(where={"age_over": {"time": "t", "span": "s"}})["s"] is True)
reset([(B1, {"t": iso(10), "s": "x"})]); check("a span that is no number is over", run(where={"age_over": {"time": "t", "span": "s"}})["s"] is True)
# isolation: the result is over what run_as can see. A hidden end (neither run_as nor the operator lists it) is not there;
# the operator reads nothing for the step at all (it is not omniscient, and no hidden count exists)
reset([(B1, {"f": "n", "g": "one"}), (HID, {"f": "y", "g": HID})]); st.hidden.add(HID)
b = run(detail="g", write_detail="d"); check("hidden end: not there", b["s"] is False and b["d"] is None, b)
check("the operator reads nothing for the step", not any(c == OP for c, n, q in st.reads), st.reads)
check("only the fields where and detail use are read", all(q.get("fields") == ["f,g"] for c, n, q in st.reads if n == "nodes"), st.reads)
reset([(B1, {"f": "y", "g": "one"}), (HID, {"f": "y"})]); st.hidden.add(HID)
check("hidden end, count (skip): only the visible", run(agg="count")["s"] == 1)
# an ended linked node is not counted
reset([(B1, {"f": "y"}), (B2, {"f": "y"})]); st.gone.add(B2)
check("ended node: not counted", run(agg="count")["s"] == 1)
CNT = lambda **k: language_check.check_automation({"kind": "Automation", "run_as": ME, "scope": u(9), "name": "x", "trigger": {"on": "change", "kind": "A"},
      "steps": [dict({"action": "reduce", "on": "record", "link": 120, "dir": "out", "agg": "count", "where": {"path": "f", "op": "eq", "value": "y"}, "write": "s", "default": 0}, **k)]})
check("count with the default unreadable: refused", CNT() is not None)
check("count with unreadable match: refused", CNT(unreadable="match") is not None)
check("count with unreadable skip: taken", CNT(unreadable="skip") is None)
reset([(B1, {"f": "n"}), (HID, {"f": "y"})]); st.hidden.add(HID)
check("an ordinary GET of the links does not show it", HID not in [l["id"] for l in st.get_node(ME, SUBJ, {"link_kind": ["120"]})["links"]])
reset([(B1, {"f": "n", "g": "one"}), (VEIL, {"f": "n", "g": "secret"})]); st.veiled.add(VEIL)
b = run(detail="g", write_detail="d"); check("unreadable, default match: any true, no detail from it", b["s"] is True and b["d"] is None, b)
reset([(B1, {"f": "n", "g": "one"}), (VEIL, {"f": "y", "g": "secret"})]); st.veiled.add(VEIL)
b = run(unreadable="skip", detail="g", write_detail="d"); check("unreadable skip: as if absent", b["s"] is False and b["d"] is None, b)
reset([(VEIL, {"f": "y"})]); st.veiled.add(VEIL)
check("skip, only unreadable: default", run(unreadable="skip", default="z")["s"] == "z")
check("all, match, only unreadable: not true", run(agg="all")["s"] is False)
check("any, match, only unreadable: the bit", run(agg="any")["s"] is True)
reset([(B1, {"f": "y"}), (VEIL, {"f": "n"})]); st.veiled.add(VEIL)
check("count (skip): the unreadable one left out", run(agg="count")["s"] == 1)
check("match: all with unreadable", run(agg="all")["s"] is True)
# rights: no change on the subject is refused
reset([(B1, {"f": "y"})]); st.deny.add(SUBJ)
try: run(); check("deny refused", False)
except outcomes.Refused: check("deny refused", True)
# paging: more links than one page
reset([(u(100 + i), {"f": "y" if i == 250 else "n"}) for i in range(260)])
check("paged any", run()["s"] is True)

# a linked node changes: each subject linked to it is reduced again (each_linked, deduplicated)
S2 = u(30)
reset([(B1, {"f": "n"}), (B2, {"f": "n"})]); st.add(S2, {"kind": "A"}); st.link(S2, B1, 120)
EL = {"each_linked": {"to": "record", "link": 120, "direction": "in", "kind": "A"}}
run(node=B1); check("linked: nothing matched yet", json.loads(st.n[SUBJ]["body"]).get("s") is None)
run(node=B1, on=EL); check("linked: both subjects reduced", json.loads(st.n[SUBJ]["body"])["s"] is False and json.loads(st.n[S2]["body"])["s"] is False)
st.n[B1]["body"] = json.dumps({"kind": "B", "f": "y"}); st.n[B1]["rev"] += 1
run(node=B1, on=EL); check("linked: the subject follows the linked node's field", json.loads(st.n[SUBJ]["body"])["s"] is True and json.loads(st.n[S2]["body"])["s"] is True)
e = st.edits; run(node=B1, on=EL); check("linked: again, nothing written", st.edits == e)
check("each_linked with items refused", language_check.check_automation({"kind": "Automation", "run_as": ME, "scope": u(9), "name": "x", "trigger": {"on": "change", "kind": "B"},
      "steps": [{"action": "reduce", "on": {"each_linked": dict(EL["each_linked"], items=2)}, "link": 120, "dir": "out", "agg": "any", "where": {"path": "f", "op": "eq", "value": "y"}, "write": "s", "default": None}]}) is not None)

# ---- agg as an op tree --------------------------------------------------------------------------------------------------
op = lambda name, *args: {"op": name, "args": list(args)}
g = lambda p: op("get", p)
M_, RD, VS = g("matched"), g("read"), g("values")
T = lambda agg, **k: dict({"agg": agg, "unreadable": "skip"}, **k)
for seed in range(40):                         # any, all and count against their trees, over the same nodes, one unreadable among them
    fs = ["y" if (seed >> i) & 1 else "n" for i in range(4)]
    for name, t in (("count", M_), ("any", op("gt", M_, 0)), ("all", op("and", op("gt", RD, 0), op("eq", M_, RD)))):
        reset([(u(200 + i), {"f": f, "g": i}) for i, f in enumerate(fs)]); st.veiled.add(u(200 + seed % 4)) if seed >= 16 else None
        a = run(agg=name, unreadable="skip", detail="g", write_detail="d"); b = run(detail="g", write_detail="d", **T(t))
        check("%s and its tree, %d" % (name, seed), (a["s"], a["d"]) == (b["s"], b["d"]) and type(a["s"]) is type(b["s"]), (a, b))
reset([(B1, {"f": "y", "h": {"n": 5}}), (B2, {"f": "y", "h": {"n": 5}}), (B3, {"f": "y"}), (u(300), {"f": "n", "h": {"n": 100}}), (VEIL, {"f": "y", "h": {"n": 1000}})]); st.veiled.add(VEIL)
def v(t, **k): return run(**T(t, take="h.n", **k))["s"]
check("sum of the matching readable nodes' values", v(op("sum", VS)) == 10); check("max", v(op("max_of", VS)) == 5); check("distinct", v(op("len", op("unique", VS))) == 1)
check("average", v(op("div", op("sum", VS), op("len", VS))) == 5); check("the list itself", v(VS) == [5, 5]); check("matched and read leave the unreadable one out", v(op("concat", op("to_text", M_), "/", op("to_text", RD), "/", op("to_text", op("len", VS)))) == "3/4/2")
st.reads.clear(); v(op("sum", VS)); check("only where's and take's top fields are read", [q["fields"] for c, n, q in st.reads if n == "nodes"] == [["f,h"]], st.reads)
e = st.edits; v(op("sum", VS)); check("the same result writes nothing", st.edits == e)
def refused(**k):
    e = st.edits
    try: run(**k); return False
    except outcomes.Refused as x: return "agg did not compute" in str(x) and st.edits == e
reset([(B1, {"f": "y", "h": "text"})]); check("a text in a sum: refused, nothing written", refused(**T(op("sum", VS), take="h")))
reset([(B1, {"f": "n"})]); check("max of nothing: refused; coalesce says the value", refused(**T(op("max_of", VS), take="h")) and run(**T(op("coalesce", op("max_of", VS), 0), take="h"))["s"] == 0)
reset([]); check("no linked node: default", run(default="none", **T(M_))["s"] == "none")
reset([(VEIL, {"f": "y"})]); st.veiled.add(VEIL); check("only unreadable: default", run(default="none", **T(M_))["s"] == "none")
BIG = {"agg": op("len", VS), "take": "h", "where": {"path": "f", "op": "eq", "value": "y"}, "default": None, "unreadable": "skip"}
check("10000 values count, 10001 do not compute", reduce.reduce_of(BIG, [{"f": "y", "h": 1}] * 10000, 0)[0] == 10000 and reduce.reduce_of(BIG, [{"f": "y", "h": 1}] * 10001, 0)[0] is paths.MISSING)
for name, k in (("without unreadable skip", {"agg": M_, "unreadable": "match"}), ("the clock", T(op("now_plus", 0))), ("a {now} arg", T(op("epoch", {"now": "time"}))), ("another root", T(g("record.x"))), ("total", T(g("total"))), ("a path into values", T(g("values.x"), take="h")),
                ("a copy arg", T(op("add", {"copy": "record.n"}, 1))), ("values without take", T(op("len", VS))), ("take without values", T(M_, take="h")), ("take with count", {"agg": "count", "unreadable": "skip", "take": "h"}), ("take of a bad path", T(op("len", VS), take="a[0]")), ("an unknown op", T(op("median", VS), take="h")), ("an object", T({"sum": "h"}))):
    check("op-tree agg refused: " + name, CNT(**k) is not None)
check("op-tree agg with the default unreadable: refused", CNT(agg=M_) is not None)

print("\n".join("  RED " + b for b in BAD))
print("reduce: %d checked, %d wrong" % (OK[0] + len(BAD), len(BAD)))
sys.exit(1 if BAD else 0)
