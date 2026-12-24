"""python3 installer/pkg/tests/held_kinds_test.py · the held records' kinds are read for the kind alone (pkg/wire.py kinds_of).

package_automations asks whether the old Setup holds an Automation. It read every held record whole for that, and a Shell Setup
holds its shell:file records, whose bodies are whole files (Shell 2.5.53-2.5.55: 10 get_node, 6.5 MB, 3.4-4.2 s a plan). Now
LiveBrain.kinds_of asks get_nodes for the body's kind only, 50 ids a call; a held record answers from what is held; a node the
answer leaves out is read as before; the query is logged and a replay asks it again; a write forgets it. A brain with no
kinds_of (the tests' fakes) answers by get as before.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401  (puts the packages' parent on the path)

from pkg import wire
from pkg.install import held_kinds

failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else str(why)[:2000])


CALLER = "11111111-1111-4111-8111-111111111111"
A, F, G, H, X = ("a" * 8 + "-0000-4000-8000-" + c * 12 for c in "12345")
BODIES = {A: {"kind": "Automation", "name": "n"}, F: {"kind": "shell:file", "text": "x" * 50000}, G: {"kind": "Tool"},
          H: "plain text"}


class Core:
    origin = "http://core.test"

    def __init__(self, cut=()):
        self.calls, self.cut = [], set(cut)

    def fork(self):
        return self

    def call(self, tool, a):
        self.calls.append((tool, dict(a)))
        if tool == "whoami":
            return {"caller": CALLER}
        if tool == "get_nodes":
            ids = a["ids"].split(",")
            nodes, missing = [], []
            for i in ids:
                if i not in BODIES:
                    missing.append(i)
                    continue
                b = BODIES[i]
                if a.get("fields") == "kind" and isinstance(b, dict):
                    b = {"kind": b["kind"]}
                n = {"id": i, "rev": 1, "body": b if isinstance(b, str) else json.dumps(b)}
                if i in self.cut:
                    n["left_out"] = [{"name": "body"}]
                nodes.append(n)
            return {"nodes": nodes, "missing": missing}
        if tool == "get_node":
            i = a["id"]
            if i not in BODIES:
                raise wire.Refused("HTTP 404 missing")
            b = BODIES[i]
            return {"id": i, "rev": 1, "body": b if isinstance(b, str) else json.dumps(b), "facts": [], "links": [], "grants": []}
        raise AssertionError("unexpected tool " + tool)


wire.has_get_nodes = lambda client: True

core = Core()
B = wire.LiveBrain(core)
kinds = held_kinds(B, [F, A, X, H, G])
check("kinds in held's order, None for absent and for a body that is no JSON object", kinds == ["shell:file", "Automation", None, None, "Tool"], kinds)
asked = [a for t, a in core.calls if t == "get_nodes"]
check("one get_nodes, asking the body's kind only", len(asked) == 1 and asked[0].get("include") == "body" and asked[0].get("fields") == "kind", asked)
check("no record read whole", not any(t == "get_node" for t, _ in core.calls), core.calls)
key = [k for k in B.log["queries"] if k.startswith('["kinds_of"')]
check("logged as one query, for replay", len(key) == 1, B.log["queries"])

core.calls.clear()
held_kinds(B, [F, A, X, H, G])
check("asked again: answered from the log, nothing read", core.calls == [], core.calls)

B2 = wire.LiveBrain(Core())
B2.keep(G, {"id": G, "rev": 1, "body": json.dumps({"kind": "Tool"})})
B2.client.calls.clear()
got = B2.kinds_of([G, A])
check("a held record answers from what is held", got == {G: "Tool", A: "Automation"} and B2.client.calls[0][1]["ids"] == A, (got, B2.client.calls))

cut = Core(cut=[F])
got = wire.LiveBrain(cut).kinds_of([F, A])
check("a node the answer cuts is read as before (get_node)", got == {F: "shell:file", A: "Automation"} and any(t == "get_node" and a["id"] == F for t, a in cut.calls), cut.calls)

many = ["%08x-0000-4000-8000-%012x" % (i, i) for i in range(120)]
big = Core()
wire.LiveBrain(big).kinds_of(many)
check("50 ids to a call (the calls run at once, in any order)", sorted(len(a["ids"].split(",")) for t, a in big.calls if t == "get_nodes") == [20, 50, 50], big.calls)

B3, differ = wire.replay(Core(), B.log, CALLER)
check("a replay asks the kinds again and finds them the same", differ == [] and any(k.startswith('["kinds_of"') for k in B3.log["queries"]), differ)

BODIES[A] = {"kind": "Tool"}
_, differ = wire.replay(Core(), B.log, CALLER)
check("a replay sees a held record whose kind changed", any("kinds_of" in d for d in differ), differ)
BODIES[A] = {"kind": "Automation", "name": "n"}


class Fake:
    def __init__(self):
        self.got = []

    def get(self, i):
        self.got.append(i)
        return {"body": json.dumps(BODIES[i])} if isinstance(BODIES.get(i), dict) else None


fake = Fake()
check("a brain with no kinds_of answers by get, as before", held_kinds(fake, [A, X, G]) == ["Automation", None, "Tool"] and fake.got == [A, X, G], fake.got)

print("held_kinds %d/%d" % (11 - failures, 11))
sys.exit(1 if failures else 0)
