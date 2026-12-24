"""The parts of the dynamic tool list that decide, offline: no database, no server.
  python3 core/tests/api/tools/test_session.py
It checks, against a table of cases:
  * failed_check: tool × open node × the caller's right to change it -> offered, or the name of the first check that fails;
  * problems_in_tool: what is refused when a Tool node is written (mixed reads and writes, a read tool that grants, signs or
    erases, in a tool with on an edit of a node other than the open one or without its rev, $open with no on, a `when` that
    is not the grammar), and that a tool with no on keeps today's rules;
  * fill_open: the open node's id and rev go into the placeholders, an input can never become one, any other name is refused;
  * every_replica_reads_offers: a deployed brain takes offer fields only once no replica older than step 49 can serve;
  * open_node_of: a session gone from the database is refused 404, not read as "nothing open";
  * as_query: true and false as a query string writes them;
  * mcp.run_writes: the open node is read again inside the write's own transaction, so a revision or state moved after the
    first check refuses the call and the batch never runs its steps.
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.request import context
from core.api.tools import call
from core.api.tools import declared_tools
from core.api.tools import generic_tools
from core.api.tools import offer as tools_offer
from core.api.tools import problems as tools_problems
from core.api.tools import reads
from core.api.tools import session
from core.tests import client
from core.tests.api.stand_in import stand_in
import json, os, sys, threading
ROOT = BRAIN

C = client.Checks()


class Fail(Exception):
    def __init__(self, status, msg="", **extra):
        super().__init__(msg)
        self.status, self.msg, self.extra = status, msg, extra


class FakeServer:
    """Just enough of the records for the deciding parts: Fail, kind_of for grant links, and a write whose `pre` runs first."""
    Fail = Fail
    AGENT = threading.local()

    @staticmethod
    def thread_state():
        return (getattr(FakeServer.AGENT, "bound", None), getattr(FakeServer.AGENT, "session", None), getattr(context.LOCAL, "cause", None))

    @staticmethod
    def take_thread_state(state, db=None):
        FakeServer.AGENT.bound, FakeServer.AGENT.session, context.LOCAL.cause = state or (None, None, None)
        FakeServer.AGENT.db = db
    KIND_NAMES = {1: "member", 2: "see", 3: "change", 5: "in"}
    written = []

    @staticmethod
    def kind_of(kind):
        names = {"member": 1, "see": 2, "change": 3, "in": 5}
        if kind in names: return names[kind]
        if isinstance(kind, int): return kind
        raise Fail(400, "unknown kind")

    kind_named = kind_of

    order = []                               # what the last write ran, in order: "pre", "steps", "post"

    @staticmethod
    def write(me, ops, pre=None, post=None, *, account_folders=()):
        """one transaction: pre, the steps, then post; anything raised rolls all of it back (nothing is kept in written)"""
        FakeServer.order = []
        if pre: pre(FakeCursor.now); FakeServer.order.append("pre")
        FakeServer.order.append("steps")
        out = [{"id": "n1", "rev": 3}]
        if post:
            r = post(FakeCursor.now, out); FakeServer.order.append("post")
            if r is not None: out.append(r)
        FakeServer.written.append(ops)
        return out

    session_row = None                       # what core_tool_session_of answers in FakeServer.tx (None: no such session)

    @staticmethod
    def tx(me):
        return FakeCursor({}, session_row=FakeServer.session_row)

    @staticmethod
    def U(value, what="id"):
        return value


class FakeCursor:
    """A database cursor that answers the open node's read with the body it holds."""
    now = None

    def __init__(self, body, can_change=True, rev=2, session_row=None, named=None):
        self.body, self.can_change, self.rev, self.session_row, self.named = body, can_change, rev, session_row, named or {}
        self.sql = []

    def __enter__(self): return self
    def __exit__(self, *a): return False

    def execute(self, sql, params=()):
        self.sql.append(sql)
        if "core_tool_session_of" in sql:
            self.answer = self.session_row
        elif sql == tools_offer.NODE_KIND:       # like_open's read of a named node
            self.answer = (json.dumps(self.named[params[0]]),) if params[0] in self.named else None
        elif "FROM node n" in sql:
            self.answer = ("p1", self.rev, json.dumps(self.body), self.can_change)
        else:
            self.answer = None
        return self

    def fetchone(self): return self.answer
    def fetchall(self): return []


stand_in(FakeServer)
FakeServer.AGENT.rid, FakeServer.AGENT.dry = None, False

