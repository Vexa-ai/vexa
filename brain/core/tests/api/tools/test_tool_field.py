"""Offline: no database, no server. A declared tool's edit step computes what it writes and checks from the record
it edits (core/api/language/computed_fields.py):
  python3 core/tests/api/tools/test_tool_field.py
  * when the Tool is written (toolsession.tool_step_problems): an op tree of the automations' op set and {"$field": "<f>"} stand in an
    edit's set, a patch entry's set or is, and a check {check, say}; $field anywhere else, with a path or a hop, an op tree past the
    guard (9 deep, 65 nodes), get, or a check that computes nothing are refused;
  * as the tool runs (mcp.call_tool -> server.op_edit): the motivating edit_section(section, old_text, new_text) replaces old_text in
    the section's own text, guarded so old_text occurs there exactly once; the guard refuses with its declared words and no field
    value; $field reads the body at the revision the edit names (a stale rev is refused before anything computes); a missing field
    reads null; a caller's op-shaped input is data; a tree past the cost budget does not compute and refuses; the batch door, with no
    declared tool, writes an op-shaped value as data, as before."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import computed_fields
from core.api.language.ops import bounds
from core.api.records import batch
from core.api.records import operations
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.tools import call as tools_call
from core.api.tools import declared_tools
from core.api.tools import problems
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import importlib.abc, importlib.machinery, json, os, sys, types


class _Stub(importlib.abc.MetaPathFinder, importlib.abc.Loader):   # as test_tool_door.py: server.py loads with no database driver
    ROOTS = ("psycopg", "psycopg_pool", "cryptography")
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] not in self.ROOTS: return None
        if importlib.machinery.PathFinder.find_spec(name.split(".")[0]) is not None: return None
        return importlib.machinery.ModuleSpec(name, self, is_package=True)
    def create_module(self, spec):
        m = types.ModuleType(spec.name); m.__path__ = []; m.__getattr__ = lambda a: type(a, (Exception,), {}); return m
    def exec_module(self, m): pass


sys.meta_path.append(_Stub())
os.environ.setdefault("BRAIN_OPERATOR", "00000000-0000-0000-0000-000000000000")

C = client.Checks()
op = lambda n, *a: {"op": n, "args": list(a)}
F = {"$field": "text"}
ME, SEC, TID = "11111111-1111-4111-8111-111111111111", "33333333-3333-4333-8333-333333333333", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
ONCE = "old_text must occur exactly once in the section"
EDIT = {"op": "edit", "id": {"$in": "section"}, "rev": {"$in": "rev"},
        "patch": [{"check": op("eq", op("len", op("split", F, {"$in": "old_text"})), 2), "say": ONCE}],
        "set": {"text": op("replace", F, {"$in": "old_text"}, {"$in": "new_text"})}}
probs = lambda step: problems.tool_step_problems([step])

# ---- 1. when the Tool is written ----------------------------------------------------------------------------------------------------
C.add("1 the one-occurrence substring edit is accepted", probs(EDIT) == [], probs(EDIT))
C.add("1 a computed is and a bare $field set value are accepted",
      probs(dict(EDIT, patch=[{"path": ["state"], "is": op("lower", {"$field": "state"})}], set={"before": F})) == [])
for why, step in (
        ("$field on a non-target (a fact on another record)", {"op": "fact", "node": {"$in": "other"}, "body": {"kind": "Note", "t": F}}),
        ("$field in a create's body", {"op": "node", "as": "n", "body": {"kind": "Note", "t": op("concat", F, "!")}}),
        ("$field with a dotted path", dict(EDIT, set={"text": op("concat", {"$field": "meta.text"}, "!")})),
        ("$field with a link hop", dict(EDIT, set={"text": {"$field": "links.about.text"}})),
        ("$field with a second key", dict(EDIT, set={"text": op("concat", {"$field": "text", "of": {"$in": "other"}}, "!")})),
        ("$field inside a plain object of a set value", dict(EDIT, set={"copy": {"text": F}})),
        ("$field inside a literal arg of a tree", dict(EDIT, set={"t": op("first", [F])})),
        ("an op tree 9 ops deep (past the cost guard)", dict(EDIT, set={"text": __import__("functools").reduce(lambda t, _: op("trim", t), range(9), F)})),
        ("an op tree of 65 nodes (past the cost guard)", dict(EDIT, set={"text": op("concat", *([F] * 64))})),
        ("an op outside the fixed set", dict(EDIT, set={"text": op("eval", F)})),
        ("get (an automation's run, not the target)", dict(EDIT, set={"text": op("get", "record.text")})),
        ("a check that is no op tree", dict(EDIT, patch=[{"check": True}])),
        ("a check with a third key", dict(EDIT, patch=[{"check": op("eq", F, "x"), "say": "s", "path": ["text"]}])),
        ("a check's say past 200 characters", dict(EDIT, patch=[{"check": op("eq", F, "x"), "say": "s" * 201}]))):
    C.add("1 refused: " + why, probs(step) != [], probs(step))
C.add("1 an op-shaped value outside an edit's places stays data (no check)", probs({"op": "node", "as": "n", "body": {"kind": "N", "v": op("nope")}}) == [])

# ---- 2. as the tool runs: mcp.call_tool binds, server.op_edit computes at the edit's revision ------------------------------------
STORE = {"body": json.dumps({"kind": "Section", "text": "alpha beta gamma", "state": "Open"}), "rev": 4}
SENT = []


class Cur:
    def __init__(c): c.rowcount = 0
    def execute(c, sql, args=()):
        c.sql = sql
        if sql.startswith("UPDATE node"):
            if STORE["rev"] + 1 != args[1]: raise errors.Fail(409, "stale", reason="stale_revision")     # 06-rules node_edit, in short
            STORE.update(body=args[0], rev=args[1]); c.rowcount = 1
        return c
    def fetchone(c): return (STORE["body"], STORE["rev"], True) if c.sql.startswith("SELECT body, rev") else None


def write(me, ops, pre=None, post=None, rid=None, dry=False, sent=None, make=None, *, account_folders=()):
    SENT.append(ops)
    cur = Cur()
    return [operations.op_edit(cur, a, {})[0] for a in ops]


TOOL = {"kind": "Tool", "name": "edit_section", "id": TID, "rev": 1, "vouched": False, "calls": [EDIT],
        "input_schema": {"type": "object", "properties": {"section": {"type": "string"}, "rev": {"type": "integer"},
                         "old_text": {"type": "string"}, "new_text": {}}, "required": ["section", "rev", "old_text", "new_text"],
                         "additionalProperties": False}}
declared_tools.declared = lambda me, coll=None: {"edit_section": (TOOL, "cccccccc-cccc-4ccc-8ccc-cccccccccccc", False)}
class _Tx:                                    # step_limits' read of operator-vouched ids: none here
    def __enter__(t): return t
    def __exit__(t, *a): return False
    def execute(t, sql, args=()): return t
    def fetchall(t): return []


batch.write, context.AGENT.repress, transaction.tx = write, frozenset(), lambda me: _Tx()


def call(old, new, rev=None):
    try: return 200, tools_call.call_tool(ME, "edit_section", {"section": SEC, "rev": STORE["rev"] if rev is None else rev, "old_text": old, "new_text": new})
    except errors.Fail as e: return e.status, {"msg": e.msg, **e.extra}


text = lambda: json.loads(STORE["body"]).get("text")
st, r = call("beta", "BETA")
C.add("2 one occurrence: replaced, rev 5", st == 200 and text() == "alpha BETA gamma" and STORE["rev"] == 5, (st, r, STORE))
bound = SENT[-1][0]
C.add("2 the batch carries the computed places as Computed objects, inputs filled into the tree",
      isinstance(bound["set"]["text"], computed_fields.Computed) and bound["set"]["text"].tree["args"][1:] == ["beta", "BETA"]
      and isinstance(bound["patch"][0]["check"], computed_fields.Computed), bound)
C.add("2 the other fields keep their bytes", json.loads(STORE["body"])["state"] == "Open")

STORE["body"] = json.dumps({"kind": "Section", "text": "x and x", "state": "Open"}); before = dict(STORE)
st, r = call("x", "y")
C.add("2 two occurrences: 409 guard_failed with the declared words, nothing written",
      st == 409 and r.get("reason") == "guard_failed" and r["msg"] == ONCE and STORE == before, (st, r))
st, r = call("zzz", "y")
C.add("2 no occurrence: 409 guard_failed, nothing written", st == 409 and r.get("reason") == "guard_failed" and STORE == before, (st, r))
C.add("2 the refusal names no value of the field", "x and x" not in json.dumps(r), r)

st, r = call("x", "y", rev=STORE["rev"] - 1)
C.add("2 a stale rev is refused 409 stale_revision before anything computes", st == 409 and r.get("reason") == "stale_revision" and STORE == before, (st, r))

STORE["body"] = json.dumps({"kind": "Section", "text": "keep a here"}); STORE["rev"] = 9
st, r = call("a", {"op": "upper", "args": ["z"]})
C.add("2 a caller's op-shaped input is data: replace with a non-text is absent, refused value_absent",
      st == 409 and r.get("reason") == "value_absent" and text() == "keep a here", (st, r))

STORE["body"] = json.dumps({"kind": "Section"}); STORE["rev"] = 2
st, r = call("a", "b")
C.add("2 a missing field reads null: split(null) does not compute, the guard is not met", st == 409 and r.get("reason") == "guard_failed", (st, r))

# the revision the edit computes from is the one it writes over: a body changed between read and UPDATE is refused by the UPDATE
STORE["body"] = json.dumps({"kind": "Section", "text": "one two"}); STORE["rev"] = 3
real_read = operations.read_at
def racing(c, nid, a):
    got = real_read(c, nid, a); STORE["rev"] += 1; return got     # someone else's edit commits right after the read
operations.read_at = racing
st, r = call("two", "2", rev=3)
operations.read_at = real_read
C.add("2 a write that moves the revision after the read is refused (stale), nothing of the old read is written",
      st == 409 and text() == "one two", (st, r))

# ---- 3. the cost budget at run time, and the batch door ---------------------------------------------------------------------------
big = computed_fields.Computed(op("len", op("split", F, " ")), "set n")
ok, _ = big.value({"text": " " * (bounds.STR_TOP + 1)})
C.add("3 a value past the op set's guard does not compute", not ok)
fail = lambda st, m, why: (_ for _ in ()).throw(errors.Fail(st, m, reason=why))
try:
    computed_fields.resolved({"op": "edit", "set": {"n": big}}, json.dumps({"text": " " * (bounds.STR_TOP + 1)}), fail); got = None
except errors.Fail as e: got = e.extra.get("reason")
C.add("3 a set value that does not compute refuses value_absent", got == "value_absent", got)

STORE["body"] = json.dumps({"kind": "Section", "text": "t"}); STORE["rev"] = 1
out = operations.op_edit(Cur(), {"op": "edit", "id": SEC, "rev": 1, "set": {"v": op("upper", F)}}, {})
C.add("3 the batch door (no declared tool) writes an op-shaped value as data, as before",
      out[0]["rev"] == 2 and json.loads(STORE["body"])["v"] == op("upper", F), STORE)
try: operations.op_edit(Cur(), {"op": "edit", "id": SEC, "rev": 2, "patch": [{"check": op("eq", 1, 1)}]}, {}); got = None
except errors.Fail as e: got = e.status
C.add("3 a check entry sent to the batch door is refused 400", got == 400, got)

C.done("tool field (offline)")
