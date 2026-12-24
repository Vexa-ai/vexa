"""python3 installer/pkg/tests/chunk_fallback_test.py · a get_nodes chunk the core fails does not fail the plan (pkg/wire.py nodes_split).

On stage a get_nodes chunk holding one record with very many facts ran past the core's 30 s statement timeout
and answered HTTP 500, which failed the whole install (the core's own fix is
nodes-read-facts, step 76). Until it rolls, a chunk the core fails is asked again 10 ids at a time, then one by one, and an id that
still fails is read with get_node: the plan is the same as an unfailing run's, every record still read. A get_node that fails too
still fails the install; a get_nodes refusal that is not a 5xx is not split.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES

from pkg import wire
from pkg.disk import from_disk
from pkg.install import plan
from pkg.__main__ import install as install_one

SOURCES = from_disk(PACKAGES, SAMPLES)
failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else str(why)[:2000])


CALLER = "11111111-1111-4111-8111-111111111111"
class Core:
    """an MCP client over a core kept in memory (as wire_test's): whoami, get_node, walk, find and batch, all or none"""
    batch_takes, origin = {"ops", "request_id", "dry_run"}, "http://core.test"

    def __init__(self):
        self.records, self.grants, self.links, self.ended, self.batches = {}, {}, set(), set(), []

    def broker(self):
        return "b0000000-0000-4000-8000-000000000001"           # an invented one

    def fork(self):
        return self

    def call(self, tool, a):
        if tool == "whoami":
            return {"caller": CALLER}
        if tool == "get_node":
            if a["id"] not in self.records:
                raise wire.Refused(json.dumps({"status": 404}))
            links = [{"id": d, "kind": k, "dir": "out"} for (s_, d, k) in self.links if s_ == a["id"]]
            links += [{"id": s_, "kind": k, "dir": "in"} for (s_, d, k) in self.links if d == a["id"]]
            return dict(self.records[a["id"]], facts=[], links=links, grants=self.grants.get(a["id"], []),
                        **({"ended": "x"} if a["id"] in self.ended else {}))
        if tool == "walk":
            if a["node"] not in self.records:            # as core/api/reads.py walk
                raise wire.Refused(json.dumps({"status": 404, "error": "not found"}))
            return {"results": [{"id": s_ if a["dir"] == "in" else d} for (s_, d, k) in self.links if (d if a["dir"] == "in" else s_) == a["node"] and k == a["kind"]]}
        if tool == "find":
            return {"results": [{"id": i, "kind": json.loads(r["body"])["kind"]} for i, r in self.records.items()
                                if "kind" not in a or json.loads(r["body"])["kind"] == a["kind"]]}
        if tool == "batch":
            self.batches.append(len(a["ops"]))
            if a.get("dry_run"):
                return {"results": [{} for _ in a["ops"]], "dry_run": True}
            records, grants, links, ended = json.loads(json.dumps(self.records)), json.loads(json.dumps(self.grants)), set(self.links), set(self.ended)
            results = []
            for op in a["ops"]:
                if op["op"] == "install":
                    results.append({"installing": True})
                elif op["op"] == "node":
                    record_id = wire.key_id(CALLER, op["key"])
                    if record_id in records:
                        raise wire.Refused(json.dumps({"status": 409, "error": "exists " + op["key"]}))
                    records[record_id] = {"id": record_id, "rev": 1, "body": op["body"]}
                    results.append({"id": record_id, "rev": 1})
                elif op["op"] == "edit":
                    record = records[op["id"]]
                    if record["rev"] != op["rev"]:
                        raise wire.Refused(json.dumps({"status": 409, "error": "stale rev"}))
                    body = json.loads(op["body"]) if "body" in op else dict(json.loads(record["body"]), **op.get("set", {}))
                    for field in op.get("unset", []):
                        body.pop(field, None)
                    record["body"], record["rev"] = json.dumps(body), record["rev"] + 1
                    results.append({"id": op["id"], "rev": record["rev"]})
                else:
                    if op["op"] == "link" and op["kind"] in ("see", "change"):
                        held = grants.setdefault(op["dst"], [])
                        if {"holder": op["src"], "kind": op["kind"]} not in held:
                            held.append({"holder": op["src"], "kind": op["kind"]})
                    elif op["op"] == "link":
                        if op["kind"] == 110 and op["dst"] not in self.records:
                            raise wire.Refused(json.dumps({"status": 404, "error": "a landing on a Setup this batch makes"}))
                        links.add((op["src"], op["dst"], op["kind"]))
                    elif op["op"] == "unlink":
                        links.discard((op["src"], op["dst"], op["kind"]))
                    elif op["op"] == "end":
                        ended.add(op["id"])
                    elif op["op"] == "unend":
                        ended.discard(op["id"])
                    results.append({"ok": True})
            self.records, self.grants, self.links, self.ended = records, grants, links, ended
            return {"results": results}


class NodesCore(Core):
    """the same core offering get_nodes (each node as get_node answers it); FAIL: ids whose chunks answer 500, and whose own get_node
    answers 500 too when GET_FAILS"""
    def __init__(self, fail=(), get_fails=False):
        Core.__init__(self)
        self.fail, self.get_fails, self.asked = set(fail), get_fails, []

    def call(self, tool, a):
        if tool == "get_nodes":
            ids = [i for i in a["ids"].split(",") if i]
            self.asked.append(ids)
            if self.fail & set(ids):
                raise wire.Refused('HTTP 500: {"error": "server error"}')
            nodes, missing = [], []
            for i in ids:
                try:
                    nodes.append(Core.call(self, "get_node", {"id": i}))
                except wire.Refused:
                    missing.append(i)
            return {"nodes": nodes, "missing": missing}
        if tool == "get_node" and self.get_fails and a["id"] in self.fail:
            raise wire.Refused('HTTP 500: {"error": "server error"}')
        return Core.call(self, tool, a)


def built(core):
    for name in ("base", "shell", "feed"):
        assert install_one(core, (PACKAGES, SAMPLES), name)["ok"], name
    return core


def planned(core):
    return plan("sample", SOURCES("sample"), wire.LiveBrain(core).warm(), deps=SOURCES)["ops"]


# the split itself: 25 ids, one failing -> 25 (fails), its first 10 (fail) one by one, then 10 and 5
core = NodesCore()
ids = ["id%02d" % k for k in range(25)]
core.fail = {"id03"}
answer = wire.nodes_split(core, ids)
check("a failed chunk is split 10 then 1, and only the failing id is left out", [len(p) for p in core.asked] == [25, 10] + [1] * 10 + [10, 5]
      and sorted(answer["missing"]) == sorted(i for i in ids if i != "id03"), core.asked)
core.asked.clear()
try:
    wire.nodes_split(type("C", (), {"call": lambda s, t, a: (_ for _ in ()).throw(wire.Refused('{"status": 400}'))})(), ids)
    check("a get_nodes refusal that is not a 5xx is not split: it fails", False)
except wire.Refused:
    check("a get_nodes refusal that is not a 5xx is not split: it fails", True)

# a plan over a brain whose get_nodes fails on the chunks holding one record: the same ops as an unfailing run
planned(built(NodesCore()))                    # releases never change, so pkg keeps those it read: from here on every run finds them kept
whole = built(NodesCore())
ops = planned(whole)
asked = [i for part in whole.asked for i in part]
check("the unfailing run reads records with get_nodes", asked, whole.asked)
poison = asked[len(asked) // 2]

failing = built(NodesCore())
failing.fail = {poison}
check("a get_nodes chunk that answers 500 does not fail the plan; its ops are the unfailing run's", planned(failing) == ops)
check("the failing record was asked in a chunk, then alone", [poison] in failing.asked and any(len(p) > 1 and poison in p for p in failing.asked), failing.asked)

failing = built(NodesCore())
failing.fail, failing.get_fails = {poison}, True
try:
    planned(failing)
    check("a record get_node cannot read either still fails the install", False, "planned")
except wire.Refused as e:
    check("a record get_node cannot read either still fails the install", "HTTP 500" in str(e), e)

print("chunk_fallback_test: %s" % ("FAIL (%d)" % failures if failures else "ok"))
sys.exit(1 if failures else 0)