POLICY_TOOL = {"on": "Policy", "needs_change": True, "when": {"all": [{"path": "record.state", "op": "eq", "value": "proposed"}]}}
FACT_TOOL = {"on": "Node", "when": {"all": [{"path": "record.facts.substrate.stage", "op": "eq", "value": "substrate"}]}}


def open_node(kind="Policy", state="proposed", can_change=True, facts=None):
    return tools_offer.OpenNode(id="p1", rev=2, kind=kind, body={"kind": kind, "state": state}, facts=facts or {},
                                caller_can_change=can_change)


# ── failed_check over a table ──────────────────────────────────────────────────────────────────────────────────────────
cases = [
    ("no on: offered with nothing open", {}, None, None),
    ("no on: offered with anything open", {}, open_node(), None),
    ("on Policy, nothing open", POLICY_TOOL, None, "on"),
    ("on Policy, a meeting open", POLICY_TOOL, open_node(kind="Meeting"), "on"),
    ("on Policy, a proposed policy the caller may change", POLICY_TOOL, open_node(), None),
    ("on Policy, a proposed policy the caller may only see", POLICY_TOOL, open_node(can_change=False), "needs_change"),
    ("on Policy, a ruled policy", POLICY_TOOL, open_node(state="ruled"), "when"),
    ("on Node: a meeting", {"on": "Node"}, open_node(kind="Meeting"), None),
    ("on Node: a policy", {"on": "Node"}, open_node(), None),
    ("on Node: nothing open", {"on": "Node"}, None, "on"),
    ("facts: no substrate fact", FACT_TOOL, open_node(kind="Card"), "when"),
    ("facts: newest substrate fact says substrate", FACT_TOOL, open_node(facts={"substrate": {"kind": "substrate", "stage": "substrate"}}), None),
    ("facts: newest substrate fact says built", FACT_TOOL, open_node(facts={"substrate": {"kind": "substrate", "stage": "built"}}), "when"),
]
for title, declared, node, expected in cases:
    offer = tools_offer.offer_of(declared)
    C.add("fits: %s -> %s" % (title, expected or "offered"), offer is not None and tools_offer.failed_check(offer, node) == expected,
          offer and tools_offer.failed_check(offer, node))
C.add("fact_kinds_read names the kinds a when reads through record.facts", tools_offer.fact_kinds_read(FACT_TOOL["when"]) == {"substrate"})
C.add("a tool whose offer cannot be read is not offered at all (fails closed)", tools_offer.offer_of({"on": 7}) is None)

# ── problems_in_tool: refused when written ─────────────────────────────────────────────────────────────────────────────
GET = {"op": "get", "id": {"$in": "node"}}
MOVE = {"op": "edit", "id": {"$in": "record"}, "rev": {"$in": "rev"}, "set": {"stage": "claimed"}}
refused = [
    ("reads and writes mixed", {"calls": [GET, {"op": "node", "body": {}}]}, "either reads or writes"),
    ("a read tool that signs", {"calls": [GET, {"op": "sign", "content": "x"}]}, "may not grant, sign or erase"),
    ("a read tool that erases", {"calls": [GET, {"op": "erase"}]}, "may not grant, sign or erase"),
    ("a read tool that grants see", {"calls": [GET, {"op": "link", "kind": "see"}]}, "may not grant, sign or erase"),
    ("a read tool whose op is left to the caller", {"calls": [GET, {"op": {"$in": "op"}}]}, "may not grant, sign or erase"),
    ("an edit of another node", {"on": "Policy", "calls": [{"op": "edit", "id": {"$in": "node"}, "rev": 1, "set": {}}]}, "the open node"),
    ("an edit of the open node without its rev", {"on": "Policy", "calls": [{"op": "edit", "id": {"$open": "id"}, "rev": 1,
                                                                             "set": {}}]}, "the open node as offered"),
    ("$open with no on", {"calls": [{"op": "fact", "node": {"$open": "id"}}]}, "$open needs on"),
    ("$open naming something else", {"on": "Policy", "calls": [{"op": "get", "id": {"$open": "body"}}]}, "$open names id or rev"),
    ("a when with no on", {"when": POLICY_TOOL["when"], "calls": [GET]}, "when needs on"),
    ("a when not in the grammar", {"on": "Policy", "when": {"path": "record.state"}, "calls": [GET]}, "all"),
    ("a when reading the trigger fact", {"on": "Policy", "when": {"all": [{"path": "fact.x", "op": "exists"}]}, "calls": [GET]}, "record"),
    ("needs_change with no on", {"needs_change": True, "calls": [GET]}, "needs_change needs on"),
    ("opens neither true, false nor a field name", {"opens": "not a field", "calls": [GET]}, "opens is true or false"),
    ("opens a number", {"opens": 7, "calls": [GET]}, "opens is true or false"),
    ("lease neither take nor end", {"lease": "keep", "calls": [MOVE]}, "lease is take or end"),
    ("a lease taken by a tool that starts with a node", {"lease": "take", "calls": [{"op": "node", "body": {}}]}, "starts with an edit"),
    ("opens a field after a search", {"opens": "about", "calls": [{"op": "search", "q": "x"}]}, "starts with a get, a node or an edit"),
    ("opens starting with a search", {"opens": True, "calls": [{"op": "search", "q": "x"}]}, "starts with a get or a node"),
]
for title, tool, words in refused:
    problems = tools_problems.problems_in_tool(tool)
    C.add("refused when written: %s" % title, any(words in p for p in problems), problems)
