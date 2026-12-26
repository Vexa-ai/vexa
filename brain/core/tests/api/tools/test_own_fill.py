"""Offline: no database, no server.
  python3 core/tests/api/tools/test_own_fill.py
A declared tool names the CALLER's own node it keyed with {"$own": "<key>"} (mcp.own_tool_node), and re-presses a keyed create with
existing: "unend". The database half (end, unend, the same id back, no duplicate) is core/tests/91_tool_own.py.
  * filled with key_id(me, "tool:<this Tool's id>:<key>"): the id a keyed create of this tool (no space) writes for the caller;
    another caller gets its own; another tool gets its own key;
  * only as the id of an end, unend or edit; anywhere else, with a bad key, or sent by the caller: refused, nothing written;
  * a node the caller may not see (none there): 404 not_found, nothing written;
  * existing: only "unend", on a keyed create with no space; the batch is sent without it and its key goes to AGENT.repress
    for that one write only; the Tool node itself is refused when written with a misplaced $own or a bad existing.
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.tools import call
from core.api.tools import problems
from core.tests import client
from core.tests.api.stand_in import stand_in
import os, sys, threading
ROOT = BRAIN

C = client.Checks()


class Fail(Exception):
    def __init__(self, status, msg="", **extra):
        super().__init__(msg)
        self.status, self.msg, self.extra = status, msg, extra


class Cursor:
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, args=()): return self
    def fetchall(self): return []


class FakeServer:
    Fail = Fail
    AGENT = threading.local()
    seedkeys = keys
    KIND_NAMES = {1: "member", 2: "see", 3: "change", 5: "in"}
    seen = set()
    written = []

    @staticmethod
    def kind_named(kind):
        names = {"member": 1, "see": 2, "change": 3, "in": 5}
        if kind in names: return names[kind]
        if type(kind) is int: return kind
        raise Fail(400, "unknown kind")

    @classmethod
    def may_see(cls, me, node): return (me, node) in cls.seen

    @staticmethod
    def tx(me): return Cursor()

    LIMITS = {"now_plus_days": 366, "now_plus_minutes": 60}   # the installed record's

    @classmethod
    def limit(cls, name): return cls.LIMITS[name]

    @classmethod
    def write(cls, me, ops, pre=None, post=None, *, account_folders=()):
        cls.written.append((me, ops, cls.AGENT.repress))
        return [{"id": "x", "rev": 1}]


stand_in(FakeServer)
FakeServer.AGENT.rid, FakeServer.AGENT.dry, FakeServer.AGENT.repress = None, False, frozenset()

ANA, BEN = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
T1, T2 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
NONE = {"type": "object", "properties": {}, "required": []}


def own(p, tid=T1, key="choice"): return keys.key_id(p, "tool:%s:%s" % (tid, key))
def tool(calls, tid=T1, schema=NONE): return {"id": tid, "input_schema": schema, "calls": calls}
def run(me, t, args=None):
    FakeServer.written.clear()
    try: return call.run_declared(me, "t", t, False, args or {}, None), None
    except Fail as f: return None, f


FakeServer.seen |= {(ANA, own(ANA)), (BEN, own(BEN))}
END = tool([{"op": "end", "id": {"$own": "choice"}, "reason": "revoked"}])

# ── the caller's own, this tool's key ───────────────────────────────────────────────────────────────────────────────────
for op in ("end", "unend"):
    a, f = run(ANA, tool([{"op": op, "id": {"$own": "choice"}}]))
    C.add("%s $own:choice: the id is key_id(me, tool:<tool id>:choice)" % op,
          f is None and FakeServer.written[0][1][0]["id"] == own(ANA), (f and (f.status, f.extra), FakeServer.written))
a, f = run(ANA, tool([{"op": "edit", "id": {"$own": "choice"}, "rev": 3, "set": {"says": "no"}}]))
C.add("edit $own:choice: passes, the caller's own node", f is None and FakeServer.written[0][1][0]["id"] == own(ANA), f and f.extra)
a, f = run(BEN, END)
C.add("another caller's $own:choice is THEIR node", f is None and FakeServer.written[0][1][0]["id"] == own(BEN) != own(ANA))
C.add("own_tool_node is the derivation a keyed create of this tool writes at (no space)",
      call.own_tool_node(ANA, T1, "choice") == keys.key_id(ANA, "tool:%s:choice" % T1))
a, f = run(ANA, tool(END["calls"], tid=T2))
C.add("another tool's $own:choice is its own key, never T1's: none there, 404 not_found, nothing written",
      f is not None and f.status == 404 and f.extra.get("reason") == "not_found" and not FakeServer.written, f and (f.status, f.msg))
FakeServer.seen.discard((ANA, own(ANA)))
a, f = run(ANA, END)
C.add("$own with no node there: 404 not_found, nothing written (never a create)",
      f is not None and f.status == 404 and not FakeServer.written, f and (f.status, f.msg))
FakeServer.seen.add((ANA, own(ANA)))

# ── refusals ────────────────────────────────────────────────────────────────────────────────────────────────────────────
OWN = {"$own": "choice"}
MADE = {"op": "node", "as": "n", "body": {"kind": "Note"}}
for why, steps in (("an in link's dst", [MADE, {"op": "link", "src": "n", "dst": OWN, "kind": "in"}]),
                   ("a link's src", [MADE, {"op": "link", "src": OWN, "dst": "n", "kind": 9}]),
                   ("a fact's node", [{"op": "fact", "node": OWN, "body": {}, "source": "t"}]),
                   ("a node's id", [{"op": "node", "id": OWN, "body": {"kind": "Note"}}]),
                   ("inside a body", [{"op": "node", "body": {"kind": "Note", "of": OWN}}]),
                   ("a bad key", [{"op": "end", "id": {"$own": "Choice!"}}]),
                   ("a key from an input", [{"op": "end", "id": {"$own": {"$in": "k"}}}])):
    a, f = run(ANA, tool(steps, schema={"type": "object", "properties": {"k": {"type": "string"}}}), {"k": "choice"})
    C.add("$own as %s: refused (403), nothing written" % why, f is not None and f.status == 403 and not FakeServer.written,
          f and (f.status, f.extra))
a, f = run(ANA, tool([{"op": "end", "id": {"$in": "x"}}], schema={"type": "object", "properties": {"x": {}}}), {"x": OWN})
C.add("a {$own} the caller sends is not filled: refused, nothing written", f is not None and not FakeServer.written, f and f.status)
C.add("an id own_tool_node filled is never counted as sent: as a fact's node, refused by step_limits",
      call.step_limits(ANA, [{"op": "fact", "node": own(ANA), "body": {}}], {}, False, T1, NONE, [], (), (), (own(ANA),)) != [])

# ── existing: "unend" ───────────────────────────────────────────────────────────────────────────────────────────────────
KEY = "tool:%s:choice" % T1
a, f = run(ANA, tool([{"op": "node", "as": "c", "key": KEY, "body": {"kind": "Note"}, "existing": "unend"}]))
w = FakeServer.written
C.add("existing unend: the batch goes without the field, its key in AGENT.repress for that write",
      f is None and "existing" not in w[0][1][0] and w[0][2] == frozenset({KEY}), (f and f.extra, w))
C.add("AGENT.repress is empty again after the call", FakeServer.AGENT.repress == frozenset())
a, f = run(ANA, tool([{"op": "node", "as": "c", "key": KEY, "body": {"kind": "Note"}}]))
C.add("a keyed create without existing: nothing in AGENT.repress (Existing as before)", f is None and FakeServer.written[0][2] == frozenset())
for why, step in (("keep", {"op": "node", "key": KEY, "body": {}, "existing": "keep"}),
                  ("true", {"op": "node", "key": KEY, "body": {}, "existing": True}),
                  ("no key", {"op": "node", "body": {}, "existing": "unend"}),
                  ("a space", {"op": "node", "key": KEY, "space": ANA, "body": {}, "existing": "unend"}),
                  ("on an end", {"op": "end", "id": OWN, "existing": "unend"}),
                  ("another tool's key", {"op": "node", "key": "tool:%s:choice" % T2, "body": {}, "existing": "unend"})):
    a, f = run(ANA, tool([step]))
    C.add("existing refused: %s (403, nothing written)" % why, f is not None and f.status == 403 and not FakeServer.written,
          f and (f.status, f.extra))

# ── when the Tool node is written ───────────────────────────────────────────────────────────────────────────────────────
ok = lambda calls: problems.own_step_problems(calls) == []
C.add("written: end, unend and edit with $own, and a keyed create with existing unend, are fine",
      ok([{"op": "end", "id": OWN}, {"op": "unend", "id": OWN}, {"op": "edit", "id": OWN, "rev": 1, "set": {}},
          {"op": "node", "key": KEY, "body": {}, "existing": "unend"}]))
C.add("written: $own as an in dst, a bad key, existing keep: each a problem",
      all(not ok(c) for c in ([MADE, {"op": "link", "src": "n", "dst": OWN, "kind": "in"}], [{"op": "end", "id": {"$own": "A"}}],
                              [{"op": "node", "key": KEY, "body": {}, "existing": "keep"}])))
C.add("$own is a placeholder (judged when the tool runs)", call.is_placeholder(OWN))
C.add("written: $in anywhere, $open id/rev, $account as an in link's dst are fine (the whole step, toolstep.v1)",
      ok([{"op": "node", "as": "n", "body": {"title": {"$in": "t"}}}, {"op": "edit", "id": {"$open": "id"}, "rev": {"$open": "rev"}},
          {"op": "link", "src": "n", "dst": {"$account": "items"}, "kind": "in"}]))
C.add("written: $in naming no input, $open naming a field, $account as a fact's node, a placeholder with two fields: each a problem",
      all(problems.tool_step_problems(c) for c in ([{"op": "node", "body": {"t": {"$in": 3}}}], [{"op": "edit", "id": {"$open": "body"}}],
          [{"op": "fact", "node": {"$account": "items"}}], [{"op": "end", "id": {"$own": "k", "x": 1}}])))

# ── now: {"now": "time"} and {"now": "time", "plus_minutes": N} in a tool step, the server's own clock ──────────
import datetime
P = lambda t: datetime.datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
UTC = lambda: datetime.datetime.now(datetime.timezone.utc)
t0 = UTC()
a, f = run(ANA, tool([{"op": "node", "body": {"kind": "Note", "at": {"now": "time"}, "until": {"now": "time", "plus_minutes": 15},
                                              "far": [{"now": "time", "plus_days": 2}]}}]))
b = FakeServer.written[0][1][0]["body"] if FakeServer.written else {}
C.add("a tool step stamps now: at is the server's time, RFC 3339 UTC to the second",
      f is None and isinstance(b.get("at"), str) and abs((P(b["at"]) - t0).total_seconds()) <= 2, (f and (f.status, f.msg), b))
C.add("plus_minutes 15 is that time 15 minutes ahead; plus_days 2 inside a list is 2 days ahead",
      f is None and abs((P(b["until"]) - P(b["at"])).total_seconds() - 900) <= 2 and abs((P(b["far"][0]) - P(b["at"])).total_seconds() - 2 * 86400) <= 2, b)
a, f = run(ANA, tool([{"op": "node", "body": {"kind": "Note", "until": {"now": "time", "plus_minutes": 61}}}]))
C.add("plus_minutes above the record's now_plus_minutes (60): 400, nothing written",
      f is not None and f.status == 400 and "now_plus_minutes" in str(f) and not FakeServer.written, f and (f.status, str(f)))
a, f = run(ANA, tool([{"op": "node", "body": {"kind": "Note", "until": {"now": "time", "plus_days": 1, "plus_minutes": 5}}}]))
C.add("plus_days with plus_minutes: 400, nothing written", f is not None and f.status == 400 and not FakeServer.written, f and (f.status, str(f)))
IN = {"type": "object", "properties": {"at": {}}}
for sent in ({"now": "time"}, {"now": "time", "plus_minutes": 5}):
    a, f = run(ANA, tool([{"op": "node", "body": {"kind": "Note", "at": {"$in": "at"}}}], schema=IN), {"at": sent})
    C.add("a {now} the caller sends (%s) is data, never the clock: written as sent" % sent,
          f is None and FakeServer.written and FakeServer.written[0][1][0]["body"]["at"] == sent, (f and (f.status, f.msg), FakeServer.written))
C.add("written: now and now with plus_minutes or plus_days are fine; both plus, plus 0, plus not a whole number: each a problem",
      problems.tool_step_problems([{"op": "node", "body": {"a": {"now": "time"}, "b": {"now": "time", "plus_minutes": 1}, "c": {"now": "time", "plus_days": 3}}}]) == []
      and all(problems.tool_step_problems([{"op": "node", "body": {"a": x}}]) for x in (
          {"now": "time", "plus_days": 1, "plus_minutes": 1}, {"now": "time", "plus_minutes": 0}, {"now": "time", "plus_minutes": "5"})))
C.add("written: an object with a now field that is no clock value is plain data, no problem",
      all(problems.tool_step_problems([{"op": "node", "body": {"a": x}}]) == [] for x in (
          {"now": "today"}, {"now": "time", "extra": 1}, {"now": {"$in": "x"}}, {"now": 5, "plus_minutes": 1})))
# Objectives' set_target (brain/packages/3_objectives): its edit sets a field named now from an input; it stays data
ST_SCHEMA = {"type": "object", "properties": {"id": {}, "rev": {}, "target": {}, "now": {}, "start": {}}}
ST = tool([{"op": "edit", "id": {"$in": "id"}, "rev": {"$in": "rev"},
            "set": {"target": {"$in": "target"}, "now": {"$in": "now"}, "start": {"$in": "start"}, "other": {"now": "time", "extra": 1}}}], schema=ST_SCHEMA)
NOWQ = {"kind": "Payment", "time": "at", "hours": 720, "sum": "amount"}
C.add("set_target's step shape passes the write check", problems.tool_step_problems(ST["calls"]) == [] and problems.own_step_problems(ST["calls"]) == [])
a, f = run(ANA, ST, {"id": "x", "rev": 1, "target": {"value": 2}, "now": NOWQ, "start": {"value": 1}})
sent = FakeServer.written[0][1][0].get("set", {}) if FakeServer.written else {}
C.add("set_target's step runs: set.now is the caller's input, {now: time, extra: 1} is written as it is",
      f is None and sent.get("now") == NOWQ and sent.get("other") == {"now": "time", "extra": 1}, (f and (f.status, str(f)), sent))
FakeServer.LIMITS = dict(FakeServer.LIMITS, now_plus_minutes=10 ** 7, now_plus_days=10 ** 4)   # a top raised past what a time can reach
for x in ({"now": "time", "plus_minutes": 527041}, {"now": "time", "plus_days": 367}):
    a, f = run(ANA, tool([{"op": "node", "body": {"kind": "Note", "until": x}}]))
    C.add("%s under a raised top: 400, nothing written (never null)" % x, f is not None and f.status == 400 and not FakeServer.written, f and (f.status, str(f)))
a, f = run(ANA, tool([{"op": "node", "body": {"kind": "Note", "until": {"now": "time", "plus_minutes": 527040}}}]))
C.add("plus_minutes 527040 (366 days) under a raised top is a time", f is None and isinstance(FakeServer.written[0][1][0]["body"]["until"], str), f and (f.status, str(f)))
FakeServer.LIMITS = {"now_plus_days": 366, "now_plus_minutes": 60}
C.add("a tool with no now value reads no limit", call.fill_now([{"op": "get", "id": "x"}]) == [{"op": "get", "id": "x"}])

C.done("own fill (offline)")
