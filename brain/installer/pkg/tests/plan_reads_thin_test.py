"""python3 installer/pkg/tests/plan_reads_thin_test.py · a plan reads records thin: body, links, grants and substrate facts only.

A shell:file: record keeps one core fact per revision holding the whole file (hundreds of KB each), so reading every fact of
every key a Shell install names took past 20 minutes on 12 Dec and wrote nothing. LiveBrain's reads ask for fact_kinds=substrate;
the one check that counts other facts (a closed group's member facts) asks full(), which reads that record whole, once.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401  (makes `import pkg` work)
from pkg import wire

ROWS = []
def check(name, ok, detail=""):
    ROWS.append(ok); print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  · %s" % str(detail)[:300]), flush=True)

CALLER = "11111111-1111-4111-8111-111111111111"
SUB = {"id": 2, "body": {"kind": "substrate", "stage": "landed"}, "by": CALLER, "source": "pkg"}
HISTORY = [{"id": 100 + k, "body": {"op": "node.edit", "rev": k, "prev": "x" * 1000}, "source": "core"} for k in range(5)]
MEMBER = {"id": 1, "body": {"op": "link.add", "kind": 1, "side": "dst"}, "by": CALLER, "source": "core"}


class Client:
    """an MCP client over two records: a file record with a long history, a group with a member fact"""
    def __init__(self, calls):
        self.calls = calls
    def fork(self):
        return self
    def call(self, tool, a):
        if tool == "whoami":
            return {"caller": CALLER}
        assert tool == "get_node", tool
        self.calls.append(dict(a))
        facts = [SUB] + HISTORY if a["id"] == "file" else [MEMBER] + HISTORY
        if a.get("fact_kinds") == "substrate":
            facts = [f for f in facts if f["body"].get("kind") == "substrate"]
        return {"id": a["id"], "rev": 3, "body": json.dumps({"kind": "ShellFile"}), "facts": facts, "links": [], "grants": []}


calls = []
B = wire.LiveBrain(Client(calls))
r = B.get("file")
check("get reads with fact_kinds=substrate", calls[-1].get("fact_kinds") == "substrate", calls[-1])
check("a thin record keeps its substrate fact, and no history", [f["id"] for f in r["facts"]] == [2], r["facts"])
check("a record read thin is noted", "file" in B.thin, B.thin)

calls.clear()
B.prefetch([])          # nothing new to read: no call
check("prefetch of nothing reads nothing", calls == [], calls)
B.keys.clear(); B.records.clear(); B.thin.clear()
B.prefetch(["k1", "k2"])
check("prefetch reads every key thin", len(calls) == 2 and all(c.get("fact_kinds") == "substrate" for c in calls), calls)

calls.clear()
g = B.full("group")
check("full() reads a record whole (no fact_kinds)", len(calls) == 1 and "fact_kinds" not in calls[0], calls)
check("full() keeps the member fact the closed-group check counts", any(f["body"].get("op") == "link.add" for f in g["facts"]), g["facts"])
calls.clear()
B.full("group")
check("full() reads a whole record once", calls == [], calls)
calls.clear()
B.get("group2"); B.full("group2")
check("a record read thin first is read whole by full(), then marked whole", len(calls) == 2 and "group2" not in B.thin, (calls, B.thin))

calls.clear()
B.refresh(["file"])
check("refresh reads thin", len(calls) == 1 and calls[0].get("fact_kinds") == "substrate", calls)

from pkg import install
check("substrate_stage still reads a thin record's stage",
      install.substrate_stage(B.records["file"], B) == "landed", B.records["file"]["facts"])

print("plan reads thin: %s" % ("all hold" if all(ROWS) else "%d FAILED" % ROWS.count(False)))
sys.exit(0 if all(ROWS) else 1)