allowed = [
    ("today's write tool", {"calls": [{"op": "node", "body": {"title": {"$in": "t"}}}, {"op": "link", "src": "$n", "dst": "x", "kind": "in"}]}),
    ("a read tool", {"calls": [{"op": "whoami"}, {"op": "search", "q": {"$in": "q"}}]}),
    ("a move", dict(POLICY_TOOL, calls=[{"op": "edit", "id": {"$open": "id"}, "rev": {"$open": "rev"}, "set": {"state": "ruled"}}])),
    ("an open", {"opens": True, "calls": [GET]}),
    ("step 56: a claim that takes a lease and opens its record's about", {"lease": "take", "opens": "about",
                                                                          "calls": [MOVE, {"op": "fact", "node": {"$in": "record"}}]}),
    ("step 56: a move that ends the lease", {"lease": "end", "calls": [MOVE]}),
    ("step 56: a tools/list _meta offer with lease None", dict(tools_offer.offer_of({"opens": True})._asdict(), calls=[GET])),
    ("no on: an edit of the node its input names, as before", {"calls": [{"op": "edit", "id": {"$in": "node"}, "rev": {"$in": "rev"},
                                                                         "set": {"note": "x"}}]}),
]
for title, tool in allowed:
    C.add("written as is: %s" % title, tools_problems.problems_in_tool(tool) == [], tools_problems.problems_in_tool(tool))

# ── fill_open ──────────────────────────────────────────────────────────────────────────────────────────────────────────
filled = call.fill_open([{"op": "edit", "id": {"$open": "id"}, "rev": {"$open": "rev"}, "set": {"note": {"$in": "x"}}}], open_node())
C.add("fill_open: id and rev from the open node, $in left for the inputs",
      filled == [{"op": "edit", "id": "p1", "rev": 2, "set": {"note": {"$in": "x"}}}], filled)
ops = call.fill(filled, {"x": {"$open": "id"}}, {"x"})
C.add("an input that looks like a placeholder stays a plain value (it is filled after $open)", ops[0]["set"]["note"] == {"$open": "id"}, ops)
try:
    call.fill_open([{"op": "get", "id": {"$open": "body"}}], open_node())
    refusal = None
except Fail as f:
    refusal = f
C.add("fill_open: a name other than id or rev is refused (400), never read as rev", refusal is not None and refusal.status == 400)

# ── as_query: what the REST door would have read ───────────────────────────────────────────────────────────────────────
C.add("as_query: booleans as true and false, the rest as text",
      reads.as_query({"a": True, "b": False, "n": 3, "s": "x"}) == {"a": ["true"], "b": ["false"], "n": ["3"], "s": ["x"]})

# ── every_replica_reads_offers ─────────────────────────────────────────────────────────────────────────────────────────
replicas = [
    ("a stand that is not deployed", None, None, True),
    ("deployed, the record cannot be read", "49", None, False),
    ("deployed at 49, compat_min 40: step-40 code may still serve", "49", (49, 40), False),
    ("deployed, compat_min 49: every serving replica reads offers", "50", (50, 49), True),
    ("deployed, no compat_min: only code of the recorded step serves", "49", (49, None), True),
]
for title, deployed_step, record, expected in replicas:
    C.add("every replica reads offers: %s -> %s" % (title, expected),
          tools_offer.every_replica_reads_offers(deployed_step, record) is expected)

# ── open_node_of: a session gone from the database ─────────────────────────────────────────────────────────────────────
FakeServer.session_row = None
try:
    session.open_node_of("ana", "s-gone")
    refusal = None
except Fail as f:
    refusal = f
