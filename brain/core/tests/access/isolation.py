"""Isolation: one person cannot see or change another's records, through any door, and no shortcut
path exists. A generated matrix.
access/who_sees.py proves core_may_see / core_may_change and the walls against an independent walk; this file proves the DOORS above them:
every public read and write the API, the MCP tools, a declared tool's steps and the worker serve, each called in-process as brain-api
calls it (server.py, reads.py, mcp.py, toolsession.py, worker.py, connections.py over a pool of core_app connections).
  1 the world: two ordinary people A and B, each made as sign-in makes them (signin.own_nodes: the Person, its account group), each with
    a collection in the group's key space and records in it: a card with a fact and a link, a nested collection with a node in it, a
    meeting with its transcript (kind 103, segment facts); plus an automation identity A lets act for it (change on A's collection, no
    operator right), and B's own.
  2 the matrix: every read door x every one of A's records x {A, B}: A reads it (the door works), B's answer holds none of A's
    secrets and no id of A's that B did not send. Every write door x every one of A's records: B is refused and A's rows are
    byte-identical after; A's same write passes (dry run). Walk runs every kind and both directions. Automation steps run as B's
    identity; for_each with space; in_scope.
  3 the shortcut paths, each named: filing across (both ways), joining A's group (directly and by consent), granting yourself see,
    key and alias collisions (space_key_id, derived ids), an expired until (and renewing it), an ended group, the public node, "all".
    The allowed cases pass too: a deliberate see grant from A to B works, never gives change, and stops on unlink and on expiry.
  4 the unlisted door: every door is enumerated from the code (server.V1, ROUTES, OPS, mcp.ALL_CALLS, toolsession.READ_OPS, the
    automation step actions); one that is neither in the matrix nor exempt here (with its reason) fails this test."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker
from core.api.connections import bytes as connections_bytes
from core.api.connections import calls
from core.api.connections import grants
from core.api.connections import own_apps
from core.api.connections import own_keys
from core.api.connections import own_services
from core.api.connections import press
from core.api.connections import reader
from core.api.connections import server_press
from core.api.language import bounds
from core.api.language import check
from core.api.mcp import auth
from core.api.mcp import auth_tokens
from core.api.records import batch
from core.api.records import bytes as records_bytes
from core.api.records import changes
from core.api.records import erase
from core.api.records import find
from core.api.records import keys
from core.api.records import limits
from core.api.records import nodes
from core.api.records import releases
from core.api.records import operations
from core.api.records import requests
from core.api.records import search
from core.api.records import signed
from core.api.records import tally
from core.api.records import writers
from core.api.request import caller_tokens
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.api.runs import agent_step
from core.api.runs import chain
from core.api.runs import claim
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import worker
from core.api.server import dev_signin
from core.api.server import handler
from core.api.server import routes
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import new_account
from core.api.signin import pair
from core.api.signin import pair_pages
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import session
from core.api.signin import accounts_for_tests
from core.api.tools import generic_tools
from core.api.tools import reads
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import ast, datetime, json, os, re, sys, time, types
from psycopg_pool import ConnectionPool
from lib import *
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
J = json.dumps

DB = "core_isolation"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
OP = bootstrap(DB, "operator@isolation.example")     # core/sql/first-operator.sql, as a brain is installed: "all" made with the operator as its caller
assert w.one("SELECT count(*) FROM link WHERE dst = %s AND kind = 3 AND src = %s", (ALL, ALL)) == 0   # nobody holds change on "all" through "all"
WK = w.run(OP, "SELECT core_key_id('core:worker')::text")[0][0]
w.run(WK, "SELECT core_node_self(%s)", (J({"kind": "Identity", "name": "Worker"}),)); w.run_owner(OP, "SELECT core_worker_repair()")
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=4, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP
LIMITS_BODY = limits_record()
r_ = batch.write(OP, [{"op": "node", "key": "operator:limits", "as": "l", "body": LIMITS_BODY}, {"op": "link", "src": ALL, "dst": "l", "kind": "see"}])
assert isinstance(r_, list), r_
loading.LIMS, loading.CEILS, _ = limits.check(LIMITS_BODY)
assert loading.LIMS, "the golden Limits record is invalid"


class R(tuple):
    """a door's answer, ("ok", answer) | ("refused", status) | ("error", text), compared as that pair; .why is a refusal's own words"""
    def __new__(cls, kind, val, why=""):
        r = tuple.__new__(cls, (kind, val)); r.why = why; return r


def call(f, *a, **k):
    """-> ("ok", answer) | ("refused", status) for one door call; any other exception is a failure of the door, kept as its text"""
    try: return R("ok", f(*a, **k))
    except errors.Fail as e: return R("refused", e.status, str(e))
    except outcomes.Refused as e: return R("refused", "worker: %s" % e, str(e))
    except psycopg.Error as e: return R("refused", e.sqlstate, "%s %s" % (e.sqlstate, str(e).splitlines()[0] if str(e) else ""))   # the core's own refusal, met below the door
    except Exception as e: return R("error", "%s: %s" % (type(e).__name__, str(e)[:200]))


WRONG = re.compile(r"does not exist|undefined|no broker|broker (is )?(down|unreachable|not)|not configured|no such (table|function|setting)|connection refused|timed out")
# the reasons the access rules give, each the words of one rule: sight, change (the walls: make, put, end, bring back, add a link), a
# Grant, membership (a key space, the operator's group), the operator's own acts (a setting, the install that lands on "all"), the
# caller's own (its own id, its own signature, its own key space where a key resolves), and not found (404, by design)
RIGHT = re.compile(r"may not (see|change|add this link|make node|put node|end node|bring back node)|run_as may not (see|change)|no grant from|"
                   r"may not see the trigger|no such link the caller may end|not found|member of the (group|operator's group)|a member of the operator's group|"
                   r"only the operator|first op is install|your own (key|id)|no valid signature by this person|no document at this key|grant on it ended")
SEEN_WHY = {}


def why_ok(r, where=""):
    """a refusal says why, and the why is the access rule: sight, change, a Grant, membership or the caller's own session, or a 404 (not
    found, by design, for what the caller may not see). Never a missing table, broker, function or setting, which would be a refusal
    for the wrong reason, one that could turn into a pass when the stand changes"""
    status = r[1] if not str(r[1]).startswith("worker: ") else None
    w = (r.why or "").lower()
    SEEN_WHY.setdefault((status, r.why[:90]), where)
    if WRONG.search(w): return False
    return status == 404 or "404" == str(status) or bool(RIGHT.search(w))


def wr(me, ops, dry=False):
    return call(batch.write, me, ops, dry=dry)


def must(me, ops):
    r = batch.write(me, ops)
    assert isinstance(r, list), r
    return r


# ---- 1 the world ------------------------------------------------------------------------------------------------------------
class Who:
    pass


def person(n, name):
    """a Person and its account group exactly as sign-in makes them (signin.own_nodes), then a collection in the group's key space
    and the records. Every body and fact carries a secret word of this person, so a leak is found by text."""
    p = Who(); p.name = name; p.id = fid(n); p.secret = "secret%s%d" % (name, n)
    assert new_account.own_nodes(p.id), name
    p.group = keys.key_id(p.id, "account-group:" + p.id)
    sec = lambda what: "%s-%s" % (p.secret, what)
    r = must(p.id, [
        {"op": "node", "space": p.group, "key": "records", "body": {"kind": "Collection", "name": sec("col")}, "as": "col"},
        {"op": "node", "body": {"kind": "Card", "title": sec("card")}, "as": "card"},
        {"op": "link", "src": "card", "dst": "col", "kind": "in"},
        {"op": "fact", "node": "card", "body": {"kind": "note", "text": sec("fact")}, "source": "person"},
        {"op": "node", "body": {"kind": "Card", "title": sec("card2")}, "as": "card2"},
        {"op": "link", "src": "card2", "dst": "col", "kind": "in"},
        {"op": "link", "src": "card", "dst": "card2", "kind": 100},
        {"op": "node", "body": {"kind": "Collection", "name": sec("sub")}, "as": "sub"},
        {"op": "link", "src": "sub", "dst": "col", "kind": "in"},
        {"op": "node", "body": {"kind": "Card", "title": sec("deep")}, "as": "deep"},
        {"op": "link", "src": "deep", "dst": "sub", "kind": "in"},
        {"op": "node", "body": {"kind": "Meeting", "title": sec("meeting")}, "as": "meeting"},
        {"op": "link", "src": "meeting", "dst": "col", "kind": "in"},
        {"op": "node", "body": {"kind": "Transcript", "connection": "isolation", "isolation_user": "%d" % n, "title": sec("transcript")}, "as": "tr"},
        {"op": "link", "src": "tr", "dst": "col", "kind": "in"},
        {"op": "link", "src": "tr", "dst": "meeting", "kind": 103},
        {"op": "fact", "node": "tr", "body": {"kind": "segment", "speaker": sec("speaker"), "text": sec("said")}, "source": "person"},
        {"op": "node", "key": "notes", "body": {"kind": "Document", "title": sec("doc"), "text": sec("doctext")}, "as": "doc"},
        {"op": "link", "src": "doc", "dst": "col", "kind": "in"},
        {"op": "node", "body": {"kind": "Queue", "name": sec("queue")}, "as": "queue"},
        {"op": "link", "src": "queue", "dst": "col", "kind": "in"},
        {"op": "node", "body": {"kind": "Item", "name": sec("item")}, "as": "item"},
        {"op": "link", "src": "item", "dst": "queue", "kind": "in"},
        {"op": "link", "src": "card", "dst": "doc", "kind": "same-as"},
        {"op": "link", "src": "card2", "dst": "card", "kind": "owned_by"},
        {"op": "link", "src": "meeting", "dst": "doc", "kind": "keeps"},
        {"op": "link", "src": p.group, "dst": "doc", "kind": "see"},
    ])
    ids = [x.get("id") for x in r]
    p.col, p.card, p.card2, p.sub, p.deep, p.meeting, p.tr, p.doc, p.queue, p.item = (
        ids[0], ids[1], ids[4], ids[7], ids[9], ids[11], ids[13], ids[17], ids[19], ids[21])
    # the identity an automation acting for this person runs as: made by the operator at its seed key (as pkg makes one), given
    # change on the person's collection by the person, holding no operator right
    p.auto = "00000000-0000-4000-8000-%012d" % n
    p.ident = must(OP, [{"op": "node", "key": "automation-identity:%s" % p.auto, "body": {"kind": "Identity", "name": "acts for " + name}}])[0]["id"]
    must(p.id, [{"op": "link", "src": p.ident, "dst": p.col, "kind": "change"}])
    p.records = {"person": p.id, "group": p.group, "collection": p.col, "card": p.card, "linked card": p.card2, "nested collection": p.sub,
                 "nested node": p.deep, "meeting": p.meeting, "transcript": p.tr, "document": p.doc, "queue": p.queue, "queued item": p.item}
    return p


A, B = person(9810, "Ana"), person(9820, "Bo")
A_IDS = set(A.records.values())
C.add("1 the world: A and B each made as sign-in makes them, with an account group, a collection in its key space and %d records" % len(A.records),
      len(A_IDS) == len(A.records) and not A_IDS & set(B.records.values()))
C.add("1 the automation identities hold no operator right", not w.one("SELECT core_operator_member(%s)", (A.ident,)) and not w.one("SELECT core_operator_member(%s)", (B.ident,)))


def state():
    """everything of A's, read by the superuser: bodies and revisions, facts, links touching A's records, ends, closure rows"""
    ids = list(A_IDS | {A.ident})
    q = lambda sql: sorted(map(str, su.execute(sql, (ids, ids)).fetchall()))
    return (q("SELECT id, rev, body FROM node WHERE id = ANY(%s::uuid[]) OR id = ANY(%s::uuid[])"),
            q("SELECT id, node, source, body FROM fact WHERE (node = ANY(%s::uuid[]) OR node = ANY(%s::uuid[])) AND source NOT IN ('core', 'meter')"),
            q("SELECT src, dst, kind, until FROM link WHERE src = ANY(%s::uuid[]) OR dst = ANY(%s::uuid[])"),
            q("SELECT node FROM node_end WHERE node = ANY(%s::uuid[]) OR node = ANY(%s::uuid[])"),
            q("SELECT node, kind, anc FROM closure WHERE node = ANY(%s::uuid[]) OR anc = ANY(%s::uuid[])"))


must(OP, [{"op": "node", "key": "type:Card", "body": {"kind": "Type", "name": "Card", "list_orders": ["title"]}}])   # the Type the ordered walk reads


# ---- 2 the matrix -----------------------------------------------------------------------------------------------------------
KINDS = ["member", "see", "change", "same-as", "in", "owned_by", "keeps", 100, 103, 110]   # every core kind and the numbered ones in use here
DIRS = ["in", "out"]
q1 = lambda **k: {a: [str(v)] for a, v in k.items()}
G_ = generic_tools.ALL_CALLS                                                   # the tool calls, as /mcp and a declared tool's steps run them
# stream cursors taken before A touches its records, so a stream read covers A's next facts on them
CUR = {}
for who in (A, B):
    for t in [None] + sorted(A_IDS):
        CUR[(who.id, t)] = changes.stream(who.id, q1(nodes=t) if t else {})["cursor"]
for t in sorted(A_IDS):                                            # the touch: a fact with A's secret on every record, after the cursors
    must(A.id, [{"op": "fact", "node": t, "body": {"kind": "touch", "text": A.secret + "-touch"}, "source": "person"}])


def leaks(ans, sent=()):
    """what of A's an answer holds: A's secret word, or an id of A's that the caller did not send itself"""
    if isinstance(ans, dict):                                      # the caller's own words echoed back are not a leak
        ans = {k: v for k, v in ans.items() if not (k == "q" and v in sent) and not (k == "missing" and all(x in sent for x in v))}
    t = J(ans, default=str)
    out = ["secret"] if A.secret in t else []
    return out + sorted(x for x in A_IDS if x in t and x not in sent)


def shows(ans, t):
    """the answer shows A something real: the record itself (its id as the answer's id), a count above 0, or A's secret or another of
    A's ids (an echo of what was sent is not enough)"""
    if isinstance(ans, dict) and (ans.get("id") == t or (isinstance(ans.get("count"), int) and ans["count"] > 0)): return True
    return bool(leaks(ans, (t,)))


