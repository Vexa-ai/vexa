"""Offline: no database, no server.
  python3 core/tests/api/tools/test_keyed_create.py
A declared tool's create may be keyed by the call's inputs (toolstep.v1 input_key, mcp.keyed_by_inputs):
key {"args": [...]} and/or {"field": {"arg": <an input naming a record>, "path": <a field of it>}}.
  * the key text is "tool:<this Tool's id>:" + sha256 of the canonical JSON of what it names, in the caller's own key space;
  * the same inputs make one record: a repeat answers that record ({id, rev, existing: true}) and the whole call writes nothing;
  * other inputs make another record; another caller's same inputs make that caller's own record;
  * a field is read AS THE CALLER: a record it may not see is 404 not_found, nothing written; a record without it is 400;
  * a fixed own key (a text) is unchanged; a Tool whose input key names an input it does not declare is refused when written.
The stand-in core below answers a keyed create as server.op_node does: a key already there raises Existing and the whole batch
applies nothing (server.write answers [that record]).
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.tools import call
from core.api.tools import input_keys
from core.api.tools import problems
from core.api.tools import session
from core.tests import client
from core.tests.api.stand_in import stand_in
import hashlib, json, os, sys, threading, uuid
ROOT = BRAIN

C = client.Checks()


class Fail(Exception):
    def __init__(self, status, msg="", **extra):
        super().__init__(msg)
        self.status, self.msg, self.extra = status, msg, extra


class Cursor:
    """the caller's reads: OPEN_NODE answers a record only when the caller may see it (core_may_see)"""
    def __init__(self, me): self.me, self.row = me, None
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, args=()):
        self.row = None
        if sql == session.OPEN_NODE and (self.me, args[0]) in FakeServer.seen and args[0] in FakeServer.records:
            self.row = (args[0], 1, json.dumps(FakeServer.records[args[0]]), True)
        return self
    def fetchone(self): return self.row
    def fetchall(self): return []


class FakeServer:
    Fail = Fail
    AGENT = threading.local()
    seedkeys = keys
    KIND_NAMES = {1: "member", 2: "see", 3: "change", 5: "in"}
    seen = set()          # (caller, node) the caller may see
    records = {}          # node id -> body (records an input may name)
    keyed = {}            # node id -> body: what keyed creates made, in each caller's own key space
    applied = []          # every op that applied, across calls

    @staticmethod
    def U(x, what="id"):
        try: return str(uuid.UUID(str(x)))
        except Exception: raise Fail(400, "%s is not a uuid" % what) from None

    @staticmethod
    def kind_named(kind):
        names = {"member": 1, "see": 2, "change": 3, "in": 5}
        if kind in names: return names[kind]
        if type(kind) is int: return kind
        raise Fail(400, "unknown kind")

    @classmethod
    def may_see(cls, me, node): return (me, node) in cls.seen

    @staticmethod
    def tx(me): return Cursor(me)

    @classmethod
    def write(cls, me, ops, pre=None, post=None, *, account_folders=()):
        out, made = [], {}
        for a in ops:                                    # one transaction: all or none
            if a.get("op") == "node" and a.get("key") is not None:
                nid = keys.key_id(me, a["key"])
                if nid in cls.keyed:                     # server.Existing: the whole batch applies nothing
                    return [{"id": nid, "rev": 1, "existing": True}]
                made[nid] = a.get("body"); out.append({"id": nid, "rev": 1})
            else:
                out.append({"ok": True})
        cls.keyed.update(made); cls.applied += ops
        return out


stand_in(FakeServer)
FakeServer.AGENT.rid, FakeServer.AGENT.dry, FakeServer.AGENT.repress = None, False, frozenset()

ANA, BEN = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
T1 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
R1, R2, R3 = "c1c1c1c1-0000-4000-8000-000000000001", "c1c1c1c1-0000-4000-8000-000000000002", "c1c1c1c1-0000-4000-8000-000000000003"
SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "integer"}, "of": {"type": "string"},
                                           "note": {"type": "string"}}}
FakeServer.records.update({R1: {"kind": "Thing", "url": "https://m/1", "at": {"day": "mon"}},
                           R2: {"kind": "Thing", "url": "https://m/1"},          # another record, the same url
                           R3: {"kind": "Thing", "url": "https://m/3"}})