C.add("open_node_of: a session gone from the database is 404, not «nothing open»", refusal is not None and refusal.status == 404)
FakeServer.session_row = (None, None)
C.add("open_node_of: the caller's session with nothing open is None", session.open_node_of("ana", "s-empty") is None)
FakeServer.session_row = ("p1", [2, json.dumps({"kind": "Policy", "state": "proposed"}), True])
seen = session.open_node_of("ana", "s-open")
C.add("open_node_of: the open node as the caller reads it", seen is not None and seen.kind == "Policy" and seen.rev == 2, seen)

# ── like_open (step 51): each input it names is another node of the open node's kind, checked when the tool runs ─────────
LIKE = {"on": "Card", "like_open": ["other"], "input_schema": {"type": "object", "properties": {"other": {"type": "string"}}},
        "calls": [{"op": "fact", "node": {"$in": "other"}, "body": {"kind": "like", "of": {"$open": "id"}}}]}
C.add("like_open: offer_of carries it", tools_offer.offer_of(LIKE) is not None and tools_offer.offer_of(LIKE).like_open == ("other",),
      tools_offer.offer_of(LIKE))
C.add("like_open: it does not narrow the offer (a Card open: offered as on alone would be)",
      tools_offer.failed_check(tools_offer.offer_of(LIKE), open_node(kind="Card")) is None
      and tools_offer.failed_check(tools_offer.offer_of(LIKE), open_node(kind="Meeting")) == "on")
C.add("like_open: its offer survives the listing (_meta brain/offer read back)",
      tools_offer.listed_offer({"_meta": {"brain/offer": json.loads(json.dumps(tools_offer.offer_of(LIKE)._asdict()))}}).like_open == ("other",))
C.add("like_open: a tool that declares it is written as is", tools_problems.problems_in_tool(LIKE) == [], tools_problems.problems_in_tool(LIKE))
C.add("like_open: declares_offer counts it", tools_offer.declares_offer({"like_open": ["x"]}))
C.add("like_open: a tool with on and no like_open keeps its on through the listing (_meta carries like_open [])",
      tools_offer.listed_offer({"_meta": {"brain/offer": json.loads(json.dumps(tools_offer.offer_of({"on": "Card"})._asdict()))}}).on == "Card")
for bad, why in ((dict(LIKE, on=None), "needs on"), (dict(LIKE, like_open="other"), "a list"), (dict(LIKE, like_open=[3]), "a list"),
                 (dict(LIKE, like_open=["nope"]), "not one of the tool's inputs"),
                 (dict(LIKE, input_schema={"type": "object", "properties": {"other": {"type": "integer"}}}), "string input")):
    problems = tools_problems.problems_in_tool({k: v for k, v in bad.items() if v is not None})
    C.add("like_open refused when written: %s" % why, any(why in p for p in problems), problems)
C.add("like_open: an offer that cannot be read is not offered at all", tools_offer.offer_of(dict(LIKE, like_open=[3])) is None)


C.add("like_open is written on a deployed brain only once no replica older than step 51 can serve (it would run unchecked)",
      tools_offer.every_replica_reads_offers("51", (51, 49), tools_offer.LIKE_OPEN_STEP) is False
      and tools_offer.every_replica_reads_offers("51", (51, 49)) is True
      and tools_offer.every_replica_reads_offers("52", (52, 51), tools_offer.LIKE_OPEN_STEP) is True)


class KindCursor:
    """answers NODE_KIND with the body of the node it holds (None: missing, or hidden from the caller)"""
    def __init__(self, nodes): self.nodes, self.sql = nodes, []
    def execute(self, sql, params=()):
        self.sql.append(sql)
        body = self.nodes.get(params[0]); self.answer = (json.dumps(body),) if body is not None else None; return self
    def fetchone(self): return self.answer


def unlike(args, nodes, cursor=None):
    try:
        tools_offer.refuse_unlike_open(cursor or KindCursor(nodes), "link_like", tools_offer.offer_of(LIKE), open_node(kind="Card"), args)
        return None
    except Fail as f:
        return f
NODES = {"c2": {"kind": "Card"}, "m1": {"kind": "Meeting"}, "p1": {"kind": "Card"}}
C.add("like_open accept: another Card", unlike({"other": "c2"}, NODES) is None)
C.add("like_open accept: an input the call leaves out names nothing", unlike({}, NODES) is None)
for args, why in (({"other": "p1"}, "the open node itself"), ({"other": "m1"}, "of kind Meeting; the open node is of kind Card"),
                  ({"other": "gone"}, "no node the caller may read")):
    f = unlike(args, NODES)
    C.add("like_open refuse 400: %s" % why, f is not None and f.status == 400 and why in f.msg and f.extra.get("input") == "other",
          f and (f.status, f.msg, f.extra))