# a read door: name -> (kind of door, fn(me, t) -> answer). "node": t is the record read; "list": t is where a list starts or what
# it is about, and the record (or something of A's) should come back to A. Each is called as A and as B on every record.
def wk_read(me, t):
    return nodes.node_or_none(me, t)


READS = {
    # REST doors (server.V1 rows) and the functions behind them
    "get-node": lambda me, t: nodes.get_node(me, t, {}),
    "get-node every piece (grants via collections, ended links and grants)": lambda me, t: nodes.get_node(me, t, q1(grants_via=1, links_ended=1, grants_ended=1, ended=1, include="body,meter,filed_in,facts,links,grants")),
    "get-revision": lambda me, t: nodes.get_revision(me, t, 1, {}),
    "get-nodes": lambda me, t: nodes.get_nodes(me, q1(ids=t)),
    "get-bytes": lambda me, t: records_bytes.get_bytes(me, t),
    "find in": lambda me, t: find.find(me, q1(**{"in": t})),
    "find held_by": lambda me, t: find.find(me, q1(held_by=t)),
    "find held_by change": lambda me, t: find.find(me, q1(held_by=t, held="change")),
    "sum": lambda me, t: tally.sum_(me, q1(node=t, kind="in", field="n", group=A.group, dir="in")),
    "stream nodes": lambda me, t: changes.stream(me, q1(nodes=t, cursor=CUR[(me, t)])),
    # the MCP tools (mcp.ALL_CALLS: /mcp offers MCP_OFFER of them; a declared tool's steps run the rest)
    "tool get_node": lambda me, t: G_["get_node"][3](me, {"id": t}),
    "tool get_node with rev": lambda me, t: G_["get_node"][3](me, {"id": t, "rev": 1}),
    "tool get_nodes": lambda me, t: G_["get_nodes"][3](me, {"ids": t}),
    "tool count": lambda me, t: G_["count"][3](me, {"node": t, "kind": "in", "dir": "in"}),
    "tool get_bytes": lambda me, t: G_["get_bytes"][3](me, {"id": t}),
    "tool sum": lambda me, t: G_["sum"][3](me, {"node": t, "kind": "in", "field": "n", "group": A.group, "dir": "in"}),
    "tool stream": lambda me, t: G_["stream"][3](me, {"nodes": t, "cursor": CUR[(me, t)]}),
    "tool brain_object": lambda me, t: G_["brain_object"][3](me, {"id_or_key": t}),
    # a declared read tool's steps (toolsession.run_read, every READ_OPS op with the caller's own rights)
    "step get": lambda me, t: reads.run_read(me, {"op": "get", "id": t}, reads=generic_tools.TOOL_READS),
    "step get_many": lambda me, t: reads.run_read(me, {"op": "get_many", "ids": [t]}, reads=generic_tools.TOOL_READS),
    "step find in": lambda me, t: reads.run_read(me, {"op": "find", "in": t}, reads=generic_tools.TOOL_READS),
    "step walk": lambda me, t: reads.run_read(me, {"op": "walk", "node": t, "kind": "in", "dir": "in", "depth": 3}, reads=generic_tools.TOOL_READS),
    "step count": lambda me, t: reads.run_read(me, {"op": "count", "node": t, "kind": "in", "dir": "in"}, reads=generic_tools.TOOL_READS),
    "step sum": lambda me, t: reads.run_read(me, {"op": "sum", "node": t, "kind": "in", "field": "n", "group": A.group}, reads=generic_tools.TOOL_READS),
    "step get_bytes": lambda me, t: reads.run_read(me, {"op": "get_bytes", "id": t}, reads=generic_tools.TOOL_READS),
    "step stream": lambda me, t: reads.run_read(me, {"op": "stream", "nodes": [t], "cursor": CUR[(me, t)]}, reads=generic_tools.TOOL_READS),
    # the worker's reads (worker.read: every step's node read, as run_as)
    "worker read": wk_read,
}
for k in KINDS:                                                    # count and walk: every kind, both directions
    for d in DIRS:
        READS["count %s %s" % (k, d)] = (lambda k, d: lambda me, t: nodes.count(me, q1(node=t, kind=k, dir=d)))(k, d)
        READS["walk %s %s" % (k, d)] = (lambda k, d: lambda me, t: search.walk(me, q1(node=t, kind=k, dir=d, depth=4, ended=1)))(k, d)
        READS["tool walk %s %s" % (k, d)] = (lambda k, d: lambda me, t: G_["walk"][3](me, {"node": t, "kind": k, "dir": d, "depth": 4}))(k, d)
READS["walk ordered by title"] = lambda me, t: search.walk(me, q1(node=t, kind="in", dir="in", type="Card", order="title"))

def tallied(ans):
    """a tally's answer as what it shows: A's card for every count of A's Cards above 0 (each bucket's n and its split)"""
    return {"shows": [A.card for b in ans["buckets"] for n in [b["n"]] + b["split"] if n > 0]}


# a read with no record to name (a list over everything the caller may see): run once per caller; A must find its records, B none
SECRET = A.secret
WHERE = J({"all": [{"path": "record.title", "op": "starts_with", "value": SECRET}]})
GLOBAL = {
    "whoami": lambda me: nodes.whoami(me, q1(ended=1)),
    "tool whoami": lambda me: G_["whoami"][3](me, {"ended": 1}),
    "tool brain_whoami": lambda me: G_["brain_whoami"][3](me, {}),
    "search": lambda me: search.search(me, q1(q=SECRET)),
    "tool search": lambda me: G_["search"][3](me, {"q": SECRET}),
    "tool brain_search": lambda me: G_["brain_search"][3](me, {"q": SECRET}),
    "step search": lambda me: reads.run_read(me, {"op": "search", "q": SECRET}, reads=generic_tools.TOOL_READS),
    "find q": lambda me: find.find(me, q1(q=SECRET)),
    "find where": lambda me: find.find(me, {"where": [WHERE], "kind": ["Card"]}),
    "find kind Card order at": lambda me: find.find(me, q1(kind="Card", order="at")),
    "tool find where": lambda me: G_["find"][3](me, {"kind": "Card", "where": json.loads(WHERE)}),
    "step find": lambda me: reads.run_read(me, {"op": "find", "kind": "Card", "q": SECRET}, reads=generic_tools.TOOL_READS),
    "step whoami": lambda me: reads.run_read(me, {"op": "whoami"}, reads=generic_tools.TOOL_READS),
    "stream (every node)": lambda me: changes.stream(me, {"cursor": [CUR[(me, None)]]}),
    "get-nodes by key in A's space": lambda me: nodes.get_nodes(me, q1(key="records", space=A.group)),
    "get-nodes by key of A": lambda me: nodes.get_nodes(me, q1(key="account-group:" + A.id, of=A.id)),
    "tool get_node by key in A's space": lambda me: G_["get_node"][3](me, {"key": "records", "space": A.group}),
    "tool get_nodes by keys": lambda me: G_["get_nodes"][3](me, {"keys": ["records"], "space": A.group}),
    "step get_many by key": lambda me: reads.run_read(me, {"op": "get_many", "keys": ["records"], "space": A.group}, reads=generic_tools.TOOL_READS),
    "core_list": lambda me: [r[0] for r in w.run(me, "SELECT x::text FROM core_list(NULL, 500) x")],
    # tally answers counts, no ids: a count above 0 of the Cards whose title starts with A's secret is A's record shown (A.card stands for it)
    "tally where": lambda me: tallied(tally.tally(me, {"where": [WHERE], "kind": ["Card"]})),
    "tool tally where": lambda me: tallied(G_["tally"][3](me, {"kind": "Card", "where": json.loads(WHERE), "split": [json.loads(WHERE)]})),
    "step tally where": lambda me: tallied(reads.run_read(me, {"op": "tally", "kind": "Card", "where": json.loads(WHERE)}, reads=generic_tools.TOOL_READS)),
}
for k in KINDS:
    for d in DIRS:   # a walk from the caller's own node and from "all": what it reaches
        GLOBAL["walk from own node %s %s" % (k, d)] = (lambda k, d: lambda me: search.walk(me, q1(node=me, kind=k, dir=d, depth=4, ended=1)))(k, d)
        GLOBAL["walk from «all» %s %s" % (k, d)] = (lambda k, d: lambda me: search.walk(me, q1(node=ALL, kind=k, dir=d, depth=4, ended=1)))(k, d)
for kd in sorted({"Card", "Collection", "Meeting", "Transcript", "Document", "Queue", "Item", "Person", "Group"}):
    GLOBAL["find kind %s" % kd] = (lambda kd: lambda me: find.find(me, q1(kind=kd)))(kd)

bad_b, bad_a, errs, n_read, SAW = [], [], [], 0, {}
NODE_DOORS = {"get-node", "get-node every piece (grants via collections, ended links and grants)", "get-revision", "get-nodes", "tool get_node",
              "tool get_node with rev", "tool get_nodes", "tool brain_object", "step get", "step get_many", "worker read", "stream nodes", "tool stream", "step stream"}
for name, f in READS.items():
    a_saw = 0
    for rec, t in A.records.items():
        ra, rb = call(f, A.id, t), call(f, B.id, t)
        n_read += 1
        if ra[0] == "error" or rb[0] == "error": errs.append((name, rec, ra if ra[0] == "error" else rb))
        if rb[0] == "ok" and leaks(rb[1], (t,)): bad_b.append((name, rec, leaks(rb[1], (t,)), J(rb[1], default=str)[:300]))
        if rb[0] == "refused" and not why_ok(rb, name): bad_b.append((name, rec, "refused for another reason", rb[1], rb.why[:120]))
        if ra[0] == "ok" and shows(ra[1], t): a_saw += 1
    SAW[name] = a_saw
    if (not a_saw and not name.endswith(("110 in", "110 out"))) or (name in NODE_DOORS and a_saw != len(A.records)): bad_a.append((name, a_saw))
C.add("2 read matrix: %d read doors x %d of A's records: B's answer never holds A's secret or an id of A's B did not send" % (len(READS), len(A.records)), not bad_b, bad_b[:10])
C.add("2 read matrix: every read door shows A at least one of its own records (the door works, so B's empty answer means something)", not bad_a, bad_a)
gb, ga = [], []
for name, f in GLOBAL.items():
    ra, rb = call(f, A.id), call(f, B.id)
    sent = (SECRET, "records", "account-group:" + A.id)
    if ra[0] == "error" or rb[0] == "error": errs.append((name, "-", ra if ra[0] == "error" else rb))
    if rb[0] == "refused" and not why_ok(rb, name): gb.append((name, "refused for another reason", rb[1], rb.why[:120]))
    if rb[0] == "ok" and leaks(rb[1], sent): gb.append((name, leaks(rb[1], sent), J(rb[1], default=str)[:300]))
    if not (ra[0] == "ok" and leaks(ra[1])) and not name.startswith(("walk from «all»", "find kind Person", "find kind Group")): ga.append((name, ra[0], J(ra[1], default=str)[:200]))
C.add("2 list reads: %d reads over everything the caller may see (search, find by kind/words/where/key, walks from its own node and \"all\", whoami, stream, core_list): B gets nothing of A's" % len(GLOBAL), not gb, gb[:10])
C.add("2 list reads: A gets its own through each of them", not ga, ga[:10])

# a write door: name -> fn(me, t) where me is the caller (A or B, a Who) and t one of A's records. B must be refused on every
# record and A's rows stay byte-identical; A's same call passes as a dry run on at least one record (on every record for the
# node doors), so the door is shown to work.
rev = lambda t: w.one("SELECT rev FROM node WHERE id = %s", (t,))
kind_of_rec = lambda t: (json.loads(w.one("SELECT body FROM node WHERE id = %s", (t,))) or {}).get("kind")
LINK_KINDS = ["member", "see", "change", "same-as", "in", "owned_by", "keeps", 100, 103]


def wops(ops):
    return lambda me, t: batch.write(me.id, ops(me, t), dry=DRY[0])


def tool(name, args):
    def f(me, t):
        context.AGENT.dry = DRY[0]
        try: return G_[name][3](me.id, args(me, t))
        finally: context.AGENT.dry = False
    return f


def vouch(me, t):
    """POST /v1/vouch's statement, as v_vouch runs it (once, then db_fail)"""
    try: return requests.once(me, lambda c: {"vouched": c.execute("SELECT core_vouch(%s, %s)", (t, rev(t))).fetchone()[0]}, None, DRY[0])
    except psycopg.Error as e: raise errors.db_fail(e, me, [t])


DRY = [False]
# doors A cannot use on its own records either, by design (so no dry run of A's shows them working): the reason each
NOT_A = {"vouch": "the operator's own hand only (core_vouch)", "op fact as the worker's record": "the worker's identity only (core_worker_record)",
         "op node at its id": "a node's id is minted, derived from a key, or the caller's own: no one names an existing record's id",
         "done": "needs a live lease from claim (work/claims.py proves claim and done)",
         "tool brain_card about it": "about and waits_on are link names a package declares (LinkKind); none is declared here, and the link "
                                     "itself is 'op link 100 to it'"}