FakeServer.seen |= {(ANA, R1), (ANA, R2), (BEN, R1)}                              # no one sees it; BEN does not see R2


def tool(key, more=(), schema=SCHEMA):
    return {"id": T1, "input_schema": schema,
            "calls": [{"op": "node", "as": "c", "key": key, "body": {"kind": "Thing", "note": {"$in": "note"}}}] + list(more)}


def run(me, t, args):
    before = len(FakeServer.applied)
    try: a = call.run_declared(me, "t", t, False, dict(args), None); f = None
    except Fail as e: a, f = None, e
    return a, f, FakeServer.applied[before:]


def text(read): return "tool:%s:%s" % (T1, hashlib.sha256(json.dumps(read, sort_keys=True, separators=(",", ":")).encode()).hexdigest())


ARGS = tool({"args": ["a", "b"]}, more=[{"op": "fact", "node": "c", "body": {"kind": "said"}, "source": "t"}])

# ── args: the same inputs make one record ──────────────────────────────────────────────────────────────────────────────
a1, f1, w1 = run(ANA, ARGS, {"a": "x", "b": 1, "note": "first"})
first = a1["results"][0]["id"] if a1 else None
C.add("args: the first call makes the record, at key_id(caller, tool:<id>:sha256 of {args: [x, 1]})",
      f1 is None and first == keys.key_id(ANA, text({"args": ["x", 1]})) and len(w1) == 2 and w1[0]["key"] == text({"args": ["x", 1]}),
      (f1 and (f1.status, f1.msg, f1.extra), a1))
a2, f2, w2 = run(ANA, ARGS, {"a": "x", "b": 1, "note": "second"})
C.add("args: the same inputs again answer that record (existing) and write nothing at all: no edit, no fact",
      f2 is None and a2["results"] == [{"id": first, "rev": 1, "existing": True}] and w2 == [] and FakeServer.keyed[first]["note"] == "first",
      (f2 and f2.msg, a2, w2))
a3, f3, w3 = run(ANA, ARGS, {"a": "x", "b": 2, "note": "third"})
C.add("args: other inputs make a second record", f3 is None and a3["results"][0]["id"] not in (None, first) and len(w3) == 2, a3)
a4, f4, _ = run(ANA, ARGS, {"b": 1, "a": "x", "note": "fourth"})
C.add("args: the order the caller sends them in does not matter (the order the key names does)",
      f4 is None and a4["results"][0] == {"id": first, "rev": 1, "existing": True}, a4)
a5, f5, w5 = run(BEN, ARGS, {"a": "x", "b": 1, "note": "ben"})
C.add("args: another caller's same inputs make THEIR own record (the caller's own key space)",
      f5 is None and a5["results"][0]["id"] == keys.key_id(BEN, text({"args": ["x", 1]})) != first and len(w5) == 2, a5)
a6, f6, _ = run(ANA, tool({"args": ["a", "b"]}, more=[{"op": "fact", "node": "c", "body": {}, "source": "t"}]),
                {"a": "y", "note": "n"})
C.add("args: an input not sent counts as null in the key", f6 is None and a6["results"][0]["id"] == keys.key_id(ANA, text({"args": ["y", None]})), a6)
_, f8, w8 = run(ANA, tool({"args": ["a"]}), {"a": "tool:%s:choice" % T1, "note": "n"})
C.add("args: a value that looks like a key is hashed, never the key itself",
      f8 is None and w8 and w8[0]["key"] == text({"args": ["tool:%s:choice" % T1]}), w8)

UP = "C1C1C1C1-0000-4000-8000-0000000000AB"
_, f9, w9 = run(ANA, tool({"args": ["a"]}), {"a": UP, "note": "n"})
a10, f10, w10 = run(ANA, tool({"args": ["a"]}), {"a": UP.lower(), "note": "n"})
C.add("args: a record's id in upper case and in lower case is ONE key (lowercase, as the core writes ids): the second writes nothing",
      f9 is None and f10 is None and w9 and w9[0]["key"] == text({"args": [UP.lower()]}) and w10 == []
      and a10["results"][0].get("existing") is True, (f9 and f9.msg, w9, a10))