kc = KindCursor(NODES); unlike({"other": "c2"}, NODES, kc)
C.add("like_open reads plainly: no row lock (a caller may name a node it may only read; its owner's edit never waits)",
      kc.sql == [tools_offer.NODE_KIND] and not any(w in tools_offer.NODE_KIND.upper() for w in ("FOR SHARE", "FOR UPDATE", "FOR KEY", "FOR NO KEY")),
      kc.sql)
C.add("like_open: an empty list is not declared (written on any replica; at run time it names nothing)",
      not tools_offer.declares_offer({"like_open": []}) and tools_offer.offer_of({"like_open": []}) == tools_offer.offer_of({})
      and tools_problems.problems_in_tool({"like_open": []}) == [], tools_problems.problems_in_tool({"like_open": []}))

# ── when again inside the write's own transaction ──────────────────────────────────────────────────────────────────────
move = dict(POLICY_TOOL, id="t1", name="rule", vouched=False,
            calls=[{"op": "edit", "id": {"$open": "id"}, "rev": {"$open": "rev"}, "set": {"state": "ruled"}}])
offer = tools_offer.offer_of(move)
seen_at_list = open_node()
steps = call.fill_open(move["calls"], seen_at_list)
FakeCursor.now = FakeCursor({"kind": "Policy", "state": "proposed"})
answer = call.run_writes("ana", "rule", move, False, {}, {}, steps, offer, seen_at_list, set())
C.add("in the transaction: still proposed, so the batch runs", answer["results"] and len(FakeServer.written) == 1, answer)
FakeCursor.now = FakeCursor({"kind": "Policy", "state": "ruled"})      # another caller ruled it after the first check
try:
    call.run_writes("ana", "rule", move, False, {}, {}, steps, offer, seen_at_list, set())
    refusal = None
except Fail as f:
    refusal = f
C.add("in the transaction: ruled meanwhile, so 409 not offered now, failed when, and no step ran",
      refusal is not None and refusal.status == 409 and refusal.extra.get("failed") == "when" and len(FakeServer.written) == 1,
      refusal and (refusal.status, refusal.extra))
FakeCursor.now = FakeCursor({"kind": "Policy", "state": "proposed"}, can_change=False)   # the change right went meanwhile
try:
    call.run_writes("ana", "rule", move, False, {}, {}, steps, offer, seen_at_list, set())
    refusal = None
except Fail as f:
    refusal = f
C.add("in the transaction: the change right gone meanwhile, so 409 failed needs_change",
      refusal is not None and refusal.extra.get("failed") == "needs_change" and len(FakeServer.written) == 1)
FakeCursor.now = FakeCursor({"kind": "Policy", "state": "proposed"}, rev=3)     # changed meanwhile, still in a state that fits
try:
    call.run_writes("ana", "rule", move, False, {}, {}, steps, offer, seen_at_list, set())
    refusal = None
except Fail as f:
    refusal = f
C.add("in the transaction: the revision moved meanwhile, so 409 failed rev, and no step ran",
      refusal is not None and refusal.status == 409 and refusal.extra.get("failed") == "rev" and len(FakeServer.written) == 1,
      refusal and (refusal.status, refusal.extra))

# ── like_open again after the batch's steps, in its own transaction: first check passes, a kind edit commits, the last refuses ─
like_tool = dict(LIKE, id="t2", name="link_like", vouched=False,
                 calls=[{"op": "edit", "id": {"$open": "id"}, "rev": {"$open": "rev"}, "set": {"linked": True}}])
like_offer, card_open = tools_offer.offer_of(like_tool), open_node(kind="Card")
like_steps = call.fill_open(like_tool["calls"], card_open)
first = unlike({"other": "c2"}, {"c2": {"kind": "Card"}})                          # run_declared's check: c2 is a Card
FakeCursor.now = FakeCursor({"kind": "Card"}, named={"c2": {"kind": "Meeting"}})    # c2's kind edit committed before the last check
written = len(FakeServer.written)
try:
    call.run_writes("ana", "link_like", like_tool, False, {"other": "c2"}, {}, like_steps, like_offer, card_open, set())
    refusal = None
except Fail as f:
    refusal = f
C.add("like_open TOCTOU: the first check passes, the kind changes, the check after the steps refuses 400 and the batch rolls back",
      first is None and refusal is not None and refusal.status == 400 and "of kind Meeting" in refusal.msg
      and refusal.extra.get("reason") == "like_open" and len(FakeServer.written) == written and FakeServer.order == ["pre", "steps"],
      (first, refusal and (refusal.status, refusal.msg), FakeServer.order))