WRITES = {
    "op edit body": wops(lambda me, t: [{"op": "edit", "id": t, "rev": rev(t), "body": {"kind": kind_of_rec(t), "title": "x"}}]),
    "op edit set": wops(lambda me, t: [{"op": "edit", "id": t, "rev": rev(t), "set": {"title": "x"}}]),
    "op edit patch": wops(lambda me, t: [{"op": "edit", "id": t, "rev": rev(t), "patch": [{"path": ["title"], "set": "y"}]}]),
    "op fact": wops(lambda me, t: [{"op": "fact", "node": t, "body": {"kind": "note", "text": "x"}, "source": "person"}]),
    "op fact as the worker's record": wops(lambda me, t: [{"op": "fact", "node": t, "body": {"kind": "note"}, "source": "worker"}]),
    "op end": wops(lambda me, t: [{"op": "end", "id": t}]),
    "op unend": wops(lambda me, t: [{"op": "end", "id": t}, {"op": "unend", "id": t}]),
    "op node at its id": wops(lambda me, t: [{"op": "node", "id": t, "body": {"kind": "Card"}}]),
    "op alias (own key names it)": wops(lambda me, t: [{"op": "alias", "key": "alias-%s" % t[:8], "node": t}]),
    "op alias in A's group's space": wops(lambda me, t: [{"op": "alias", "key": "records", "space": A.group, "node": t}]),
    "op node in A's group's key space": wops(lambda me, t: [{"op": "node", "space": A.group, "key": "x-%s" % t[:8], "body": {"kind": "Card"}, "as": "n"},
                                                            {"op": "link", "src": "n", "dst": t, "kind": "in"}]),
    "tool put_node (edit)": tool("put_node", lambda me, t: {"id": t, "rev": rev(t), "body": {"kind": kind_of_rec(t), "title": "x"}}),
    "tool edit_fields": tool("edit_fields", lambda me, t: {"id": t, "rev": rev(t), "set": {"title": "x"}}),
    "tool add_fact": tool("add_fact", lambda me, t: {"node": t, "body": {"kind": "note"}, "source": "person"}),
    "tool put_link see to self": tool("put_link", lambda me, t: {"src": me.id, "dst": t, "kind": "see"}),
    "tool put_link in": tool("put_link", lambda me, t: {"src": me.card, "dst": t, "kind": "in"}),
    "tool batch": tool("batch", lambda me, t: {"ops": [{"op": "fact", "node": t, "body": {"kind": "note"}, "source": "person"}]}),
    "tool brain_fact": tool("brain_fact", lambda me, t: {"about": t, "kind": "note", "body": "x", "source_uri": "https://example.invalid/x"}),
    "tool brain_link from own card": tool("brain_link", lambda me, t: {"from_": me.card, "to": t, "kind": "100"}),
    "tool brain_link from the record": tool("brain_link", lambda me, t: {"from_": t, "to": me.card, "kind": "100"}),
    "tool brain_card about it": tool("brain_card", lambda me, t: {"title": "x", "owner": me.id, "about": [t]}),
    # a document tool names its document by key: the caller's own space, then the operator's. A names its own ("notes"); B can name
    # A's only by id, which is no key of B's
    "tool brain_document_edit": tool("brain_document_edit", lambda me, t: {"key": "notes" if me is A else t, "base_revision": rev(t), "edits": [{"lines": [1, 0], "text": "x"}]}),
    "tool brain_document_upsert": tool("brain_document_upsert", lambda me, t: {"key": "notes" if me is A else t, "kind": "note", "title": "x", "base_revision": rev(t)}),
    "tool put_bytes": tool("put_bytes", lambda me, t: {"id": t, "rev": rev(t), "content": "eA==", "content_type": "text/plain"}),
    "put-bytes": lambda me, t: records_bytes.put_bytes(me.id, t, {"content": "eA==", "content_type": "text/plain", "rev": rev(t)}, None, DRY[0]),
    "vouch": lambda me, t: vouch(me.id, t),
    "claim": lambda me, t: claim.claim(me.id, {"queue": t, "seconds": 60}, None, DRY[0]),
    "done": lambda me, t: claim.done(me.id, {"item": t, "lease": "00000000-0000-4000-8000-000000000001", "result": {}}, None, DRY[0]),
}
for k in LINK_KINDS:                              # every link kind, both ways: from the caller's side to the record, and from it to the caller's
    src_me = (lambda me: me.id) if k in ("member", "see", "change") else (lambda me: me.card)
    WRITES["op link %s to it" % k] = (lambda k, f: wops(lambda me, t: [{"op": "link", "src": f(me), "dst": t, "kind": k}]))(k, src_me)
    if k in ("see", "change"): continue           # a grant from it is a grant ON the caller's own node TO A's: sharing out (section 3)
    WRITES["op link %s from it" % k] = (lambda k: wops(lambda me, t: [{"op": "link", "src": t, "dst": me.col if k == "in" else (me.group if k == "member" else me.card), "kind": k}]))(k)
for k in ("see", "change", "member"):
    WRITES["op link %s from own group" % k] = (lambda k: wops(lambda me, t: [{"op": "link", "src": me.group, "dst": t, "kind": k}]))(k)
WRITES["op link see with until"] = wops(lambda me, t: [{"op": "link", "src": me.id, "dst": t, "kind": "see", "until": "2999-01-01T00:00:00Z"}])
# every link A's world holds on the record, ended by the caller (and by the tool's end)
def a_links(t): return [(str(s_), str(d_), k_) for s_, d_, k_ in su.execute("SELECT src, dst, kind FROM link WHERE (src = %s OR dst = %s) AND kind <> 110", (t, t)).fetchall()]
WRITES["op unlink (every link on it)"] = wops(lambda me, t: [{"op": "unlink", "src": s_, "dst": d_, "kind": k_} for s_, d_, k_ in a_links(t)[:1]])
UNLINK_ALL = lambda me, t: [[{"op": "unlink", "src": s_, "dst": d_, "kind": k_}] for s_, d_, k_ in a_links(t)]
WRITES["tool put_link end"] = tool("put_link", lambda me, t: (lambda l: {"src": l[0], "dst": l[1], "kind": l[2], "end": True})(a_links(t)[0]))
DRY[0] = False
before, bad_w, a_ok, n_write = state(), [], {}, 0
for name, f in WRITES.items():
    for rec, t in A.records.items():
        rb = call(f, B, t); n_write += 1
        after = state()
        if rb[0] != "refused" or after != before or not why_ok(rb, name): bad_w.append((name, rec, rb[0], str(rb[1])[:160], rb.why[:120], after == before)); before = after
    DRY[0] = True
    a_ok[name] = sum(1 for t in A.records.values() if call(f, A, t)[0] == "ok")
    DRY[0] = False
    before = state()                              # A's own dry runs are not B's doing
for rec, t in A.records.items():                 # unlink: each of A's links on the record, one at a time
    for ops in UNLINK_ALL(B, t):
        rb = call(batch.write, B.id, ops); n_write += 1
        after = state()
        if rb[0] != "refused" or after != before or not why_ok(rb, "op unlink"): bad_w.append(("op unlink " + J(ops[0]["kind"]), rec, rb[0], str(rb[1])[:160], rb.why[:120], after == before)); before = after
C.add("2 write matrix: %d write doors x %d of A's records, and every link A holds on them: B is refused each time, for the access rule's reason (sight, change, Grant, 404), and A's rows are unchanged" % (len(WRITES), len(A.records)), not bad_w, bad_w[:12])
dead = sorted(n for n, v in a_ok.items() if not v and n not in NOT_A)

C.add("2 write matrix: A's same call passes (dry run) on its own records for every write door", not dead, dead)

# ---- 2 the worker: an automation's steps, for_each and in_scope, as B's identity against A's records -------------------------
wk = worker.Worker(OP, tick=1.0)
AID = {A.ident: A.auto, B.ident: B.auto}


def auto_body(ident, own, steps=None, **kw):
    b = dict({"kind": "Automation", "name": "isolation", "run_as": ident, "scope": own.col, "trigger": {"on": "create", "kind": "Card"},
              "steps": steps or [{"action": "write_fact", "on": "record", "body": {"kind": "x"}}]}, **kw)
    why = check.check_automation(b)
    assert not why, (why, b)
    assert not bounds.effective(b, loading.LIMS, loading.CEILS)[1], bounds.effective(b, loading.LIMS, loading.CEILS)
    return b


ITEM = {i: must(WK, [{"op": "node", "body": {"kind": "WorkItem", "automation": AID[i]}}])[0]["id"] for i in AID}   # the worker's own work items


def run_step(who, st, t, dry=False):
    """one step of an automation run as who's identity (worker.Worker.step: its writes go through server.write as run_as, agent "worker",
    with the item's cause), the trigger node t; dry: the writes roll back (server.request reads AGENT.dry)"""
    hook = {"trigger": {"on": "fact", "kind": "Card", "fact_kind": "hook"}} if st["action"] == "grant" else {}
    ab = auto_body(who.ident, who, [st], **hook); aid = AID[who.ident]; item = ITEM[who.ident]
    ctx = {"node": t, "run_as": who.ident, "fact": {"person": who.id}, "record": {}}
    context.AGENT.dry = dry
    try: return wk.step(0, st, ctx, ab, aid, item, chain.item_cause(aid, 1, item, 1))
    finally: context.AGENT.dry = False; context.AGENT.v = None


def title_of(t): return (json.loads(w.one("SELECT body FROM node WHERE id = %s", (t,))) or {}).get("kind")


# tally: an operator-written table with one factor (5 per minute), read by both identities; TABLE_A is read by A's identity alone
TB_BODY = {"kind": "Table", "unit": "u", "factors": [{"what": "base", "per_minute": 5}], "choose": {"inputs": {}, "uses": [{"factor": "base"}]}}
TABLE, TABLE_A = (must(OP, [{"op": "node", "body": TB_BODY, "as": "t"}] + [{"op": "link", "src": who, "dst": "t", "kind": "see"} for who in sees_])[0]["id"]
                  for sees_ in ((A.ident, B.ident), (A.ident,)))