_, f11, w11 = run(ANA, tool({"args": ["a"]}), {"a": "Hello World", "note": "n"})
_, f12, w12 = run(ANA, tool({"args": ["a"]}), {"a": "hello world", "note": "n"})
C.add("args: a value that is not an id stays byte for byte: other case, another record",
      f11 is None and f12 is None and w11 and w12 and w11[0]["key"] == text({"args": ["Hello World"]}) != w12[0]["key"], (w11, w12))
_, f13, w13 = run(ANA, tool({"args": ["a"]}), {"a": UP.replace("-", ""), "note": "n"})
C.add("args: a 32-hex text without dashes is not an id: kept as sent", f13 is None and w13 and w13[0]["key"] == text({"args": [UP.replace("-", "")]}), w13)
C.add("the path rule is read from toolstep.schema.json (one source)",
      input_keys.INPUT_KEY_PATH.pattern == json.load(open(input_keys.TOOL_SCHEMA))["$defs"]["create"]["then"]["properties"]["key"]["properties"]["field"]["properties"]["path"]["pattern"])

S2 = "a\udc80b"                                                                   # a lone surrogate, as JSON can carry it
try:
    _, f14, w14 = run(ANA, tool({"args": ["a"]}), {"a": S2, "note": "n"}); boom = None
except Exception as e:                                                             # anything but a Fail would be a 500
    f14, w14, boom = None, [], e
C.add("args: a lone surrogate has one stable ASCII key (\\udc80), never a 500",
      boom is None and f14 is None and w14 and w14[0]["key"] == "tool:%s:%s" % (T1, hashlib.sha256(b'{"args":["a\\udc80b"]}').hexdigest()),
      (boom, f14 and f14.msg, w14))
_, f15, w15 = run(ANA, tool({"args": ["a"]}), {"a": "caf\u00e9", "note": "n"})
C.add("args: a non-ASCII text goes in as its \\u escape (ensure_ascii)",
      f15 is None and w15 and w15[0]["key"] == "tool:%s:%s" % (T1, hashlib.sha256(b'{"args":["caf\\u00e9"]}').hexdigest()), w15)

# ── S1: input-key-ness is the author's, decided before fill ─────────────────────────────────────────────────────────────
FROM_IN = {"id": T1, "input_schema": {"type": "object", "properties": {"k": {}, "a": {"type": "string"}}},
           "calls": [{"op": "node", "as": "c", "key": {"$in": "k"}, "body": {"kind": "Thing"}}]}
for why, sent in (("args", {"args": ["a"]}), ("field", {"field": {"arg": "a", "path": "url"}}),
                  ("a malformed one", {"args": 5, "field": "x"}), ("another object", {"x": 1})):
    try:
        _, f, w = run(ANA, FROM_IN, {"k": sent, "a": R1}); boom = None
    except Exception as e:
        f, w, boom = None, [], e
    C.add("a key from $in that the caller sends as %s: not a key of inputs, refused 403 as a key that is not text, nothing written" % why,
          boom is None and f is not None and f.status == 403 and w == [], (boom, f and (f.status, f.extra)))
_, f, w = run(ANA, FROM_IN, {"k": "tool:%s:mine" % T1, "a": "x"})
C.add("a key from $in that the caller sends as text: as before (the tool's own prefix)", f is None and w and w[0]["key"] == "tool:%s:mine" % T1, f and f.extra)

# ── field: read as the caller ─────────────────────────────────────────────────────────────────────────────────────────
FIELD = tool({"field": {"arg": "of", "path": "url"}})
b1, g1, v1 = run(ANA, FIELD, {"of": R1, "note": "n"})
by_url = keys.key_id(ANA, text({"field": "https://m/1"}))
C.add("field: the key is the sha256 of the named field of the record the input names", g1 is None and b1["results"][0]["id"] == by_url, (g1 and g1.msg, b1))
b2, g2, v2 = run(ANA, FIELD, {"of": R2, "note": "n"})
C.add("field: another record with the same field value answers the same record, nothing written",
      g2 is None and b2["results"] == [{"id": by_url, "rev": 1, "existing": True}] and v2 == [], b2)
b3, g3, v3 = run(ANA, FIELD, {"of": R3, "note": "n"})
C.add("field: a record the caller may not see is refused 404 not_found, nothing written",
      g3 is not None and g3.status == 404 and g3.extra.get("reason") == "not_found" and v3 == [], g3 and (g3.status, g3.msg))