C.add("like_open's last check reads plainly: no lock in any statement of the batch's transaction",
      not any(w in q.upper() for q in FakeCursor.now.sql for w in ("FOR SHARE", "FOR UPDATE", "FOR KEY", "FOR NO KEY", "CORE_HOLD")),
      FakeCursor.now.sql)
FakeCursor.now = FakeCursor({"kind": "Card"}, named={"c2": {"kind": "Card"}})
answer = call.run_writes("ana", "link_like", like_tool, False, {"other": "c2"}, {}, like_steps, like_offer, card_open, set())
C.add("like_open after the steps: still a Card, so the batch commits and the check adds no answer",
      answer["results"] == [{"id": "n1", "rev": 3}] and len(FakeServer.written) == written + 1 and FakeServer.order == ["pre", "steps", "post"],
      (answer, FakeServer.order))
plain = dict(POLICY_TOOL, id="t3", name="rule2", vouched=False, calls=move["calls"])
FakeCursor.now = FakeCursor({"kind": "Policy", "state": "proposed"})
call.run_writes("ana", "rule2", plain, False, {}, {}, steps, tools_offer.offer_of(plain), seen_at_list, set())
C.add("a tool without like_open runs no check after its steps", FakeServer.order == ["pre", "steps"], FakeServer.order)

# ──: the read ops (get by key/of/space/rev, get_many, find, stream) ─────────────────────────────────────────
def problems(calls):
    return tools_problems.problems_in_tool({"calls": calls})

read_cases = [
    ("get by id", [{"op": "get", "id": {"$in": "id"}}], []),
    ("get by key, of and space", [{"op": "get", "key": {"$in": "k"}, "space": {"$in": "g"}}], []),
    ("get by key with rev", [{"op": "get", "key": {"$in": "k"}, "rev": {"$in": "r"}}], []),
    ("get with id and key", [{"op": "get", "id": "x", "key": "y"}], ["a get names id or key, one of them"]),
    ("get with neither", [{"op": "get"}], ["a get names id or key, one of them"]),
    ("get by id with of", [{"op": "get", "id": {"$in": "id"}, "of": "operator"}], ["get: of and space say whose key: they go with a key"]),
    ("get_many by ids", [{"op": "get_many", "ids": {"$in": "ids"}}], []),
    ("get_many with ids and keys", [{"op": "get_many", "ids": "a", "keys": ["b"]}], ["a get_many names ids or keys, one of them"]),
    ("get_many over 50 keys", [{"op": "get_many", "keys": ["k%d" % i for i in range(51)]}], ["a get_many names at most 50 nodes"]),
    ("find with a filled where", [{"op": "find", "kind": "Card", "where": {"$in": "w"}, "lim": 20}], []),
    ("find with lim 101", [{"op": "find", "lim": 101}], ["a find's lim is 1 to 100"]),
    ("find with a bad where", [{"op": "find", "where": {"all": [{"path": "nope", "op": "eq", "value": 1}]}}], None),
    ("stream alone", [{"op": "stream", "nodes": {"$in": "nodes"}, "wait": 25}], []),
    ("stream with another read", [{"op": "stream"}, {"op": "whoami"}], ["stream is the only step of its tool: no other read waits on a long poll"]),
    ("stream waits 26", [{"op": "stream", "wait": 26}], ["a stream waits 0 to 25 seconds"]),
    ("the new reads still never mix with a write", [{"op": "find"}, {"op": "fact", "node": "x", "body": {}, "source": "s"}],
     ["a tool either reads or writes, not both"]),
]
for label, calls, want in read_cases:
    got = problems(calls)
    C.add("O1/O2 written: " + label, bool(got) if want is None else got == want, got)

FakeServer.ran = []
def remember_call(name, answer=None):
    def run(*a):
        FakeServer.ran.append((name,) + a[1:])
        return answer if answer is not None else {"op": name}
    return run
FakeServer.get_node = staticmethod(remember_call("get_node", {"id": "n9", "rev": 1}))
FakeServer.get_revision = staticmethod(remember_call("get_revision", {"id": "n9", "rev": 1}))
FakeServer.get_nodes = staticmethod(remember_call("get_nodes"))
FakeServer.key_ids = staticmethod(lambda me, keys, of=None, space=None: (FakeServer.ran.append(("key_ids", keys, of, space)), ["n9"])[1])
FakeServer.limit = staticmethod(lambda name: 65536 if name == "tool_get_bytes" else 1 << 20)
class FakeReads:
    find = staticmethod(remember_call("find")); search = staticmethod(remember_call("search")); walk = staticmethod(remember_call("walk"))
class FakeFlow:
    stream = staticmethod(remember_call("stream"))