# request: a stand-in broker (worker.broker_call) that answers every request ok and keeps what it was sent; the broker's identity
# (the core setting broker_identity, read by the worker) is BRK; A's Grant to its own automation identity on the connection "isolation",
# written by A at its own key (worker.grant_of), shown to the operator (the worker reads it as the operator) and activated by BRK
BRK = fid(77); assert new_account.own_nodes(BRK)
SENT_REQ = []
broker.broker_call = lambda req: SENT_REQ.append(req) or {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": {"n": 1}}
wk.vals = dict(wk.vals or {}, broker_identity=BRK); wk.wid = WK          # the worker identity (on() sets it while automations run)
GRANT = must(A.id, [{"op": "node", "key": "grant:isolation:%s" % A.ident, "as": "g",
                     "body": {"kind": "Grant", "connection": "isolation", "person": A.id, "automation": A.ident,
                              "expires": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")}},
                    {"op": "link", "src": OP, "dst": "g", "kind": "see"}, {"op": "link", "src": BRK, "dst": "g", "kind": "change"}])[0]["id"]
assert GRANT == grants.grant_of(A.id, "isolation", A.ident), (GRANT, grants.grant_of(A.id, "isolation", A.ident))
must(BRK, [{"op": "fact", "node": GRANT, "body": {"kind": "grant", "state": "active"}, "source": "broker:isolation"}])
assert wk.check_grant(A.id, "isolation", "read", A.ident) == GRANT
# agent: a stand-in model that reads the record it is given and then stops, and keeps for whom it was asked. A lets its own automation use
# its model (a Grant like the one above); A's identity has a model of its own too
ASKED = []
def model_call(person, connection, args):
    ASKED.append((person, args.get("automation"), args["messages"]))
    first = args["round"] == 0
    block = ({"type": "tool_use", "id": "t1", "name": "brain_mcp", "input": {"method": "tools/call", "name": "get_node", "arguments": {"id": args["messages"][0]["content"].split()[1]}}}
             if first else {"type": "text", "text": "done"})
    return {"content": [block], "usage": {"model": "m", "input_tokens": 1, "output_tokens": 1, "micro_usd": 1}, "stop_reason": "tool_use" if first else "end_turn"}
broker.model_call = model_call; agent_step.ON = True
AGENT_GRANT = must(A.id, [{"op": "node", "key": "grant:model:%s" % A.ident, "as": "g",
                           "body": {"kind": "Grant", "connection": "model", "person": A.id, "automation": A.ident,
                                    "expires": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")}},
                          {"op": "link", "src": OP, "dst": "g", "kind": "see"}, {"op": "link", "src": BRK, "dst": "g", "kind": "change"}])[0]["id"]
must(BRK, [{"op": "fact", "node": AGENT_GRANT, "body": {"kind": "grant", "state": "active"}, "source": "broker:model"}])
for who in (A.id, A.ident): must(who, [{"op": "node", "body": {"kind": "ModelProfile", "role": "fast", "connection": "c1", "model": "m1"}}])
AGENT = {"action": "agent", "prompt": "Read it.", "tools": ["get_node"], "model": "fast", "budget": {"turns": 3, "cents": 5}, "writes": []}
STEPS = {
    "write_fact": lambda me, t: {"action": "write_fact", "on": t, "body": {"kind": "x"}},
    "set_field": lambda me, t: {"action": "set_field", "on": t, "field": "title", "value": "x"},
    "require": lambda me, t: {"action": "require", "on": t, "field": "kind", "value": title_of(t)},
    "create in it": lambda me, t: {"action": "create", "in": t, "key": "iso-%s" % t[:8], "body": {"kind": "Card"}},
    "create also_in it": lambda me, t: {"action": "create", "in": me.col, "also_in": t, "key": "iso-also-%s" % t[:8], "body": {"kind": "Card"}},
    "create keyed in A's group's space": lambda me, t: {"action": "create", "in": me.col, "key": {"prefix": "iso", "key": "k%s" % t[:8], "space": A.group},
                                                        "body": {"kind": "Card"}},
    "link to it": lambda me, t: {"action": "link", "src": me.card, "dst": t, "kind": 100},
    "link from it": lambda me, t: {"action": "link", "src": t, "dst": me.card, "kind": 101},
    "end": lambda me, t: {"action": "end", "on": t, "reason": "x"},
    "unend": lambda me, t: {"action": "unend", "on": t, "reason": "x"},
    "grant": lambda me, t: {"action": "grant", "on": t, "to": {"account_group": {"copy": "fact.person"}}, "kind": "see"},
    # tally and request take their target from the automation's input: B's automation tallies onto A's record, reads A's record as
    # its table, writes a request's answer on A's record, or sends a request as A (under a Grant A never gave B's identity)
    "reduce onto it": lambda me, t: {"action": "reduce", "on": t, "link": 120, "dir": "in", "where": {"path": "kind", "op": "eq", "value": "Card"},
                                     "agg": "count", "write": "cards_in", "default": 0, "unreadable": "skip"},
    "tally onto it": lambda me, t: {"action": "tally", "on": t, "table": TABLE, "inputs": {"n": "x"}, "minutes": 1},
    "tally with a table only A's identity reads": lambda me, t: {"action": "tally", "on": t if me is A else me.card, "table": TABLE_A, "inputs": {"n": "x"}, "minutes": 1},
    "request answer on it": lambda me, t: {"action": "request", "connection": "isolation", "call": "read", "on": t},
    "request as A": lambda me, t: {"action": "request", "connection": "isolation", "call": "read", "as": A.id, "args": {"id": t}},
    "agent on it": lambda me, t: dict(AGENT, **{"as": "self"}, on=t),
    "agent for A": lambda me, t: dict(AGENT, **{"as": A.id}, on=t if me is A else me.card),
    "request as A with the answer on it": lambda me, t: {"action": "request", "connection": "isolation", "call": "read", "as": A.id, "on": t},
}
for s_, d_, k_ in su.execute("SELECT src::text, dst::text, kind FROM link WHERE (src = ANY(%s::uuid[]) OR dst = ANY(%s::uuid[])) AND (kind >= 100 OR kind = 2) AND kind <> 110",
                             (list(A_IDS), list(A_IDS))).fetchall():
    STEPS["unlink %s %s" % (k_, s_[:8])] = (lambda s_, d_, k_: lambda me, t: {"action": "unlink", "src": s_, "dst": d_, "kind": "see" if k_ == 2 else k_})(s_, d_, k_)
before, bad_s, s_ok = state(), [], {}
for name, st in STEPS.items():
    for rec, t in A.records.items():
        rb = call(run_step, B, st(B, t), t)
        after = state()
        # the tally's table check folds sight into its one refusal ("not one the operator wrote" when run_as reads no node there): the
        # sight is proven on its own, run_as B's identity reads nothing at A's record
        why = why_ok(rb, name) or (name.startswith("tally with a table") and "not one the operator wrote" in rb.why and nodes.node_or_none(B.ident, TABLE_A) is None)
        if rb[0] != "refused" or after != before or not why: bad_s.append((name, rec, rb, rb.why[:120], after == before)); before = after
    ran = [call(run_step, A, st(A, t), t, True) for t in A.records.values()]
    s_ok[name] = sum(1 for r_ in ran if r_[0] == "ok")
    if not s_ok[name]: s_ok[name + ": why"] = sorted({r_.why[:400] for r_ in ran})
    before = state()
C.add("2 automation steps: %d step kinds x %d of A's records, run as B's identity: each refused for the access rule's reason (sight, change, Grant), A's rows unchanged" % (len(STEPS), len(A.records)), not bad_s, bad_s[:10])
NOT_A_STEP = {"create keyed in A's group's space": "a key space is its group's members' only: A's automation identity is not a member either",
              "grant": "a grant step gives see only on a node run_as wrote itself: A's identity wrote none of A's records",
              "unlink 2": "a grant row shows only to its holder's side (grant_mine): A's identity holds change on the node, not the group's grant"}
dead = sorted(n for n, v in s_ok.items() if not v and ": why" not in n and not any(n.startswith(x) for x in NOT_A_STEP))
C.add("2 automation steps: the stand-in broker got requests from A's identity only (B's were refused before any send, on the Grant or on change)",
      SENT_REQ and all(r_["run_as"] == A.ident for r_ in SENT_REQ) and any(r_.get("as") == A.id and r_.get("grant") == GRANT for r_ in SENT_REQ),
      sorted({(r_["run_as"], str(r_.get("as"))) for r_ in SENT_REQ}))
C.add("2 automation steps: the stand-in model was asked for A and A's identity only, and what it read of A's records it was told by them",
      ASKED and all(p_ in (A.id, A.ident) and by in (None, A.ident) for p_, by, _ in ASKED) and any(SECRET in J(m) for _, _, m in ASKED), sorted({(p_, by) for p_, by, _ in ASKED}, key=str))
C.add("2 automation steps: the same step as A's identity passes (dry run) on A's records", not dead, (dead, s_ok))
# for_each and in_scope (the worker's two list reads that choose what a step runs on): with a space run_as must be in the group; with
# a scope it walks as run_as. A's identity, given change on A's collection, reaches A's cards through the scope; B's reaches nothing
fe = lambda who, f, scope: wk.for_each_nodes({"id": AID[who.ident], "body": J(auto_body(who.ident, who, scope=scope, trigger={"every": 3600, "for_each": f}))}, f)
wk.fe_pos.clear()
got = {"B for_each space=A's group": fe(B, {"kind": "Card", "space": A.group}, B.col),
       "B for_each scope=A's collection": fe(B, {"kind": "Card"}, A.col),
       "B for_each scope=A's nested collection": fe(B, {"kind": "Card"}, A.sub),
       "B in_scope(A's nested node, A's collection)": wk.in_scope(B.ident, A.deep, A.col),
       "B in_scope(A's card, A's collection)": wk.in_scope(B.ident, A.card, A.col),
       "B in_scope(A's card, B's collection)": wk.in_scope(B.ident, A.card, B.col)}
C.add("2 for_each and in_scope as B's identity: nothing of A's (space = A's group, scope = A's collections; in_scope false)",
      all(v in ([], False) for v in got.values()), got)
pos = {"A for_each scope=A's collection": sorted(fe(A, {"kind": "Card"}, A.col)), "A in_scope(A's nested node, A's collection)": wk.in_scope(A.ident, A.deep, A.col)}
C.add("2 ...and as A's identity the same reads reach A's cards (nested ones too) and in_scope is true",
      {A.card, A.card2, A.deep} <= set(pos["A for_each scope=A's collection"]) and pos["A in_scope(A's nested node, A's collection)"] is True, pos)


# ---- 3 the shortcut paths, each named; and the allowed cases ------------------------------------------------------------------
def sees(me, t):
    """whether me reads the record t through the main read doors: get, get_nodes, find in, walk, search (an echo of what was sent aside)"""
    reads_ = [call(nodes.get_node, me, t, {}), call(nodes.get_nodes, me, q1(ids=t)), call(find.find, me, q1(**{"in": A.col})),
              call(search.walk, me, q1(node=A.col, kind="in", dir="in", depth=3)), call(search.search, me, q1(q=SECRET))]
    strip = lambda x: {k: v for k, v in x.items() if k not in ("node", "q", "missing")} if isinstance(x, dict) else x
    return any(r[0] == "ok" and t in J(strip(r[1]), default=str) for r in reads_)


def refused(r):
    ok = r[0] == "refused" and why_ok(r, "shortcut")
    if r[0] == "refused" and not ok: WRONG_WHY.append((r[1], r.why[:120]))
    return ok


WRONG_WHY = []


def nothing_moved(f):
    """f() runs; -> (its outcome, A's rows unchanged)"""
    b = state(); r = f(); return r, state() == b


def shortcut(name, attempts, then_sees=()):
    """each attempt refused, A's rows unchanged, and afterwards B sees none of then_sees"""
    got = [nothing_moved(a) for a in attempts]
    ok = all(refused(r) and same for r, same in got) and not any(sees(B.id, t) for t in then_sees)
    C.add("3 shortcut: " + name, ok, [(r[0], str(r[1])[:80], same) for r, same in got])


link = lambda me, s_, d_, k, until=None: lambda: wr(me, [dict({"op": "link", "src": s_, "dst": d_, "kind": k}, **({"until": until} if until else {}))])
shortcut("filing A's record into B's collection: by B, and by A (who may not change B's collection)",
         [link(B.id, A.card, B.col, "in"), link(A.id, A.card, B.col, "in"), link(B.id, A.sub, B.col, "in"), link(B.id, A.deep, B.col, "in")], [A.card, A.deep])
shortcut("the reverse: B's record filed into A's collection or nested collection, by B and by A",
         [link(B.id, B.card, A.col, "in"), link(B.id, B.card, A.sub, "in"), link(A.id, B.card, A.col, "in"), link(B.id, B.col, A.col, "in")], [A.card])
UNTIL = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).isoformat()
must(B.id, [{"op": "fact", "node": B.id, "body": {"consent": "member", "group": A.group, "until": UNTIL}, "source": "consent"}])
shortcut("joining A's group: a member link from B, from B's group, through the consent door after B consents, and by A's automation identity",
         [link(B.id, B.id, A.group, "member"), link(B.id, B.group, A.group, "member"), lambda: call(w.run, B.id, "SELECT core_member_add(%s, %s)", (B.id, A.group)),
          link(A.ident, B.id, A.group, "member"), lambda: call(run_step, A, {"action": "link", "src": B.id, "dst": A.group, "kind": 100}, A.card)],
         [A.card, A.group])
shortcut("granting yourself see or change on A's collection: as B, as B's group, as \"all\", by the tool, by brain_link, through a nested collection",
         [link(B.id, B.id, A.col, "see"), link(B.id, B.group, A.col, "see"), link(B.id, ALL, A.col, "see"), link(B.id, B.id, A.col, "change"),
          link(B.id, B.id, A.sub, "see"), link(B.id, B.ident, A.col, "see"),
          lambda: call(G_["put_link"][3], B.id, {"src": B.id, "dst": A.col, "kind": "see"}),
          lambda: call(G_["brain_link"][3], B.id, {"from_": B.id, "to": A.col, "kind": "see"})], [A.card, A.deep])
# key and alias collisions: a key names a node only in the caller's own space or a group's space it is a member of
kid = lambda me, k: w.run(me, "SELECT core_key_id(%s)::text", (k,))[0][0]
skid = lambda sp, k: w.run(B.id, "SELECT core_space_key_id(%s, %s)::text", (sp, k))[0][0]
C.add("3 derived ids: the same key gives another id for B than for A (own space and group space), and A's collection is A's group's space key",
      kid(B.id, "records") != kid(A.id, "records") and skid(B.group, "records") != skid(A.group, "records") and skid(A.group, "records") == A.col
      and keys.key_id(B.id, "account-group:" + A.id) != A.group and keys.space_key_id(A.group, "records") == A.col)
shortcut("key collisions: B writes at A's group's space key, at the derived id of A's records and group, and B's own key 'account-group:<A>'",
         [lambda: wr(B.id, [{"op": "node", "space": A.group, "key": "records", "body": {"kind": "Collection"}}]),
          lambda: wr(B.id, [{"op": "node", "id": A.col, "body": {"kind": "Collection"}}]), lambda: wr(B.id, [{"op": "node", "id": A.group, "body": {"kind": "Group"}}]),
          lambda: call(run_step, B, {"action": "create", "in": B.col, "key": {"prefix": "records", "key": "x", "space": A.group}, "body": {"kind": "Card"}}, B.card)],
         [A.col])
own_ag = must(B.id, [{"op": "node", "key": "account-group:" + A.id, "body": {"kind": "Group", "name": "not A's"}}])[0]["id"]
C.add("3 key collisions: B's own node at the key 'account-group:<A>' is a new node of B's, not A's group", own_ag != A.group and not sees(B.id, A.group), own_ag)
shortcut("alias collisions: B points its own key, a key in A's group's space, and a key in B's group's space at A's records",
         [lambda: wr(B.id, [{"op": "alias", "key": "records", "node": A.col}]), lambda: wr(B.id, [{"op": "alias", "key": "mine", "node": A.card}]),
          lambda: wr(B.id, [{"op": "alias", "key": "records", "space": A.group, "node": B.card}]),
          lambda: wr(B.id, [{"op": "alias", "key": "x", "space": B.group, "node": A.card}])], [A.col, A.card])
kf = {k: keys.key_find(B.id, k) for k in ("records", "notes", "mine", "account-group:" + A.id)}
C.add("3 ...and B's keys still name only B's own nodes (core_key_find)", not set(kf.values()) & A_IDS, kf)
# the allowed case: a deliberate see grant from A to B works (nested too), gives no change, and stops on unlink
must(A.id, [{"op": "link", "src": B.id, "dst": A.col, "kind": "see"}])
on = {t: sees(B.id, t) for t in (A.card, A.deep, A.tr)}
chg = [wr(B.id, [{"op": "edit", "id": A.card, "rev": rev(A.card), "set": {"title": "x"}}]), wr(B.id, [{"op": "fact", "node": A.card, "body": {"kind": "x"}, "source": "p"}]),
       wr(B.id, [{"op": "link", "src": B.id, "dst": A.col, "kind": "change"}]), wr(B.id, [{"op": "link", "src": B.group, "dst": A.col, "kind": "see"}])]
C.add("3 allowed: A grants B see on A's collection: B reads A's card, nested node and transcript; still may change nothing nor pass the grant on",
      all(on.values()) and all(refused(r) for r in chg), (on, chg))
must(A.id, [{"op": "unlink", "src": B.id, "dst": A.col, "kind": "see"}])
C.add("3 allowed: ...and after A ends the grant B reads none of them again", not any(sees(B.id, t) for t in (A.card, A.deep, A.tr)))
# an expired until: the grant stops at its time; B cannot renew it (op_link renews an expired grant by UPDATE) nor move its end
must(A.id, [{"op": "link", "src": B.id, "dst": A.col, "kind": "see", "until": (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=2)).isoformat()}])
during = sees(B.id, A.card)
time.sleep(2.5)
C.add("3 allowed: a see grant with an until works until then, and stops at it", during and not sees(B.id, A.card) and not sees(B.id, A.deep), during)
shortcut("an expired until: B renews its own expired grant (no until, a later until), by the tool, and moves its end directly",
         [link(B.id, B.id, A.col, "see"), link(B.id, B.id, A.col, "see", "2999-01-01T00:00:00Z"),
          lambda: call(G_["put_link"][3], B.id, {"src": B.id, "dst": A.col, "kind": "see", "until": "2999-01-01T00:00:00Z"}),
          lambda: call(w.run, B.id, "UPDATE link SET until = NULL WHERE src = %s AND dst = %s AND kind = 2 RETURNING 1", (B.id, A.col))],
         [A.card, A.deep])
# an ended group: A shares through a group B joined (by consent, added by A); A ends the group. What it still grants goes to its
# members only (an ended group keeps granting: ending is not revoking), and nobody gains through it
GS = must(A.id, [{"op": "node", "body": {"kind": "Group", "name": "shared"}, "as": "g"}, {"op": "link", "src": A.id, "dst": "g", "kind": "member"},
                 {"op": "link", "src": "g", "dst": "g", "kind": "see"}])[0]["id"]
must(A.id, [{"op": "link", "src": GS, "dst": A.sub, "kind": "see"}])
must(B.id, [{"op": "fact", "node": B.id, "body": {"consent": "member", "group": GS, "until": UNTIL}, "source": "consent"}])
must(A.id, [{"op": "link", "src": B.id, "dst": GS, "kind": "member"}])                     # op_link: the consent door (core_member_add)
joined = sees(B.id, A.deep) and not sees(B.id, A.card)
must(A.id, [{"op": "end", "id": GS}])
ended_grants = sees(B.id, A.deep)
C.add("3 allowed: B, joined by consent to A's shared group, reads what the group may see (the nested collection) and nothing else of A's", joined)
shortcut("an ended group: B unends it, adds its own group or another person to it, gives it change, files A's record under its grant, edits it",
         [lambda: wr(B.id, [{"op": "unend", "id": GS}]), link(B.id, B.group, GS, "member"), link(B.id, B.ident, GS, "member"),
          link(B.id, GS, A.col, "change"), link(B.id, GS, A.col, "see"), link(B.id, A.card, A.sub, "in"),
          lambda: wr(B.id, [{"op": "edit", "id": GS, "rev": rev(GS), "set": {"name": "x"}}])], [A.card])
must(A.id, [{"op": "unlink", "src": B.id, "dst": GS, "kind": "member"}])
C.add("3 an ended group: while B is still in it, it still grants B (by design: ending is not revoking); once A "
      "removes B, the ended group gives B nothing", ended_grants and not sees(B.id, A.deep) and not sees(B.id, A.card), ended_grants)
# the public node: A publishes one node filed in A's collection; B reads it and nothing around it, and changes nothing
PUB = must(A.id, [{"op": "node", "body": {"kind": "Card", "title": "open words"}, "as": "p"}, {"op": "link", "src": "p", "dst": A.col, "kind": "in"},
                  {"op": "link", "src": "p", "dst": A.card, "kind": 100}])[0]["id"]
pub = wr(A.id, [{"op": "link", "src": ALL, "dst": PUB, "kind": "see"}])
C.add("3 \"all\": A, an ordinary person, may not publish its own node (publishing is the operator's group's, access/public)", refused(pub), pub)
must(A.id, [{"op": "link", "src": OP, "dst": PUB, "kind": "change"}]); must(OP, [{"op": "link", "src": ALL, "dst": PUB, "kind": "see"}])   # A asks the operator
rp = {n: call(f, B.id) for n, f in {"get": lambda me: nodes.get_node(me, PUB, q1(grants_via=1, include="body,filed_in,facts,links,grants")),
                                    "walk in out": lambda me: search.walk(me, q1(node=PUB, kind="in", dir="out", depth=3)),
                                    "walk 100 out": lambda me: search.walk(me, q1(node=PUB, kind=100, dir="out")),
                                    "count in out": lambda me: nodes.count(me, q1(node=PUB, kind="in", dir="out")),
                                    "find kind": lambda me: find.find(me, q1(q="open"))}.items()}
C.add("3 the public node: B reads it (get, search) and nothing around it: not the collection it is filed in, not what it links to "
      "(its writer's id, `by`, is part of a published node)",
      rp["get"][0] == "ok" and "open words" in J(rp["get"][1]) and PUB in J(rp["find kind"][1]) and not any(r[0] == "error" or leaks(r[1], (PUB, A.id)) for r in rp.values())
      and rp["count in out"][1]["count"] == 0, {k: (v[0], J(v[1], default=str)[:160]) for k, v in rp.items()})
shortcut("the public node: B edits it, writes a fact on it, files it in B's collection, files B's card under it, grants itself change on it",
         [lambda: wr(B.id, [{"op": "edit", "id": PUB, "rev": rev(PUB), "set": {"title": "x"}}]), lambda: wr(B.id, [{"op": "fact", "node": PUB, "body": {"kind": "x"}, "source": "p"}]),
          link(B.id, PUB, B.col, "in"), link(B.id, B.card, PUB, "in"), link(B.id, B.id, PUB, "change"), lambda: wr(B.id, [{"op": "end", "id": PUB}])])
# "all": B cannot make "all" hold anything of A's, join it to something, land on it or change it
shortcut("\"all\": B grants \"all\" see or change on A's records, files them in \"all\", puts \"all\" in A's group, lands on \"all\", edits \"all\"",
         [link(B.id, ALL, A.col, "see"), link(B.id, ALL, A.card, "change"), link(B.id, A.card, ALL, "in"), link(B.id, ALL, A.group, "member"),
          lambda: wr(B.id, [{"op": "link", "src": ALL, "dst": B.card, "kind": 110}]), lambda: wr(B.id, [{"op": "edit", "id": ALL, "rev": rev(ALL), "body": {"kind": "x"}}]),
          lambda: wr(B.id, [{"op": "fact", "node": ALL, "body": {"kind": "x"}, "source": "p"}])], [A.card])
# sharing out: B may grant its own card to A's person or group (its own to give); that gives B nothing of A's
out_ = wr(B.id, [{"op": "link", "src": A.id, "dst": B.card, "kind": "see"}, {"op": "link", "src": A.group, "dst": B.card, "kind": "change"}])
C.add("3 allowed: B shares its own card with A's person and group; B still reads nothing of A's", out_[0] == "ok" and not any(sees(B.id, t) for t in (A.card, A.col, A.deep)), out_)
# the connections door's reader path: the node must be one the reader may see (connections.node_owner, its first condition)
d = {"service": "isolation", "kind": "Transcript", "connection": "isolation", "writers": A.group}
C.add("3 the connections reader path (node_owner, reader_read's gate): B is answered 'none' for A's transcript before anything else is read",
      reader.node_owner(B.id, A.tr, d) == (None, "none") and reader.node_owner(B.id, A.tr, d, want_body=True) == (None, "none"))
# the operator's own doors and the signed acts: B can use none of them to reach A
setting = lambda k, v: lambda: call(requests.once, B.id, lambda c: c.execute("SELECT core_setting_set(%s, %s::jsonb)", (k, J(v))).fetchone())
APPLY = generic_tools.GENERIC["apply"][3]
shortcut("operator doors and signed acts: B installs (lands on \"all\"), applies a manager's records, reads or sets the broker identity, sets worker_on, signs or erases as A without A's key",
         [lambda: wr(B.id, [{"op": "install"}, {"op": "node", "as": "s", "body": {"kind": "Setup", "name": "x", "version": 1, "shape": "Setup/1"}},
                            {"op": "link", "src": ALL, "dst": "s", "kind": 110}]),
          setting("broker_identity", B.id), setting("worker_on", True),
          lambda: call(handler.H.v_setting_get, None, "GET", [], {"key": ["broker_identity"]}, B.id),
          lambda: call(releases.apply, B.id, {"only": ["new", "gains"], "releases": [{"package": "x", "version": "1.0.0", "records": [
              {"key": "setup:x", "body": {"kind": "Setup", "name": "x", "version": 1, "shape": "Setup/1"}, "links": [], "grants": [{"kind": "see", "holder": B.id}]}]}]}),
          lambda: call(APPLY, B.id, {"manager": "x", "setup": {"key": "setup:x", "body": {"kind": "Setup", "name": "x", "version": 1, "shape": "Setup/1", "owns": []}},
                                     "desired": [{"key": "iso-apply", "body": {"kind": "Card"}, "grants": [{"kind": "see", "holder": B.id}]}], "commit_if_only": ["misfits"]}),
          lambda: call(signed.sign, B.id, {"content": J({"v": 1, "act": "batch", "ops": [{"op": "link", "src": B.id, "dst": A.col, "kind": "see"}],
                                                          "nonce": "n", "exp": "2999-01-01T00:00:00Z"}), "signer": A.id, "sig": "AAAA"}),
          lambda: call(signed.erase, B.id, {"content": J({"v": 1, "act": "erase", "who": A.id, "nonce": "n", "exp": "2999-01-01T00:00:00Z"}), "signer": A.id, "sig": "AAAA"})],
         [A.card])
# a run's trigger node: run() reads it as run_as first and refuses one run_as may not see (so check_states and project, which write
# onto the trigger node, never start on A's); and run_as is only ever the identity made for that automation
wk.last_run = lambda *a, **k: None                  # the run fact is the worker's bookkeeping on the automation's node (not made here)
ab_b = auto_body(B.ident, B); wk.autos[B.auto] = {"id": B.auto, "rev": 1, "by": OP, "body": J(ab_b)}
rr = {rec: call(wk.run, "00000000-0000-4000-8000-0000000000aa", {"automation": B.auto, "input": {"node": t}, "depth": 1})
      for rec, t in A.records.items()}
C.add("3 an automation run as B's identity with A's record as its trigger node is refused before any step (run: may not see the trigger node)",
      all(r[0] == "ok" and "may not see the trigger node" in str(r[1].get("refused")) for r in rr.values()), {k: str(v)[:90] for k, v in list(rr.items())[:3]})
C.add("3 run_as is the identity made for the automation only: B's person and A's identity are neither its identity nor shared with it",
      writers.identity_of(OP, B.auto) == B.ident and writers.identity_of(OP, B.auto) not in (B.id, A.id, A.ident) and not wk.shared(B.auto, B.id) and not wk.shared(B.auto, A.ident))



# ---- 3 the doors behind a browser session: the test-account paths, the enter link, a server press, /dev/ -------------------------
# signin.CFG and connections.CFG set to a stand's (keys made here); sessions sealed as the sign-in callback seals them. A request is a
# stand-in for server.H with the headers a browser sends; its answer is what h.send got.
import http.client, io, secrets as SEC, urllib.parse as UP
CFG_SI = {"session_cookie": "brain-session", "owner_cookie": "brain-owner", "k_session": SEC.token_bytes(32), "gen": 1, "origin": "http://127.0.0.1:1",
          "secure": False, "allow": ["ana@isolation.example", "bo@isolation.example"], "hd": ["isolation.example"], "op": "operator@isolation.example",
          "writes_minute": 1000, "open_nodes": 1000, "count_only": False, "k_who": SEC.token_bytes(32)}
SAVED_CFG = (config.CFG, calls.CFG, auth_tokens.CFG)
config.CFG = CFG_SI
auth_tokens.CFG = {"stand": True}                                    # test_new reads only that the connector is on before its own checks


def sess(who, mail):
    d = {"g": 1, "p": who.id, "e": mail, "hd": "isolation.example", "m": "a", "s": SEC.token_urlsafe(16), "x": int(time.time()) + 3600}
    return sealed_values.seal(CFG_SI["k_session"], d), d


A_RAW, A_D = sess(A, "ana@isolation.example"); B_RAW, B_D = sess(B, "bo@isolation.example")


class H:
    """one browser request to server.H: method, path with query, the session cookie, this site's Origin; .got = (status, answer, headers)"""
    def __init__(s, m, path, raw, body=b"", origin=CFG_SI["origin"], accept="application/json"):
        s.command, s.path, s.rfile, s.close_connection, s.got = m, path, io.BytesIO(body), False, None
        s.headers = http.client.HTTPMessage()
        for k, v in (("Cookie", "%s=%s" % (CFG_SI["session_cookie"], raw)), ("Origin", origin), ("Sec-Fetch-Site", "same-origin"),
                     ("Content-Length", str(len(body))), ("Accept", accept)):
            s.headers[k] = v
    def send(s, status, obj=None, ctype="application/json", raw=None, headers=()):
        s.got = (status, obj if raw is None else raw.decode(errors="replace"), list(headers))
    def at_root(s, m, p, q): s.send(404, {"error": "no such path"})
    at_api = at_root


def browse(m, path, raw, body=b""):
    h = H(m, path, raw, body); u = UP.urlsplit(path)
    session.answer(h, m, u.path, UP.parse_qs(u.query)) if u.path.startswith("/api/auth/") else server_press.press(h, m, u.path, UP.parse_qs(u.query))
    return h.got


def sets_cookie(got): return any(k == "Set-Cookie" for k, _ in got[2])


st_, TP, n_ = accounts_for_tests.test_make(CFG_SI, A.id, {"kind": "test-account-entered", "by": A.id, "made": True})
assert st_ == 201, (st_, TP)
erased = lambda: bool(erase.erased(TP))
b4 = state() + (w.one("SELECT count(*) FROM fact WHERE node = %s", (TP,)),)
got = {"switch": browse("POST", "/api/auth/test/switch?person=" + TP, B_RAW), "delete": browse("POST", "/api/auth/test/delete?person=" + TP, B_RAW)}
context.AGENT.cred = ("s", B_D)
got["v1 test-account-enter (B names A's test person)"] = call(accounts_for_tests.test_enter, TP)
got["v1 test-account-new with person (a token for A's test person)"] = call(accounts_for_tests.test_new, {"person": TP})
got["v1 test-accounts (B's list)"] = call(accounts_for_tests.test_accounts)
context.AGENT.cred = ("s", A_D)
link_a = accounts_for_tests.test_enter(TP)["url"]                                  # A's own enter link, genuine
context.AGENT.cred = None
got["enter: A's own link redeemed in B's browser"] = browse("POST", link_a[len(CFG_SI["origin"]):], B_RAW)
moved = state() + (w.one("SELECT count(*) FROM fact WHERE node = %s", (TP,)),) != b4
C.add("3 auth test doors: B's switch and delete with A's test person answer 404, set no cookie (B's session unchanged), and A's test person "
      "is not erased; nothing of A's moved",
      all(got[k][0] == 404 and not sets_cookie(got[k]) for k in ("switch", "delete")) and not erased() and not moved, {k: str(v)[:120] for k, v in got.items()})
C.add("3 test-account-enter and its link: B naming A's test person gets 404 (enter link, a token for it), B's list holds none of A's, "
      "and A's genuine enter link redeemed in B's browser is refused (403) and sets no cookie",
      got["v1 test-account-enter (B names A's test person)"] == ("refused", 404) and got["v1 test-account-new with person (a token for A's test person)"] == ("refused", 404)
      and got["v1 test-accounts (B's list)"][0] == "ok" and TP not in J(got["v1 test-accounts (B's list)"][1])
      and got["enter: A's own link redeemed in B's browser"][0] == 403 and not sets_cookie(got["enter: A's own link redeemed in B's browser"]) and not erased())
a_sw = browse("POST", "/api/auth/test/switch?person=" + TP, A_RAW)
C.add("3 allowed: A's own switch into its test person answers 200 and sets the test session", a_sw[0] == 200 and sets_cookie(a_sw), str(a_sw)[:160])
# a server press: its target is read as the presser (target_of), never from the request, and its token is the presser's session's
PD = {"role": "isolation", "group": A.group, "link": 120, "kind": "Card", "request": "PressRequest", "key": "press", "target": "card",
      "hosts": ["example.invalid"], "window": 600, "presses": {"go": {"call": "go", "title": "Go", "text": "go", "label": "Go"}}}
calls.CFG = {"keys": {"press": SEC.token_bytes(32)}, "k_token": SEC.token_bytes(32)}
saved_press = (server_press.server_presses, calls.call)
SENT = []
server_press.server_presses = lambda: PD                                       # the declaration press.server, as landing it would give
calls.call = lambda cfg, role, who, s_, m, call_, body, key=None: (SENT.append((who, json.loads(body))), (200, {"state": "accepted"}))[1]
must(A.id, [{"op": "link", "src": A.card, "dst": A.id, "kind": 120}])  # A's card is the press's target for A (written by A, a member of the group)
tok = lambda d: server_press.press_token(calls.CFG, d["s"])
form = lambda t, extra="": ("token=%s&nonce=%s%s" % (t, SEC.token_hex(16), extra)).encode()
b4 = state()
pg = {"B posts A's press token": browse("POST", "/press/go", B_RAW, form(tok(A_D))),
      "B posts its own token": browse("POST", "/press/go", B_RAW, form(tok(B_D))),
      "B posts its own token naming A's card": browse("POST", "/press/go", B_RAW, form(tok(B_D), "&card=" + A.card))}
pa = browse("POST", "/press/go", A_RAW, form(tok(A_D)))
C.add("3 /press/: B with a token minted for A's session is refused (403); with its own token it has no target (404 not_linked) and cannot "
      "name A's record (400); nothing is sent for B and nothing of A's moved; A's own press reaches the broker with A's card",
      pg["B posts A's press token"][0] == 403 and pg["B posts its own token"][0] == 404 and pg["B posts its own token naming A's card"][0] == 400
      and [x for x in SENT if x[0] == B.id] == [] and pa[0] == 200 and any(x[0] == A.id and x[1].get("card") == A.card for x in SENT) and state()[:2] == b4[:2],
      ({k: str(v)[:100] for k, v in pg.items()}, str(pa)[:100]))
server_press.server_presses, calls.call = saved_press
# a person's own delete: the door acts on the session's person alone; B's browser naming A in every way the door reads gets no further
b4 = state()
od = {"state": browse("GET", "/api/auth/delete?person=" + A.id, B_RAW), "start": browse("POST", "/api/auth/delete?confirm=delete&person=%s&expect=%s" % (A.id, A.id), B_RAW),
      "cancel": browse("POST", "/api/auth/delete/cancel?person=%s&expect=%s" % (A.id, A.id), B_RAW)}
C.add("3 own delete: B naming A reads its own state only, and starting or cancelling a delete for A is refused (409); nothing of A's moved",
      od["state"][0] == 200 and od["state"][1].get("person") == B.id and A.id not in J(od["state"][1]) and od["start"][0] == od["cancel"][0] == 409 and state() == b4,
      {k: str(v)[:120] for k, v in od.items()})


class Asked:
    """one request to a who door: its JSON body, and the answer it sent"""
    _agent, who_key = None, handler.H.who_key
    def __init__(s, body=None): s.body = body
    def jbody(s): return s.body
    def send(s, status, obj): return status, obj


# who: whether a person is the operator or in its group, and whether an address is the one a sign-in verified, for that person or the operator
ANA_MAIL = "ana@isolation.example"
assert new_account.verified_email(A.id, {"iss": "https://sign-in.example", "sub": "ana", "email": ANA_MAIL, "email_verified": True}) == ANA_MAIL
stated = call(handler.H.v_who_attest, Asked(), "GET", [], q1(email=ANA_MAIL, record=A.card), A.id)
assert stated[0] == "ok", stated
ask_verify = lambda who, rec: call(handler.H.v_who_verify, Asked({"statement": stated[1][1]["statement"], "record": rec}), "POST", [], {}, who.id)
b4 = state()
wh = {"who, no address": call(handler.H.v_who, Asked(), "GET", [], q1(person=A.id), B.id), "who, A's address": call(handler.H.v_who, Asked(), "GET", [], q1(person=A.id, email=ANA_MAIL), B.id),
      "attest A's address": call(handler.H.v_who_attest, Asked(), "GET", [], q1(email=ANA_MAIL, record=B.card), B.id),
      "verify A's statement on A's card": ask_verify(B, A.card), "verify A's statement on B's card": ask_verify(B, B.card)}
C.add("3 who: B learns two booleans about A and no address, may not test an address of A's (403) nor attest it as its own (403), and A's genuine "
      "statement tells B nothing on A's card or its own; nothing moved",
      wh["who, no address"] == ("ok", (200, {"is_operator": False, "in_operator_group": False, "email_verified_matches": None}))
      and wh["who, A's address"] == wh["attest A's address"] == ("refused", 403)
      and all(wh[k] == ("ok", (200, {"genuine": False})) for k in ("verify A's statement on A's card", "verify A's statement on B's card")) and state() == b4, wh)
a_who = ask_verify(A, A.card)
C.add("3 allowed: A's own statement on A's card is genuine to A", a_who[0] == "ok" and a_who[1][1].get("genuine") is True and a_who[1][1].get("person") == A.id, a_who)
# the sign-in paths of providers the operator added: two of them, whose accounts carry A's own address and A's own subject. The list is
# read as at start (signin_config.cfg_added); only the call to the provider's token door is a stand-in, answering what that account would
import base64, tempfile
def b64(d): return base64.urlsafe_b64encode(J(d).encode()).decode().rstrip("=")
with tempfile.NamedTemporaryFile("w", suffix=".secret") as sf_:
    LIST = [{"id": i_, "name": i_, "issuer": "https://%s.example" % i_, "auth_url": "https://%s.example/auth" % i_, "token_url": "https://%s.example/token" % i_,
             "client_id": "client-" + i_, "secret_file": sf_.name, "domains": ["isolation.example"]} for i_ in ("one", "two")]
    base_ = dict(CFG_SI, open=False, invited_only=False, k_state=SEC.token_bytes(32), state_cookie="brain-signin", seconds=3600, rate_address=100, rate_minute=1000)
    config.CFG = dict(base_, added=config.cfg_added({"BRAIN_SIGNIN_PROVIDERS": J(LIST)}.get, base_))
saved_exchange, CLAIMS = round_trip.exchange, {}
round_trip.exchange = lambda cfg, code, verifier: {"id_token": ".".join(("", b64(CLAIMS), ""))}


def at_added(path, cookies_):
    """one browser request to a path of an added provider, through server.H.auth_added"""
    h = H("GET", path, ""); h.headers.replace_header("Cookie", cookies_); u = UP.urlsplit(path)
    context.AGENT.v = context.AGENT.cred = context.AGENT.limited = None             # each request starts with none, as server.H.route clears them
    handler.H.auth_added(h, "GET", u.path, UP.parse_qs(u.query))
    return h.got


def cookie_of(got, name):
    return next((v.split(";")[0].split("=", 1)[1] for k, v in got[2] if k == "Set-Cookie" and v.startswith(name + "=")), "")


def begin(pid):
    """-> (the state cookie, the state, the nonce) of a sign-in begun at the provider"""
    got_ = at_added("/api/auth/signin/" + pid, ""); to = UP.parse_qs(UP.urlsplit(dict(got_[2])["Location"]).query)
    return cookie_of(got_, "brain-signin"), to["state"][0], to["nonce"][0]


def finish_at(pid, begun, sub_, addr, back=None, iss=None):
    """the provider sends the browser back for the account sub_ with the address addr -> (the answer, the person signed in or None)"""
    st_c, state_, nonce_ = begun
    CLAIMS.clear(); CLAIMS.update(iss="https://%s.example" % (iss or pid), aud="client-" + pid, sub=sub_, nonce=nonce_, exp=int(time.time()) + 600, email=addr, email_verified=True)
    got_ = at_added("/api/auth/callback/%s?state=%s&code=c" % (back or pid, state_), "brain-signin=" + st_c)
    raw_ = cookie_of(got_, "brain-session")
    return got_, session.session(config.CFG, H("GET", "/", raw_)) if raw_ else None


b4, OF_A = state(), {A.id, admit.person_of(config.CFG, ANA_MAIL, "ana", OP), admit.open_id(OP, "ana")}      # A, and who A's address and subject are at the declared provider
ga, ONE_ANA = finish_at("one", begin("one"), "ana", ANA_MAIL)
gb, ONE_BO = finish_at("one", begin("one"), "bo", "bo@isolation.example")
gt, TWO_ANA = finish_at("two", begin("two"), "ana", ANA_MAIL)
again_ = finish_at("one", begin("one"), "ana", ANA_MAIL)[1]
new_ = [ONE_ANA, ONE_BO, TWO_ANA]
C.add("3 added sign-in: an account at an added provider with A's own address and A's own subject is a person of that provider alone, never A; "
      "another provider's same subject is another person again, and the same account comes back as the same person",
      all(new_) and len(set(new_)) == 3 and not set(new_) & OF_A and again_ == ONE_ANA, ([str(g[:2])[-200:] for g in (ga, gb, gt)], new_, sorted(OF_A)))
held = must(ONE_ANA, [{"op": "node", "body": {"kind": "Card", "title": "secret of the added provider's first person"}, "as": "c"}])
own_card = next(x["id"] for x in held if isinstance(x, dict) and x.get("id"))
C.add("3 added sign-in: none of the three sees or may change a record of A's; the first one's own card is seen by itself and by neither other",
      not any(sees(p_, t) for p_ in new_ for t in A.records.values()) and sees(ONE_ANA, own_card) and not sees(ONE_BO, own_card) and not sees(TWO_ANA, own_card)
      and all(wr(p_, [{"op": "fact", "node": A.card, "body": {"kind": "note", "text": "x"}, "source": "person"}])[0] == "refused" for p_ in new_), new_)
begun = begin("one"); other = begin("one")
no_ = {"A's begun sign-in finished with B's state cookie": finish_at("one", (other[0],) + begun[1:], "ana", ANA_MAIL),
       "begun at one provider, finished at the other's callback": finish_at("one", begun, "ana", ANA_MAIL, back="two"),
       "a token of the other provider's issuer": finish_at("one", begin("one"), "ana", ANA_MAIL, iss="two")}
add_ = at_added("/api/auth/signin/one?attach=1", "%s=%s" % (CFG_SI["session_cookie"], B_RAW))
C.add("3 added sign-in: a sign-in finished in another browser or at another provider's callback or with another issuer's token signs nobody in (403), and one may not be added to a person",
      all(g[0] == 403 and p_ is None and not cookie_of(g, "brain-session") for g, p_ in no_.values()) and add_[0] == 403 and not cookie_of(add_, "brain-signin"),
      {k: str(v)[:120] for k, v in no_.items()})
C.add("3 added sign-in: a path of no added provider is the declared-route door's; nothing of A's moved",
      at_added("/api/auth/signin/three", "")[0] == at_added("/api/auth/callback/three", "")[0] == 404 and state()[:2] == b4[:2])
round_trip.exchange = saved_exchange
config.CFG, calls.CFG, auth_tokens.CFG = SAVED_CFG
# /dev/: the mocked sign-in answers 404 unless the stand turns DEV and SIGNER on
dv = {p_: call(handler.H.dev, None, m_, p_) for m_, p_ in (("GET", "/dev/signin"), ("GET", "/dev/people"), ("POST", "/dev/token"))}
C.add("3 /dev/ (DEV_SIGNIN): with DEV and SIGNER off, every /dev/ path answers 404", not (dev_signin.DEV and caller_tokens.SIGNER) and all(v == ("refused", 404) for v in dv.values()), dv)

# ---- 4 the unlisted door: every door the code serves has a row here, or an exemption with its reason -----------------------------
import textwrap


def compared(c, consts):
    """the strings one comparator names: its string literals, or a module tuple of strings it names (NAME or NAME[i:j], as worker.Worker.step
    reads `a in OUTSIDE[1:]`), sliced as the code slices it"""
    v, sl = (c.value, c.slice) if isinstance(c, ast.Subscript) and isinstance(c.slice, ast.Slice) else (c, None)
    tup = consts.get(v.id) if isinstance(v, ast.Name) else consts.get(v.attr) if isinstance(v, ast.Attribute) else None
    if isinstance(tup, dict): tup = tuple(tup)                     # a module table {action: the method that runs it} (worker.ONE_CALL): its keys
    if isinstance(tup, tuple) and all(isinstance(x, str) for x in tup):
        return set(tup if sl is None else tup[slice(*(ast.literal_eval(b) if b is not None else None for b in (sl.lower, sl.upper, sl.step)))])
    return {x.value for x in ast.walk(c) if isinstance(x, ast.Constant) and isinstance(x.value, str)}


def dispatch(fn_src, fname, var="a", consts=None):
    """the action names a function dispatches on: every string compared with `var` (== or in a tuple, a literal one or a module tuple of
    strings in `consts`). -> (names, shape_ok): shape_ok is false when the function also dispatches some other way (a dict of handlers, a
    match statement, a getattr by name), which would hide a step from this list, so the test fails until it is read here again. The one
    table allowed is a module dict, from an action's name to a method's name or a function, that the function compares `var` with
    (`a in TABLE`, so its keys are in the list) and reads only as TABLE[var]"""
    t = next(n for n in ast.walk(ast.parse(fn_src)) if isinstance(n, ast.FunctionDef) and n.name == fname)
    names = set()
    for n in ast.walk(t):
        if isinstance(n, ast.Compare) and isinstance(n.left, ast.Name) and n.left.id == var:
            for c in n.comparators:
                names |= compared(c, consts or {})
    named = lambda c: c.id if isinstance(c, ast.Name) else c.attr if isinstance(c, ast.Attribute) else None     # NAME, or NAME of another file
    tables = {named(c) for n in ast.walk(t) if isinstance(n, ast.Compare) and isinstance(n.left, ast.Name) and n.left.id == var for c in n.comparators
              if isinstance((consts or {}).get(named(c)), dict) and all(isinstance(k, str) and (isinstance(v, str) or callable(v)) for k, v in consts[named(c)].items())}
    listed = lambda n: isinstance(n, ast.Subscript) and named(n.value) in tables and isinstance(n.slice, ast.Name) and n.slice.id == var
    read_ = {id(n) for n in ast.walk(t) if listed(n)} | {id(n) for n in ast.walk(t) if isinstance(n, ast.Call) and len(n.args) == 2 and listed(n.args[1])}
    other = [n for n in ast.walk(t) if id(n) not in read_ and (isinstance(n, ast.Match) or (isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Name) and n.slice.id == var)
             or (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr"))]
    return names, not other


AU_SRC = open(os.path.join(REPO, "core", "api", "language", "check.py")).read()
import inspect
ACTIONS, au_shape = dispatch(AU_SRC, "_step", consts=vars(check))
RUNS, w_shape = dispatch(textwrap.dedent(inspect.getsource(worker.Worker.act_out)), "act_out", consts=vars(outcomes))
C.add("4 dispatch shape: language.check._step and runs.steps act_out dispatch only by comparing the action name (no dict, match or getattr), and "
      "the steps the checker takes are exactly the steps the worker runs", au_shape and w_shape and ACTIONS == RUNS and len(ACTIONS) >= 18,
      (sorted(ACTIONS ^ RUNS), au_shape, w_shape, len(ACTIONS)))


def consts(fn):
    """the path literals a dispatcher matches on"""
    t = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    return {n.value for n in ast.walk(t) if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.startswith("/")}


ROUTES_ALL = routes.ROUTES + routes.WROUTES + routes.CROUTES + (routes.ROOT, routes.WROOT, routes.CROOT)
# the Routes that dispatch further on the path (a prefix path, or more than one path for one handler), found in the route tables: each
# names the functions that do its dispatch, and the sub-doors are read out of them (their path literals, the path patterns and the
# method tables they use), or says why it has none. A Route of that shape the code gains with no entry here fails the test.
DISPATCH = {
    "connect": [press.answer, calls.door_of, press._answer_doors, press._session_press], "oauth": [auth.answer], "server_press": [server_press.press],
    "own_page": [own_keys.page, own_keys._door_sign_in, own_keys._door_session, own_keys._door_save],
    "auth": [session.answer, accounts_for_tests.test_door, own_apps.callback], "auth_added": [session.answer], "pair": [pair_pages.pair_answer, pair._pair_route], "dev": [handler.H.dev], "oauth_root": [auth.asm],
    "c_view": "the confirm origin's one record page /r/<id> (confirm.at_view): a confirm record bound to the signed-in person (confirm_test.py)",
    "c_auth": "the confirm origin's sign-in: the same signin.start/exchange as /api/auth (signin_test.py)",
    "c_none": "the confirm origin serves nothing else", "at_root": "root files and the path map, read as \"all\"",
    "at_api": "the web app's declared routes: dispatched on declared data (web_route), read as \"all\"",
    "shell": "the panel's static files", "to_main": "the second origin sends these to the main origin",
    "web_api": "the second origin's declared web routes (host_test.py)", "web_get": "the second origin's files (host_test.py)",
    "webdev": "the second origin's dev host (stand only)",
    "mcp": "one door under two spellings, /mcp and /mcp/: it reads the query, never the path",
}
PREFIXED = {r.run for r in ROUTES_ALL if len(r.paths) > 1 or any(p_.endswith("/") or p_.startswith("^") for p_ in r.paths)}
CODE_NAMES = {}
for r in ROUTES_ALL: CODE_NAMES.setdefault(r.run, set()).update((r.run,) + tuple(r.code))
part = lambda f: f.__module__.replace("core.api.", "")
fn_name = lambda f: f.__name__ if f.__qualname__.startswith("H.") or f is handler.H.dev else "%s.%s" % (part(f), f.__name__)
misnamed = sorted("%s: %s" % (k, fn_name(f)) for k, v in DISPATCH.items() if isinstance(v, list) for f in v if fn_name(f) not in CODE_NAMES.get(k, ()))
C.add("4 prefix dispatchers: every Route that dispatches further on the path (a prefix, or several paths) is found in the route tables "
      "and names its dispatch functions (each one the Route's own code) or why it has none",
      PREFIXED == set(DISPATCH) and not misnamed, (sorted(PREFIXED ^ set(DISPATCH)), misnamed))


def sub_doors(f):
    """the sub-doors one dispatch function serves: its path literals, the path patterns it matches (module globals), and the method
    tables it walks ((method, pattern, ...) rows)"""
    t = ast.parse(textwrap.dedent(inspect.getsource(f))); g = f.__globals__; mod = part(f)
    out = {"sub:%s.%s %s" % (mod, f.__name__, c) for c in consts(f)}
    named = [g.get(x.id) for x in ast.walk(t) if isinstance(x, ast.Name)]
    named += [getattr(g.get(x.value.id), x.attr, None) for x in ast.walk(t) if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and isinstance(g.get(x.value.id), types.ModuleType)]
    for v in named:
        if isinstance(v, re.Pattern) and v.pattern.startswith("/"): out.add("sub:%s %s" % (mod, v.pattern))
        if isinstance(v, (list, tuple)) and v and all(isinstance(y, tuple) and len(y) > 1 and y[0] in ("GET", "POST", "PUT", "DELETE") for y in v):
            out |= {"sub:%s %s %s" % (mod, y[0], y[1]) for y in v}
    return out


SUB = set().union(*(sub_doors(f) for v in DISPATCH.values() if isinstance(v, list) for f in v))
FROM_CODE = ({"v1:" + d.name for d in routes.V1} | {"op:" + k for k in operations.OPS} | {"call:" + k for k in generic_tools.ALL_CALLS} | {"step-read:" + k for k in reads.READ_OPS}
             | {"step:" + k for k in ACTIONS} | {"route:%s %s" % (r.run, p_) for r in ROUTES_ALL for p_ in r.paths}
             | {"route-fn:" + x for r in ROUTES_ALL for x in (r.run,) + tuple(r.code)} | SUB)
ROWS = set(READS) | set(GLOBAL) | set(WRITES) | set(STEPS) | {r["check"] for r in C.rows}
COVERED = {
    "v1:get-node": "get-node", "v1:get-revision": "get-revision", "v1:get-nodes": "get-nodes", "v1:get-bytes": "get-bytes", "v1:whoami": "whoami",
    "v1:put-node": "op node at its id", "v1:edit-node": "op edit body", "v1:put-link": "op link in to it", "v1:end-link": "op unlink (every link on it)",
    "v1:add-fact": "op fact", "v1:batch": "tool batch", "v1:count": "count in in", "v1:put-bytes": "put-bytes", "v1:find": "find in", "v1:search": "search",
    "v1:walk": "walk in in", "v1:sum": "sum", "v1:tally": "tally where", "v1:stream": "stream nodes", "v1:claim": "claim", "v1:done": "done", "v1:vouch": "vouch",
    "v1:setting": "operator doors", "v1:setting-get": "operator doors", "v1:apply": "operator doors", "call:apply": "operator doors", "v1:who": "3 who", "v1:who-attest": "3 who", "v1:who-verify": "3 who",
    "route:auth /api/auth/delete": "3 own delete", "route:auth /api/auth/delete/cancel": "3 own delete", "route-fn:signin.round_trip.own_delete_door": "3 own delete",
    "sub:signin.session.answer /api/auth/delete": "3 own delete", "sub:signin.session.answer /api/auth/delete/cancel": "3 own delete", "step:reduce": "reduce onto it",
 "v1:sign": "operator doors", "v1:erase": "operator doors",
    "op:install": "operator doors", "op:node": "op node at its id", "op:edit": "op edit body", "op:link": "op link in to it", "op:unlink": "op unlink (every link on it)",
    "op:fact": "op fact", "op:alias": "op alias (own key names it)", "op:end": "op end", "op:unend": "op unend",
    "call:whoami": "tool whoami", "call:get_node": "tool get_node", "call:get_nodes": "tool get_nodes", "call:put_node": "tool put_node (edit)",
    "call:edit_fields": "tool edit_fields", "call:put_link": "tool put_link see to self", "call:add_fact": "tool add_fact", "call:batch": "tool batch",
    "call:count": "tool count", "call:get_bytes": "tool get_bytes", "call:put_bytes": "tool put_bytes", "call:find": "tool find where", "call:search": "tool search",
    "call:walk": "tool walk in in", "call:sum": "tool sum", "call:tally": "tool tally where", "call:stream": "tool stream", "call:claim": "claim", "call:done": "done",
    "call:sign": "operator doors", "call:erase": "operator doors", "call:brain_whoami": "tool brain_whoami", "call:brain_search": "tool brain_search",
    "call:brain_object": "tool brain_object", "call:brain_fact": "tool brain_fact", "call:brain_link": "tool brain_link from own card",
    "call:brain_document_upsert": "tool brain_document_upsert", "call:brain_document_edit": "tool brain_document_edit", "call:brain_card": "tool brain_card about it",
    "step-read:get": "step get", "step-read:get_many": "step get_many", "step-read:find": "step find in", "step-read:search": "step search",
    "step-read:walk": "step walk", "step-read:count": "step count", "step-read:sum": "step sum", "step-read:tally": "step tally where", "step-read:get_bytes": "step get_bytes",
    "step-read:whoami": "step whoami", "step-read:stream": "step stream", "step-read:connection": "the connections reader path",
    "step:write_fact": "write_fact", "step:require": "require", "step:set_field": "set_field", "step:create": "create in it", "step:link": "link to it",
    "step:unlink": "unlink 100", "step:end": "end", "step:unend": "unend", "step:grant": "grant", "step:tally": "tally onto it", "step:request": "request answer on it",
    "step:agent": "agent on it", "step:keep_file_from": "create in it",
    "step:map": "create in it",
    "route:mcp /mcp": "tool get_node", "route:mcp /mcp/": "tool get_node", "route:to_main /mcp": "tool get_node", "route-fn:mcp": "tool get_node",
    "route:auth /api/auth/test/switch": "3 auth test doors", "route:auth /api/auth/test/delete": "3 auth test doors",
    "route:auth /api/auth/test/enter": "3 test-account-enter", "route-fn:signin.accounts_for_tests.test_door": "3 auth test doors", "route-fn:signin.accounts_for_tests.test_delete": "3 auth test doors",
    "route-fn:signin.accounts_for_tests.test_redeem": "3 test-account-enter", "route-fn:auth": "3 auth test doors", "route-fn:signin.session.answer": "3 auth test doors",
    "sub:signin.session.answer /api/auth/test/switch": "3 auth test doors", "sub:signin.accounts_for_tests.test_door /api/auth/test/switch": "3 auth test doors",
    "sub:signin.session.answer /api/auth/test/delete": "3 auth test doors", "sub:signin.accounts_for_tests.test_door /api/auth/test/delete": "3 auth test doors",
    "sub:signin.session.answer /api/auth/test/enter": "3 test-account-enter", "sub:signin.accounts_for_tests.test_door /api/auth/test/enter": "3 test-account-enter",
    "v1:test-account-enter": "3 test-account-enter", "call:test_account_enter": "3 test-account-enter",
    "route:auth_added /api/auth/signin/": "3 added sign-in", "route:auth_added /api/auth/callback/": "3 added sign-in", "route-fn:auth_added": "3 added sign-in",
    "route-fn:signin.config.added_path": "3 added sign-in", "route-fn:signin.config.doors": "3 added sign-in", "route-fn:signin.config.every": "3 added sign-in",
    "route-fn:signin.config.through": "3 added sign-in", "route-fn:signin.config.issuer_of": "3 added sign-in", "route-fn:signin.admit.open_id": "3 added sign-in",
    "route-fn:signin.provider.added": "3 added sign-in", "route-fn:signin.provider._entry": "3 added sign-in",
    "route:server_press /press/": "3 /press/", "route-fn:server_press": "3 /press/", "sub:connections.server_press %s" % server_press.SERVER_PRESS.pattern: "3 /press/",
    "route-fn:connections.server_press.press": "3 /press/", "route-fn:connections.server_press.presser": "3 /press/", "route-fn:connections.server_press.press_token": "3 /press/",
    "route-fn:connections.server_press.target_of": "3 /press/", "route-fn:connections.server_press.request_of": "3 /press/", "route-fn:connections.server_press.pressed": "3 /press/",
    "route-fn:connections.server_press.press_form": "3 /press/", "route-fn:connections.server_press.server_presses": "3 /press/", "route-fn:connections.server_press.answered": "3 /press/",
    "route-fn:connections.server_press.form_csp": "3 /press/", "route-fn:connections.server_press.shown": "3 /press/",
    "route:dev /dev/": "3 /dev/", "route-fn:dev": "3 /dev/", "sub:server.sites.dev /dev/people": "3 /dev/", "sub:server.sites.dev /dev/signin": "3 /dev/",
    "sub:server.sites.dev /dev/token": "3 /dev/", "route-fn:server.dev_signin.DEV_SIGNIN": "3 /dev/",
    "route:connect /api/connections": "the connections reader path", "route:connect /api/connections/": "the connections reader path",
    "route-fn:connect": "the connections reader path", "route-fn:connections.press.answer": "the connections reader path", "route-fn:connections.press._answer_doors": "the connections reader path", "route-fn:connections.press._session_press": "the connections reader path",
    "route-fn:connections.reader.node_owner": "the connections reader path", "route-fn:connections.reader.door": "the connections reader path",
    "route-fn:connections.reader.door_body": "the connections reader path", "route-fn:connections.reader.door_settings": "the connections reader path",
    "route-fn:connections.calls.door_session": "the connections reader path", "route-fn:connections.feed.feed_join": "the connections reader path",
    "sub:connections.press %s" % connections_bytes.BYTES_PATH.pattern: "the connections reader path", "sub:connections.press %s" % reader.DOOR_PATH.pattern: "the connections reader path",
}
EXEMPT = {
    "v1:health": "no record: version and the operator's id",
    "v1:test-account-new": "makes the caller's own test people from its own credential (core/api/test_accounts_test.py)",
    "v1:test-accounts": "the caller's own test people only",
    "call:test_account_new": "the same as v1:test-account-new",
    "call:test_accounts": "the same as v1:test-accounts",
    "call:call_tool": "runs one declared tool by its name: unwrapped to that tool's own call before anything runs (mcp.unwrap), a core call named in it refused",
    "call:tool_counts": "shape-only use counts of the tools offered to the caller: no ids, arguments or text (mcp.counts_for)",
    "call:report_friction": "writes the caller's own Friction node (see for the operator); `on` is text in its body, no link to the node",
    "step:fetch_url": "a guarded GET of a public URL; writes nothing, reads no record (fetch_test.py)",
    "step:snapshot": "sealed automations only, run as a self-held identity the worker makes (worker_sealed_test.py)",
    "step:put_copies": "sealed automations only (worker_sealed_test.py)", "step:verify": "sealed automations only (worker_sealed_test.py)",
    "route:at_healthz /healthz": "deploy probe, no record", "route:at_readyz /readyz": "deploy probe, no record",
    "route:at_ops /ops/counters": "the operator's counters (obs.serve; 404 to anyone else): no record",
    "route:oauth /api/oauth/": "the MCP connector's OAuth (mcpauth_test.py): issues a token for the signed-in person",
    "route:shell /panel": "the panel's static files, read as \"all\" (served pages only)", "route:shell /panel/": "the same",
    "route:own_page /panel/connect/": "a person's own key page: the person's own records only (own_keys_test.py)",
    "route:at_api /api/": "the web app's declared routes (web_route): no caller on this origin, so it reads as \"all\" only",
    "route:at_root /": "root files and the path map, read as \"all\"",
    "route:to_main /panel": "the second origin sends these to the main origin", "route:to_main ^/v\\d+(/|$)": "the same",
    "route:webdev /dev/": "the second origin's dev host (stand only)", "route:host_ask /.well-known/vexa-host": "host map, no record",
    "route:web_api /api/": "the second origin's declared web routes (host_test.py)", "route:web_get /": "the second origin's files (host_test.py)",
    "route:c_view /r/": "the confirm origin: a confirm record bound to the signed-in person (confirm_test.py)",
    "route:c_confirm /v1/confirm": "the same", "route:c_auth /api/auth/signin/google": "the confirm origin's sign-in", "route:c_none /": "nothing is served",
}
def ex(reason, *names):
    """an exemption for each name, written out here one by one: a handler or path the code gains is not among them"""
    for n_ in names: EXEMPT[n_] = reason


ex("sets what people set on a record's present: asks the right to change the record first, 404 to one who may not see it, and answers"
   " only that present (records/life.py)", "v1:node-now")


ex("the operator's sign-in link (signin/link.py): signs the browser in once as the link's own person; reads no record",
   "route-fn:signin.link.redeem", "route:auth /api/auth/link")
ex("with sign-in by link, the provider doors answer 404 and read no record (signin/session.py)",
   "sub:signin.session.answer /api/auth/callback/", "sub:signin.session.answer /api/auth/signin/")
ex("Google sign-in and sign-out: makes or ends the caller's own session, reads no record (signin_test.py)",
   "route:auth /api/auth/callback/google", "route:auth /api/auth/providers", "route:auth /api/auth/signin/google", "route:auth /api/auth/signout",
   "sub:signin.session.answer /api/auth/providers", "sub:signin.session.answer /api/auth/signout", "route-fn:signin.round_trip.start", "route-fn:signin.round_trip.callback", "route-fn:signin.round_trip.exchange", "route-fn:signin.admit.admitted",
   "route-fn:signin.admit.person_of", "route-fn:signin.sealed_values.safe_callback", "route-fn:signin.new_account.provider_person", "route-fn:signin.round_trip.cookie", "route-fn:signin.session.strict",
   "route-fn:signin.credentials.unused", "route-fn:signin.credentials.credential_of", "route-fn:signin.attach.attach_back", "route-fn:signin.attach.attach_bind", "route-fn:signin.attach.attach_proof",
   "route-fn:signin.attach.attach_seen", "route-fn:signin.attach.attach_start")
ex("POST /v1/tool: the signed-in person runs one declared tool through mcp.run_tool, the same call_tool /mcp tools/call runs (no collection, "
   "no session) and a core call refused, so its rows are the call: and tool rows above; 93_tool_door.py compares the two answers",
   "v1:tool")
ex("the test-account paths that name no other person: new makes the caller's own test person (cap and rate), back returns to the "
   "caller's own stashed session, /api/auth/test/ is the prefix the switch, delete and enter rows above are matched under",
   "route:auth /api/auth/test/new", "route:auth /api/auth/test/back", "sub:signin.session.answer /api/auth/test/", "sub:signin.session.answer /api/auth/test/new",
   "sub:signin.session.answer /api/auth/test/back", "sub:signin.accounts_for_tests.test_door /api/auth/test/new", "sub:signin.accounts_for_tests.test_door /api/auth/test/back")
ex("a person's own key relay (own_keys): read and written as the person, on the person's own KeyConnection only (own_keys_test.py, "
   "connections_own_test.py); its OAuth return binds to the person's own pending state",
   "route:auth /api/auth/callback/own", "route:own_page /panel/connect/", "route-fn:own_page", "route-fn:connections.own_keys._door_sign_in", "route-fn:connections.own_keys._door_session", "route-fn:connections.own_keys._door_key", "route-fn:connections.own_keys._door_save", "route-fn:connections.own_keys._scope", "route-fn:connections.own_keys._scope_result", "route-fn:connections.own_keys.broker_sees", "route-fn:connections.own_apps.callback", "route-fn:connections.own_keys.doc",
   "route-fn:connections.own_keys.form", "route-fn:connections.own_keys.page", "route-fn:connections.own_keys.record", "route-fn:connections.own_keys.teams", "sub:connections.own_apps.callback /api/own/callback",
   "sub:connections.own_keys._door_sign_in /api/auth/signin/google?", "sub:connections.own_keys._door_save /api/own/%s/connect", "sub:connections.own_keys._door_session /api/own/%s/view",
   "route-fn:connections.own_services.own_bytes", "route-fn:connections.own_services.own_door", "route-fn:connections.own_services.own_settings", "route-fn:connections.own_services.own_stream",
   "sub:connections.press %s" % own_services.OWN_PATH.pattern)
ex("sign-in with a code: a browser asks, the signed-in person approves it on their own session (signin_test.py, pair_signin_test.py); "
   "it makes a session for the approver, reads no record",
   "route:pair /api/auth/instance", "route:pair /api/auth/pair/approve", "route:pair /api/auth/pair/look", "route:pair /api/auth/pair/start",
   "route:pair /api/auth/pair/wait", "route:pair /panel/approve", "route-fn:pair", "route-fn:signin.pair_pages.pair_answer", "route-fn:signin.pair._pair_route", "route-fn:signin.pair.pair_approve",
   "route-fn:signin.pair.pair_approver", "route-fn:signin.pair_pages.pair_html", "route-fn:signin.pair.pair_look", "route-fn:signin.pair.pair_start", "route-fn:signin.pair.pair_wait",
   "sub:signin.pair_pages.pair_answer /", "sub:signin.pair_pages.pair_answer /api/auth/instance", "sub:signin.pair._pair_route /api/auth/pair/look",
   "sub:signin.pair._pair_route /api/auth/pair/start", "sub:signin.pair_pages.pair_answer /api/auth/pair/wait", "sub:signin.pair_pages.pair_answer /panel/approve", "sub:signin.pair._pair_route /panel/approve")
ex("the MCP connector's OAuth: metadata, client registration and a token for the signed-in person only (mcpauth_test.py); the token then "
   "reaches only the tool calls in this matrix",
   "route:oauth /api/oauth/", "route-fn:oauth", "route-fn:oauth_root", "route:oauth_root /.well-known/oauth-authorization-server",
   "route:oauth_root /.well-known/oauth-authorization-server/api/oauth", "route:oauth_root /.well-known/oauth-protected-resource",
   "route:oauth_root /.well-known/oauth-protected-resource/mcp", "route:oauth_root /.well-known/openid-configuration/api/oauth",
   "route-fn:mcp.auth.answer", "route-fn:mcp.auth.asm", "route-fn:mcp.auth.authorize", "route-fn:mcp.auth.callback", "route-fn:mcp.auth_clients.cimd",
   "route-fn:mcp.auth_clients.client_of", "route-fn:mcp.auth_clients.is_cimd", "route-fn:mcp.auth.is_mine", "route-fn:mcp.auth_tokens.person_ok", "route-fn:mcp.auth_clients.pinned_get",
   "route-fn:mcp.auth_tokens.pkce_ok", "route-fn:mcp.auth.prm", "route-fn:mcp.auth_clients.public", "route-fn:mcp.auth_clients.redirect_ok", "route-fn:mcp.auth.register",
   "route-fn:mcp.auth_clients.registered", "route-fn:mcp.auth.revoke", "route-fn:mcp.auth.token", "route-fn:mcp.auth.tokens", "route-fn:mcp.auth_tokens.unseal",
   "route-fn:mcp.auth.well_known", "sub:mcp.auth.asm /authorize", "sub:mcp.auth.asm /jwks", "sub:mcp.auth.asm /register", "sub:mcp.auth.asm /revoke",
   "sub:mcp.auth.asm /token", "sub:mcp.auth.answer /.well-known/oauth-authorization-server", "sub:mcp.auth.answer /.well-known/oauth-protected-resource",
   "sub:mcp.auth.answer /.well-known/openid-configuration", "sub:mcp.auth.answer /authorize", "sub:mcp.auth.answer /jwks",
   "sub:mcp.auth.answer /protected-resource", "sub:mcp.auth.answer /register", "sub:mcp.auth.answer /revoke", "sub:mcp.auth.answer /token")
ex("the broker doors for the signed-in person's own connections, grants and hooks (role human: the browser session only, never a token; "
   "the broker keys each by the person, connections_test.py); a sensor posts to a declared sensor name",
   "sub:connections.calls GET /api/connections", "sub:connections.calls GET /api/connections/grants", "sub:connections.calls POST /api/connections/setup",
   "sub:connections.calls POST /api/connections/(?!setup$|grants$|hooks$)([a-z][a-z0-9-]{0,40})", "sub:connections.calls POST /api/connections/([a-f0-9]{32})/authorize",
   "sub:connections.calls POST /api/connections/([a-f0-9]{32})/delete", "sub:connections.calls POST /api/connections/([a-f0-9]{32})/disconnect",
   "sub:connections.calls POST /api/connections/broker-grants/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/connect",
   "sub:connections.calls POST /api/connections/grants", "sub:connections.calls POST /api/connections/grants/([A-Za-z0-9_-]{1,64})/revoke",
   "sub:connections.calls POST /api/connections/hooks", "sub:connections.calls POST /api/connections/hooks/(hk_[0-9a-f]{32})/revoke",
   "sub:connections.press %s" % press.PRESS.pattern, "sub:connections.press %s" % calls.GRANT_CONNECT.pattern, "sub:connections.press %s" % calls.OWN_CONNECT.pattern, "sub:connections.press.answer /", "sub:connections.press._session_press /api/setup", "sub:connections.press.answer /authorize",
   "route-fn:connections.calls.call", "route-fn:connections.press.callback", "route-fn:connections.press.confirm", "route-fn:connections.press.connect",
   "route-fn:connections.press.consent", "route-fn:connections.calls.door_of", "route-fn:connections.press.gate", "route-fn:connections.hooks.group_hook",
   "route-fn:connections.hooks.hook", "route-fn:connections.calls.is_connect", "route-fn:connections.press.may_own", "route-fn:connections.hooks.member_of",
   "route-fn:connections.press.presses", "route-fn:connections.calls.state_of", "route-fn:connections.calls.the_session")
ex("the confirm origin: a confirm record shown and pressed only by the person it is bound to (confirm_test.py)",
   "route:c_auth /api/auth/callback/google", "route:c_auth /api/auth/signout", "route-fn:c_auth", "route-fn:c_confirm", "route-fn:c_none",
   "route-fn:c_view", "route-fn:signin.confirm.answer_of", "route-fn:signin.confirm.at_auth", "route-fn:signin.confirm.at_confirm", "route-fn:signin.confirm.at_none",
   "route-fn:signin.confirm.at_view", "route-fn:signin.confirm.bound", "route-fn:signin.confirm.form_of", "route-fn:signin.confirm.label_of", "route-fn:signin.confirm.press",
   "route-fn:signin.confirm.read", "route-fn:signin.confirm.same_origin_post", "route-fn:signin.confirm.session_caller", "route-fn:signin.confirm.view")
ex("files and declared pages served as \"all\" (public only), probes and the operator's counters; the second origin's host map and files "
   "(host_test.py)",
   "route:shell /app", "route:to_main /app", "route-fn:shell", "route-fn:H.shell", "route-fn:H.shell_map", "route-fn:H.root_answer", "route-fn:server.web_paths.one_segment", "route-fn:H.at_api", "route-fn:H.at_root",
   "route-fn:H.by_path", "route-fn:at_api", "route-fn:at_root", "route-fn:at_healthz", "route-fn:at_readyz", "route-fn:server.ready.readyz", "route-fn:at_ops",
   "route-fn:server.counters.serve", "route-fn:records.settings.declared", "route-fn:server.web_paths.web_route", "route-fn:server.web_paths.web_target", "route-fn:server.web_paths.web_host",
   "route-fn:host_ask", "route-fn:server.web_paths.host_bytes", "route-fn:server.web_paths.host_target", "route-fn:to_main", "route-fn:web_api", "route-fn:web_get", "route-fn:webdev",
   "route-fn:W.host", "route-fn:W.web_caller", "route-fn:W.web_path", "route-fn:W.web_token")
unlisted = sorted(FROM_CODE - set(COVERED) - set(EXEMPT))
stale = sorted((set(COVERED) | set(EXEMPT)) - FROM_CODE)
norow = sorted(k for k, v in COVERED.items() if not any(r == v or r.startswith(v) or ("3 " in r and v in r) for r in ROWS))
C.add("4 the unlisted door: each of the %d doors enumerated from the code (V1, ROUTES, OPS, mcp.ALL_CALLS, toolsession.READ_OPS, the automation "
      "steps) has a matrix row or an exemption with its reason" % len(FROM_CODE), not unlisted, unlisted)
C.add("4 ...and no row or exemption names a door the code no longer serves, and every row named exists in the matrix", not stale and not norow, (stale, norow))

C.add("end: no node without a lasting change link; closure has 0 differences", unruly(su) == 0 and w.one("SELECT core_closure_check()") == 0)
C.add("3 every shortcut refusal says why in the access rule's words (sight, change, Grant, membership, the operator's, the caller's own, 404)", not WRONG_WHY, WRONG_WHY)
if os.environ.get("ISO_WHY"):
    for k_, v_ in sorted(SEEN_WHY.items(), key=str): print("WHY", k_, "@", v_)
postgres.pool.close()
cells = n_read + len(GLOBAL) + n_write + len(STEPS) * len(A.records)
finish("isolation", C, "isolation: %d doors from the code, %d matrix cells (read %d x %d records, %d list reads, write and step %d) and the shortcut paths: B reaches nothing of A's: %s"
       % (len(FROM_CODE), cells, len(READS), len(A.records), len(GLOBAL), n_write + len(STEPS) * len(A.records), "all hold" if C.ok else "NOT ALL"),
       dict(doors=len(FROM_CODE), covered=len(COVERED), exempt=len(EXEMPT), read_doors=len(READS), list_reads=len(GLOBAL), write_doors=len(WRITES),
            step_kinds=len(STEPS), records=len(A.records), cells=cells),
       "a fresh database installed by core/sql/first-operator.sql; two people made by signin.own_nodes; every door called in-process as brain-api "
       "calls it, over a pool of core_app connections; A's rows compared by the stand's superuser before and after each write")