b4, g4, v4 = run(BEN, FIELD, {"of": R2, "note": "n"})
C.add("field: one another caller sees but this caller does not: refused the same way, nothing written",
      g4 is not None and g4.status == 404 and v4 == [], g4 and g4.status)
b5, g5, v5 = run(ANA, FIELD, {"of": "c1c1c1c1-0000-4000-8000-0000000000ff", "note": "n"})
C.add("field: no such record: the same 404 as one not seen", g5 is not None and g5.status == 404 and v5 == [], g5 and g5.status)
b6, g6, v6 = run(ANA, tool({"field": {"arg": "of", "path": "title"}}), {"of": R1, "note": "n"})
C.add("field: a record without that field is refused 400, nothing written", g6 is not None and g6.status == 400 and v6 == [], g6 and g6.status)
b7, g7, v7 = run(ANA, tool({"field": {"arg": "of", "path": "url"}}), {"of": "not-an-id", "note": "n"})
C.add("field: an input that is not a record's id is refused 400", g7 is not None and g7.status == 400 and v7 == [], g7 and g7.status)
b8, g8, _ = run(ANA, tool({"args": ["a"], "field": {"arg": "of", "path": "at.day"}}), {"a": "x", "of": R1, "note": "n"})
C.add("args and field, a dotted path: the key hashes {args, field} together",
      g8 is None and b8["results"][0]["id"] == keys.key_id(ANA, text({"args": ["x"], "field": "mon"})), (g8 and g8.msg, b8))

# ── a fixed own key is unchanged ─────────────────────────────────────────────────────────────────────────────────────────
FIXED = "tool:%s:choice" % T1
c1, h1, x1 = run(ANA, tool(FIXED), {"note": "n"})
C.add("a fixed own key (a text) goes to the core as written", h1 is None and x1 and x1[0]["key"] == FIXED and c1["results"][0]["id"] == keys.key_id(ANA, FIXED))
c2, h2, x2 = run(ANA, tool(FIXED), {"note": "n"})
C.add("a fixed own key's repeat answers existing as before", h2 is None and c2["results"][0].get("existing") is True and x2 == [], c2)

# ── refusals: when the Tool is written and when it runs ──────────────────────────────────────────────────────────────────
bad = lambda key, schema=SCHEMA: problems.problems_in_tool(tool(key, schema=schema))
C.add("written: args and field naming declared inputs are fine",
      bad({"args": ["a", "b"]}) == [] and bad({"field": {"arg": "of", "path": "url"}}) == [], (bad({"args": ["a", "b"]}),))
C.add("written: args naming an input the tool does not declare is a problem", any("not one of the tool's inputs" in p for p in bad({"args": ["zz"]})))
C.add("written: field's arg an integer input (not a record's id) is a problem", any("naming a record" in p for p in bad({"field": {"arg": "b", "path": "url"}})))
C.add("written: field's arg not declared is a problem", any("naming a record" in p for p in bad({"field": {"arg": "zz", "path": "url"}})))
for why, step in (("with existing", {"op": "node", "key": {"args": ["a"]}, "body": {}, "existing": "unend"}),
                  ("in a space", {"op": "node", "key": {"args": ["a"]}, "space": R1, "body": {}}),
                  ("on an end", {"op": "end", "id": R1, "key": {"args": ["a"]}}),
                  ("another part", {"op": "node", "key": {"args": ["a"], "own": "x"}, "body": {}}),
                  ("a path that is not a field", {"op": "node", "key": {"field": {"arg": "of", "path": "a b"}}, "body": {}})):
    C.add("written: a key of inputs %s is a problem" % why, problems.tool_step_problems([step]) != [])
    _, f, w = run(ANA, {"id": T1, "input_schema": SCHEMA, "calls": [step]}, {"a": "x", "of": R1})
    C.add("runs: a key of inputs %s is refused 403, nothing written" % why, f is not None and f.status == 403 and w == [], f and (f.status, f.extra))
_, f, w = run(ANA, tool({"args": ["zz"]}), {"note": "n"})
C.add("runs: a Tool written before (args naming no input) is refused 403, nothing written", f is not None and f.status == 403 and w == [], f and f.extra)

C.done("keyed create (offline)")