FakeServer.reads, FakeServer.flow = FakeReads, FakeFlow; stand_in(FakeServer)

def read(step, vouched=False):
    FakeServer.ran = []
    try:
        return reads.run_reads("ana", [step] if isinstance(step, dict) else step, vouched, generic_tools.TOOL_READS), FakeServer.ran
    except Fail as refusal:
        return (refusal.status, refusal.msg), FakeServer.ran

answer, ran = read({"op": "get", "key": "card:x", "space": "g1"})
C.add("O1 run: get by key reads key_ids in that space, then get_node with tool_get_bytes",
      ran[0] == ("key_ids", ["card:x"], None, "g1") and ran[1][0] == "get_node" and ran[1][1] == "n9" and ran[1][2]["max_bytes"] == ["65536"]
      and "key" not in ran[1][2] and "space" not in ran[1][2], ran)
answer, ran = read({"op": "get", "id": "n9", "rev": 2})
C.add("O1 run: get with rev is get_revision (change holders only, as the old tool)", ran and ran[0][0] == "get_revision" and ran[0][2] == 2, ran)
answer, ran = read({"op": "get", "id": "n9", "max_bytes": 100})
C.add("O1 run: a step's own max_bytes passes through", ran[0][2]["max_bytes"] == ["100"], ran)
answer, ran = read({"op": "get", "key": "seed:x", "of": "operator"})
C.add("O1 run: of operator in a tool the operator did not write is refused 403 before any read", answer[0] == 403 and ran == [], (answer, ran))
answer, ran = read({"op": "get", "key": "seed:x", "of": "operator"}, vouched=True)
C.add("O1 run: of operator in the operator's own tool reads the operator's key space", ran[0] == ("key_ids", ["seed:x"], "operator", None), ran)
answer, ran = read({"op": "get_many", "ids": ["a", "b"]})
C.add("O1 run: get_many takes ids as a list, sent on as get_nodes' ids text, with tool_get_bytes",
      ran[0][0] == "get_nodes" and ran[0][1]["ids"] == ["a,b"] and ran[0][1]["max_bytes"] == ["65536"], ran)
answer, ran = read({"op": "get_many", "ids": ",".join("n%d" % i for i in range(51))})
C.add("O1 run: get_many of 51 is refused 400 before any read", answer[0] == 400 and ran == [], (answer, ran))
answer, ran = read({"op": "find", "kind": "Card", "where": {"all": []}, "desc": False, "lim": 10})
C.add("O1 run: find sends where as JSON, booleans as 1/0, tool_get_bytes",
      ran[0][0] == "find" and ran[0][1]["where"] == ["{\"all\": []}"] and ran[0][1]["desc"] == ["0"] and ran[0][1]["max_bytes"] == ["65536"], ran)
answer, ran = read({"op": "find", "lim": 500})
C.add("O1 run: find with lim 500 is refused 400 before any read", answer[0] == 400 and ran == [], (answer, ran))
answer, ran = read({"op": "search", "q": "x"})
C.add("O1 run: search gets tool_get_bytes by default", ran[0][1]["max_bytes"] == ["65536"], ran)
answer, ran = read({"op": "stream", "nodes": ["a", "b"], "wait": 5})
C.add("O2 run: stream reads flow.stream with the nodes as one list", ran[0][0] == "stream" and ran[0][1]["nodes"] == ["a,b"] and ran[0][1]["wait"] == ["5"], ran)
answer, ran = read([{"op": "stream"}, {"op": "whoami"}])
C.add("O2 run: a stream with another step is refused 400 before any read", answer[0] == 400 and ran == [], (answer, ran))

# ── a read tool's steps run at once: each thread carries the request's state, answers keep their order ─────────────────
import time
def seen_step(me, inputs):
    """a find that answers what the thread it runs on carries, as server.tx reads it (bound, session, cause), after a wait"""
    time.sleep(float(inputs.get("wait", 0)))
    if inputs.get("fail"):
        raise Fail(int(inputs["fail"]), "step %s failed" % inputs.get("n"))
    FakeServer.AGENT.db[0] += 1.0; FakeServer.AGENT.db[1] += 1
    return {"n": inputs.get("n"), "bound": getattr(FakeServer.AGENT, "bound", None), "session": getattr(FakeServer.AGENT, "session", None),
            "cause": getattr(context.LOCAL, "cause", None), "thread": threading.current_thread().name}
