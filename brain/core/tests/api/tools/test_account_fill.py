"""Offline: no database, no server.
  python3 core/tests/api/tools/test_account_fill.py
A declared tool files what it makes into the CALLER's own account node with {"$account": "<key>"} (mcp.own_keyed):
  * filled with the caller's own node, space_key_id(key_id(me, "account-group:" + me), key), worked out from the caller alone; another
    caller gets its own; the batch runs with it;
  * only as the dst of an `in` link whose src the same call made: as an unlink's dst, a fact's node, a link's src, an edit's id, a
    node's id, any other link kind's dst or an in link from a node the call did not make, refused (403, nothing written); never
    counted as an id the caller sent;
  * never caller-supplied: a {"$account": ...} the caller sends as an input is not filled (and a write step refuses it), an id the
    caller sends never replaces the filled one, and an author's name that is not a literal key ({"$account": {"$in": ...}}) is 400;
  * refused (403 no_account, nothing written) when the caller has no account group, or no node it may see at that key.
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.tools import call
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
    def fetchall(self): return []                  # no operator-vouched node among the ids


class FakeServer:
    Fail = Fail
    AGENT = threading.local()
    seedkeys = keys
    KIND_NAMES = {1: "member", 2: "see", 3: "change", 5: "in"}
    seen = set()                                   # what the caller may see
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

    @classmethod
    def write(cls, me, ops, pre=None, post=None, *, account_folders=()):
        cls.written.append((me, ops))
        return [{"id": "new-1", "rev": 1}, {"ok": True}]


stand_in(FakeServer)
FakeServer.AGENT.rid, FakeServer.AGENT.dry = None, False

ANA, BEN = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"


def own(p, key="items"): return keys.space_key_id(keys.key_id(p, "account-group:" + p), key)
def has_account(p, key="items"): FakeServer.seen |= {(p, keys.key_id(p, "account-group:" + p)), (p, own(p, key))}


SCHEMA = {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]}
FILE = {"id": "t-file", "input_schema": SCHEMA, "calls": [
    {"op": "node", "as": "n", "body": {"kind": "Note", "title": {"$in": "title"}}},
    {"op": "link", "src": "n", "dst": {"$account": "items"}, "kind": "in"}]}


def run(me, tool, args):
    FakeServer.written.clear()
    try: return call.run_declared(me, "file_note", tool, False, args, None), None
    except Fail as f: return None, f


has_account(ANA); has_account(BEN)

# ── the caller's own ─────────────────────────────────────────────────────────────────────────────────────────────────────
ans, f = run(ANA, FILE, {"title": "a"})
w = FakeServer.written
C.add("fills the caller's own: the in link's dst is space_key_id(key_id(me, account-group:me), key)",
      f is None and len(w) == 1 and w[0][0] == ANA and w[0][1][1]["dst"] == own(ANA), (f and f.msg, w))
C.add("the filled node passes step_limits as the caller's own", f is None and ans["results"], f and (f.status, f.msg, f.extra))
ans, f = run(BEN, FILE, {"title": "b"})
C.add("another caller gets its own, never the first one's", f is None and FakeServer.written[0][1][1]["dst"] == own(BEN) != own(ANA),
      FakeServer.written)
C.add("own_keyed is the same derivation sign-in writes the account node at", call.own_keyed(ANA, "items") == own(ANA))
asked = []
real_see = FakeServer.may_see
FakeServer.may_see = classmethod(lambda cls, me, node: asked.append(node) or real_see.__func__(cls, me, node))
run(ANA, dict(FILE, calls=FILE["calls"] + [{"op": "link", "src": "n", "dst": {"$account": "items"}, "kind": "in"}]), {"title": "a"})
FakeServer.may_see = real_see
C.add("one name is worked out once per call", len(asked) == 2, asked)

# ── never caller-supplied ────────────────────────────────────────────────────────────────────────────────────────────────
SLOT = {"id": "t-slot", "input_schema": {"type": "object", "properties": {"where": {}}, "required": ["where"]}, "calls": [
    {"op": "node", "as": "n", "body": {"kind": "Note"}}, {"op": "link", "src": "n", "dst": {"$in": "where"}, "kind": "in"}]}
ans, f = run(ANA, SLOT, {"where": {"$account": "items"}})
C.add("a {$account} the caller sends is not filled: the step refuses it (403), nothing written",
      f is not None and f.status == 403 and not FakeServer.written and any("dst is not a string id" in s for s in f.extra.get("steps", [])),
      f and (f.status, f.extra))
ans, f = run(ANA, dict(FILE, input_schema={"type": "object", "properties": {"title": {"type": "string"}, "items": {"type": "string"}}}),
             {"title": "a", "items": own(BEN)})
C.add("an id the caller sends never replaces the filled one: still the caller's own",
      f is None and FakeServer.written[0][1][1]["dst"] == own(ANA), (f and f.msg, FakeServer.written))
ans, f = run(ANA, SLOT, {"where": own(BEN)})
C.add("another's account node sent as an input is only an id the caller sent (the core judges the caller's rights on it); no $account fills it",
      f is None and FakeServer.written[0][1][1]["dst"] == own(BEN))
for bad, why in (({"$in": "title"}, "an input"), ("Items!", "not a key"), (["items"], "a list")):
    ans, f = run(ANA, dict(FILE, calls=[FILE["calls"][0], dict(FILE["calls"][1], dst={"$account": bad})]), {"title": "items"})
    C.add("the author's name must be a literal key: %s is 400, nothing written" % why,
          f is not None and f.status == 400 and not FakeServer.written, f and (f.status, f.msg))
try: call.fill([{"dst": {"$account": "items"}}], {}, set()); f = None
except Fail as e: f = e
C.add("fill without a running tool's account (no caller) refuses $account", f is not None and f.status == 400)
C.add("$account is a placeholder: judged when the tool runs, not when it is written", call.is_placeholder({"$account": "items"}))

# ── only as the in-dst of a node this call makes ─────────────────────────────────────────────────────────────────────────
ACC = {"$account": "items"}
MADE = {"op": "node", "as": "n", "body": {"kind": "Note", "title": {"$in": "title"}}}
for why, steps in (
        ("an unlink's dst", [MADE, {"op": "unlink", "src": "n", "dst": ACC, "kind": "in"}]),
        ("a fact's node", [MADE, {"op": "fact", "node": ACC, "body": {"kind": "filed"}}]),
        ("a link's src", [MADE, {"op": "link", "src": ACC, "dst": "n", "kind": "in"}]),
        ("an edit's id", [MADE, {"op": "edit", "id": ACC, "rev": 1, "set": {"name": "x"}}]),
        ("a node's id", [{"op": "node", "id": ACC, "body": {"kind": "Note"}}]),
        ("another link kind's dst", [MADE, {"op": "link", "src": "n", "dst": ACC, "kind": 9}]),
        ("an in link from a node the call did not make", [{"op": "link", "src": OTHER_NODE, "dst": ACC, "kind": "in"}])
        if (OTHER_NODE := "44444444-4444-4444-8444-444444444444") else []):
    ans, f = run(ANA, dict(FILE, input_schema=dict(SCHEMA, properties=dict(SCHEMA["properties"], other={"type": "string"})), calls=steps),
                 {"title": "a", "other": OTHER_NODE})
    C.add("$account as %s: refused (403), nothing written" % why,
          f is not None and f.status == 403 and not FakeServer.written and any("$account" in x for x in f.extra.get("steps", [])),
          f and (f.status, f.extra))
ans, f = run(ANA, FILE, {"title": "a"})
C.add("$account as the in-dst of a node this call makes: passes", f is None and FakeServer.written, f and (f.status, f.extra))
C.add("the filled id is never counted as sent (open_ids)", "own" in call.step_limits.__code__.co_varnames
      and call.step_limits(ANA, [{"op": "fact", "node": own(ANA), "body": {}}], {}, False, "t", SCHEMA, [], (), (own(ANA),)) != [])

# ── no account: refused ──────────────────────────────────────────────────────────────────────────────────────────────────
CY = "33333333-3333-4333-8333-333333333333"
ans, f = run(CY, FILE, {"title": "c"})
C.add("no account group: 403 no_account, nothing written", f is not None and f.status == 403 and f.extra.get("reason") == "no_account"
      and not FakeServer.written, f and (f.status, f.msg, f.extra))
FakeServer.seen.add((CY, keys.key_id(CY, "account-group:" + CY)))
ans, f = run(CY, FILE, {"title": "c"})
C.add("an account group with no node at that key: 403 no_account, nothing written",
      f is not None and f.status == 403 and f.extra.get("reason") == "no_account" and not FakeServer.written, f and (f.status, f.msg))
ans, f = run(ANA, dict(FILE, calls=[FILE["calls"][0], dict(FILE["calls"][1], dst={"$account": "other"})]), {"title": "a"})
C.add("a key the caller has no node at: 403, nothing written", f is not None and f.status == 403 and not FakeServer.written)

C.done("account fill (offline)")
