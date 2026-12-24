"""A record found through a keyed index record, run for real in the worker (core/api/runs/worker.py) against an
in-memory stand-in of the core. A Firm given a domain makes a FirmDomain keyed by that domain in a group's key space (the same key
again changes nothing: the first wins); an Entry with a domain links the Firm that FirmDomain names, through that one hop (`via`);
the hop is followed only through a record the automation's own identity or the operator wrote last. And an hourly pass over the
group's key space takes the Entries whose domain passes its condition, and nothing else.

  python3 core/tests/api/runs/test_key_hop.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import when as language_when
from core.api.records import keys
from core.api.records import limits
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import copy, json, os, sys, types

ROOT = BRAIN
sys.path[:0] = [os.path.join(ROOT, "shared", "stand"), os.path.join(ROOT, "core", "api")]
from fixtures.limits import limits_record

n = 0; bad = []
def check(what, ok, got=None):
    global n
    n += 1
    if not ok: bad.append("%s: %s" % (what, json.dumps(got, default=str)[:400]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


OP, ME, OTHER = u(0xA1), u(0xA2), u(0xA3)                      # the operator, the automations' identity, someone else
F1, F2, E1, E2, E3, F3 = (u(0xB0 + i) for i in range(6))       # Firms F*, Entries E*
GROUP = keys.key_id(OP, "directory:group")
KEY = {"key": {"copy": "record.domain"}, "space": "@seed:directory:group", "prefix": "firm_domain"}
IDX = keys.space_key_id(GROUP, "firm_domain:firm.example")
LINKED = {"all": [{"path": "record.domain", "op": "ne", "value": ""}, {"path": "record.domain", "op": "ne", "value": "mail.example"}]}
LINK = [{"action": "link", "kind": 103, "src": "record", "dst": dict(KEY, via="firm")}]
def auto(trigger, when, steps):
    b = {"kind": "Automation", "name": "key hop", "run_as": ME, "scope": "@seed:directory:list", "trigger": trigger, "steps": steps}
    if when: b["when"] = when
    return b
AUTOS = {
    "firm-made": auto({"on": "create", "kind": "Firm"}, {"all": [{"path": "record.domain", "op": "ne", "value": ""}]},
                      [{"action": "create", "in": "@seed:directory:list", "key": KEY, "body": {"kind": "FirmDomain", "domain": {"copy": "record.domain"}, "firm": {"copy": "node"}}}]),
    "entry-made": auto({"on": "create", "kind": "Entry"}, LINKED, LINK),
    "entries-hourly": auto({"every": 3600, "for_each": {"kind": "Entry", "space": "@seed:directory:group", "when": LINKED}}, None, LINK)}
for name, b in AUTOS.items(): check(name + " is an automation the core takes", not language_check.check_automation(b), language_check.check_automation(b))


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


NODES, WRITES = {}, []
def add(nid, body, by=OP): NODES[nid] = {"body": json.dumps(body), "by": by, "links": []}
def get_node(caller, nid, q=None):
    if nid not in NODES: raise Fail(404)
    return dict(copy.deepcopy(NODES[nid]), id=nid, rev=1, facts=[])
def write(caller, ops, pre=None, post=None):
    WRITES.append(ops)
    for o in ops:
        if o.get("op") == "node":
            nid = keys.space_key_id(o["space"], o["key"]) if "space" in o else o["key"]
            if nid not in NODES: add(nid, o["body"], caller)      # the same key again: the node is there, nothing is written
    return [{"id": "x"} for _ in ops]
def walk(caller, q):
    if q.get("node") == [caller]: raise Fail(404)                 # an identity's own node is the operator's alone
    if q.get("kind") == ["change"] and q.get("node") == [GROUP]: return {"results": [{"id": i, "depth": 1} for i in (E1, E2, E3, F3, IDX)]}
    return {"results": []}
class Groups:                                                     # core_groups() read as run_as: itself, its groups, "all"
    def __init__(s, me): s.me = me
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, sql, args=None): return types.SimpleNamespace(fetchall=lambda: [(s.me,), ("all",)] + ([(GROUP,)] if s.me == ME else []))
stand_in(types.SimpleNamespace(get_node=get_node, write=write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP, ALL="all", erased=lambda p: False,
                            AGENT=types.SimpleNamespace(v=None), reads=types.SimpleNamespace(walk=walk), kind_of=lambda k: k, tx=Groups))
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
wk = worker.Worker(OP); wk.vals = {}


def run(name, node, rec, item):
    WRITES.clear(); b = AUTOS[name]
    if not language_when.holds(b["when"], {"record": rec}): return "skipped"
    try:
        for i, st in enumerate(b["steps"]):
            wk.step(i, st, {"run_as": ME, "node": node, "record": rec}, b, name, item, {"automation": name, "rev": 1, "item": item, "depth": 1})
        return "done"
    except outcomes.Refused as e: return "refused: %s" % e
firm = lambda d: {"kind": "Firm", "domain": d}
entry = lambda d: {"kind": "Entry", "domain": d}


got = run("firm-made", F1, firm("firm.example"), "i1")
check("a Firm with a domain makes the FirmDomain at that key, holding the Firm's id, written by the automation's identity",
      got == "done" and IDX in NODES and json.loads(NODES[IDX]["body"]) == {"kind": "FirmDomain", "domain": "firm.example", "firm": F1} and NODES[IDX]["by"] == ME, (got, NODES.get(IDX)))
check("a Firm with no domain or an empty one is never run", [run("firm-made", F2, r, "i2") for r in ({"kind": "Firm"}, firm(""))] == ["skipped"] * 2)
got = run("firm-made", F2, firm("firm.example"), "i3")
check("a second Firm with the same domain changes nothing: the first wins", got == "done" and json.loads(NODES[IDX]["body"])["firm"] == F1, (got, NODES[IDX]))
got = run("entry-made", E1, entry("firm.example"), "i4")
check("an Entry links the first Firm, through the one hop", got == "done" and WRITES == [[{"op": "link", "src": E1, "dst": F1, "kind": 103}]], (got, WRITES))
got = run("entry-made", E1, entry("nobody.example"), "i5")
check("a domain that names no Firm ends refused, writing nothing", got.startswith("refused: no firm_domain:nobody.example") and WRITES == [], (got, WRITES))
check("an Entry its condition does not hold for is never run", [run("entry-made", E1, r, "i6") for r in (entry("mail.example"), entry(""), {"kind": "Entry"})] == ["skipped"] * 3)
NODES[IDX]["by"] = OTHER; got = run("entry-made", E1, entry("firm.example"), "i7")
check("a FirmDomain someone else wrote last is never followed, and nothing is written", got.startswith("refused:") and "someone else" in got and WRITES == [], (got, WRITES))
NODES[IDX]["by"] = OP; got = run("entry-made", E1, entry("firm.example"), "i8")
check("one the operator wrote last is followed", got == "done" and len(WRITES) == 1, (got, WRITES))

for nid, body in ((E1, entry("firm.example")), (E2, entry("mail.example")), (E3, entry("")), (F3, firm("firm.example"))): add(nid, body)
hourly = AUTOS["entries-hourly"]
got = wk.for_each_nodes({"id": "hourly", "body": json.dumps(hourly), "by": OP}, dict(hourly["trigger"]["for_each"], space=GROUP))
check("the hourly pass takes the Entry whose domain passes: not the others, not a Firm, not the FirmDomain", got == [E1], got)

for b in bad: print("  RED", b)
print("worker key hop: %d/%d" % (n - len(bad), n))
sys.exit(bool(bad))