SEEN_READS = dict(generic_tools.TOOL_READS, find=seen_step)
FakeServer.AGENT.bound, FakeServer.AGENT.session, FakeServer.AGENT.db = "2026-12-11T23:00:00+00:00", "s1", [0.0, 0]
context.LOCAL.cause = '{"job": "j1"}'
t0 = time.monotonic()
two = reads.run_reads("ana", [{"op": "find", "n": 1, "wait": 0.3}, {"op": "find", "n": 2, "wait": 0.3}], False, SEEN_READS)
took = time.monotonic() - t0
C.add("parallel reads: a 2-step read tool under a task bound: both steps see the bound, the session and the cause",
      [(a["bound"], a["session"], a["cause"]) for a in two] == [("2026-12-11T23:00:00+00:00", "s1", '{"job": "j1"}')] * 2, two)
C.add("parallel reads: the steps ran on their own threads, at once", all(a["thread"].startswith("read-step") for a in two) and took < 0.55, (took, two))
C.add("parallel reads: the request's database time counts every step", FakeServer.AGENT.db == [2.0, 2], FakeServer.AGENT.db)
C.add("parallel reads: the request thread keeps its own state", FakeServer.AGENT.bound == "2026-12-11T23:00:00+00:00"
      and context.LOCAL.cause == '{"job": "j1"}')
many = reads.run_reads("ana", [{"op": "find", "n": n, "wait": 0.05 * (9 - n)} for n in range(9)], False, SEEN_READS)
C.add("parallel reads: answers keep the steps' order, whichever finished first", [a["n"] for a in many] == list(range(9)), [a["n"] for a in many])
C.add("parallel reads: at most READ_THREADS threads", len({a["thread"] for a in many}) <= reads.READ_THREADS, {a["thread"] for a in many})
try:
    reads.run_reads("ana", [{"op": "find", "n": 1}, {"op": "find", "n": 2, "fail": 404, "wait": 0.2},
                                  {"op": "find", "n": 3, "fail": 403}], False, SEEN_READS)
    first_failure = None
except Fail as refusal:
    first_failure = (refusal.status, refusal.msg)
C.add("parallel reads: the first failing step in the steps' order is raised, as when they ran one by one",
      first_failure == (404, "step 2 failed"), first_failure)
answer, ran = read([{"op": "find", "lim": 500}, {"op": "whoami"}])
C.add("parallel reads: a step's own refusal still surfaces from a many-step tool", answer[0] == 400, answer)
FakeServer.AGENT.__dict__.clear(); context.LOCAL.__dict__.clear()

C.add("obs line: a tool name passes as it is", call.obs_tool_name("ops_find_1a2b") == "ops_find_1a2b")
C.add("obs line: free text, a long name or a non-string becomes ?",
      [call.obs_tool_name(x) for x in ("a b", "x" * 65, None, {"a": 1}, "")] == ["?"] * 5)

left = call.leave_out_unsent([{"op": "find", "kind": {"$in": "kind"}, "where": {"$in": "where"}, "lim": 5}], {"kind": "Card"},
                                    {"kind", "where"}, {"kind"})
C.add("a read step leaves out an optional input the call did not send, keeps what was sent and the author's own values",
      left == [{"op": "find", "kind": {"$in": "kind"}, "lim": 5}], left)
kept = call.leave_out_unsent([{"op": "get", "id": {"$in": "id"}}], {}, {"id"}, {"id"})
C.add("a required input is never left out (fill refuses it missing)", kept == [{"op": "get", "id": {"$in": "id"}}], kept)

# ── step 56: lease and opens "<field>" ──────────────────────────────────────────────────────────────────────────────────
CLAIM = {"lease": "take", "opens": "about", "calls": [MOVE]}
offer = tools_offer.offer_of(CLAIM)
C.add("step 56: the offer reads lease and the field it opens", offer.lease == "take" and offer.opens_field() == "about"
      and offer.declares_anything(), offer)
C.add("step 56: opens true names no field", tools_offer.offer_of({"opens": True}).opens_field() is None)
C.add("step 56: a tool with lease or opens: <field> waits for step-56 code everywhere",
      tools_offer.declares_lease(CLAIM) and tools_offer.declares_lease({"opens": "about"}) and not tools_offer.declares_lease({"opens": True})
      and not tools_offer.every_replica_reads_offers("56", (56, 55), tools_offer.LEASE_STEP)
      and tools_offer.every_replica_reads_offers("56", (56, 56), tools_offer.LEASE_STEP))
C.add("step 56: the listed offer round-trips lease and the field", tools_offer.listed_offer(
      {"_meta": {"brain/offer": json.loads(json.dumps(offer._asdict()))}}) == offer)
C.add("step 56: lease is a tool field the core reads", "lease" in declared_tools.TOOL_FIELDS)

C.done("tool session (offline)")
