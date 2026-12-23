"""The MCP face of brain-api (B11). Not a module of its own: the same process, the same caller, the same functions as the
REST face. POST /mcp, JSON-RPC 2.0, Streamable HTTP with a plain JSON answer per POST (no SSE), protocol 2025-06-18.

  * generic tools: one per built call, each calling the SAME function the REST route calls (server.whoami, get_node, write,
    count, get_bytes). No rule lives here.
  * declared tools: a node {"kind": "Tool", name, description, input_schema, calls: [batch ops with {"$in": "<input>"}, and {"$account": "<key>"} for the caller's own node there]}
    that is `in` a node {"kind": "Setup"}. A caller is offered it when the caller may see both (core_may_see, as the caller).
    Calling it fills the placeholders and runs the ops as ONE batch through server.write with the caller's own identity,
    so it can do nothing the caller could not do with the calls directly.
  * a refusal from the core comes back unchanged: the same status and body the REST face would answer, as an isError result.
"""
import base64, hashlib, json, os, re, socket, threading, time, traceback
from typing import Any
S: Any = None   # the running server module, set by server.py (it runs as __main__; importing it again would make a second, unopened pool)

PROTOCOL = "2025-06-18"
ID = {"type": "string", "description": "a node id (uuid)"}
OPS_SCHEMA = {"type": "array", "minItems": 1, "items": {"type": "object", "properties": {"op": {"enum": ["install", "node", "edit", "link", "unlink", "fact", "alias", "end", "unend"]}}, "required": ["op"]}}

def as_query(a, leave=()):
    """tool inputs -> the door's query form: each value a one-item list of text, the named inputs left out"""
    return {k: [str(v)] for k, v in a.items() if k not in leave}


def one_id(me, a):
    """get_node's node: its id, or the id its key names (S.key_ids: of or space say whose key)"""
    if ("id" in a) == ("key" in a): raise S.Fail(400, "id or key, one of them")
    if "key" not in a and ("of" in a or "space" in a): raise S.Fail(400, "of and space say whose key: they go with key")
    return S.U(a["id"]) if "id" in a else S.key_ids(me, [a["key"]], a.get("of"), a.get("space"))[0]


def tool_bytes():
    """the tool door's default max_bytes: tool_get_bytes, under the largest result a tool client took"""
    return {"max_bytes": [str(S.limit("tool_get_bytes"))]}


GENERIC = {
    "whoami": ("Who the caller is: own node, groups, own space; ended=1 adds ended nodes, each marked.", {"ended": {"type": "integer"}}, [],
               lambda me, a: S.whoami(me, {k: [str(v)] for k, v in a.items()})),
    "get_node": ("A node by id, or by key (of: me by default, operator, or an identity's id; space: a group's id). Its head always comes (id, rev, "
                 "by, at, can_change, vouched, and `ended` on an ended node), then the pieces named in include (body, meter, filed_in, facts, links, grants; all when "
                 "none is named) as far as max_bytes allows (default tool_get_bytes); left_out names each cut, with the cursor to read on. "
                 "fields: only those body fields; body_from: the one field named, from that character on (pass back body_next). "
                 "Its facts (newest first), the links the caller may see, grants, can_change, its meters (used, limit). "
                 "Page with facts_before / fact_kinds / facts_limit and "
                 "links_after / link_kind / links_limit (pass back facts_next, links_next). link_kind: any kind (member, see, change, "
                 "same-as, in, owned_by, keeps (7), or >= 100); links_ended=1 adds ended grants. Grants: on this node, and with grants_via=1 also on "
                 "the collections it is in that you may see (who can see or change it); grants_ended=1, grants_limit, grants_after (pass "
                 "back grants_next). grants_hidden counts the grants not shown to you, by kind and holder kind. Each link and grant says "
                 "by, at, until and readable (false: the other node is not yours to read). Hidden answers like missing (404). "
                 "With rev: only the body as it was at that revision, for a caller who may change the node (410 when its text is not kept); "
                 "max_bytes, fields and body_from cut it as they cut the body.",
                 {"id": ID, "facts_before": {"type": "integer"}, "fact_kinds": {"type": "string"}, "facts_limit": {"type": "integer"},
                  "links_after": {"type": "string"}, "link_kind": {"type": ["string", "integer"]}, "links_limit": {"type": "integer"},
                  "links_ended": {"type": "integer"}, "grants_via": {"type": "integer"}, "grants_ended": {"type": "integer"}, "ended": {"type": "integer"},
                  "grants_limit": {"type": "integer"}, "grants_after": {"type": "string"}, "key": {"type": "string"}, "of": {"type": "string"},
                  "space": {"type": "string"}, "include": {"type": "string"}, "fields": {"type": "string"}, "body_from": {"type": "integer"},
                  "max_bytes": {"type": "integer"}, "rev": {"type": "integer"}}, [],
                 lambda me, a: S.get_revision(me, one_id(me, a), a["rev"], dict(tool_bytes(), **as_query(a, ("id", "key", "of", "space", "rev"))))
                 if "rev" in a else S.get_node(me, one_id(me, a), dict(tool_bytes(), **as_query(a, ("id", "key", "of", "space"))))),
    "get_nodes": ("Several nodes in one call: ids (comma-separated, or a list) or keys (with of or space, as get_node), at most 50, each with "
                  "get_node's include, fields, facts and links inputs; max_bytes counts the whole answer (default tool_get_bytes). A node "
                  "that comes back cut stops the call: what was not read is in unread, in the order given; hidden or absent in missing.",
                  {"ids": {"type": ["string", "array"]}, "keys": {"type": "array", "items": {"type": "string"}}, "of": {"type": "string"},
                   "space": {"type": "string"}, "include": {"type": "string"}, "fields": {"type": "string"}, "max_bytes": {"type": "integer"},
                   "facts_limit": {"type": "integer"}, "fact_kinds": {"type": "string"}, "links_limit": {"type": "integer"},
                   "link_kind": {"type": ["string", "integer"]}}, [],
                  lambda me, a: S.get_nodes(me, dict(tool_bytes(), key=[str(k) for k in a.get("keys") or []],
                                                     **as_query(dict(a, ids=id_text(a["ids"])) if isinstance(a.get("ids"), list) else a, ("keys",))))),
    "put_node": ("Create a node (no id: minted; key: derived from you and the key, a repeat finds it again; id: only your own) "
                 "or edit one at the revision read (id + rev).",
                 {"id": ID, "key": {"type": "string"}, "body": {"description": "JSON object or text"}, "rev": {"type": "integer"}}, ["body"],
                 lambda me, a: S.write(me, [dict(a, op="edit" if "rev" in a else "node")])[0]),
    "edit_fields": ("Change only some top-level fields of a node at the revision read (rev): set {field: value}, unset [field]. Every "
                    "other field keeps its bytes and place; kind never changes; a stale rev is refused (409); the type's rules still apply.",
                    {"id": ID, "rev": {"type": "integer"}, "set": {"type": "object"}, "unset": {"type": "array", "items": {"type": "string"}}},
                    ["id", "rev"], lambda me, a: S.write(me, [dict(a, op="edit", set=a.get("set") or {})])[0]),
    "put_link": ("Add a link, or end one with end=true. kind: member, see, change, same-as, in, owned_by, keeps, or a number >= 100.",
                 {"src": ID, "dst": ID, "kind": {"type": ["string", "integer"]}, "until": {"type": "string"}, "end": {"type": "boolean"}},
                 ["src", "dst", "kind"], lambda me, a: S.write(me, [dict(a, op="unlink" if a.get("end") else "link")])[0]),
    "add_fact": ("Append a fact (a JSON object) to a node, with its source.",
                 {"node": ID, "body": {"type": "object"}, "source": {"type": "string"}}, ["node", "body", "source"],
                 lambda me, a: S.write(me, [dict(a, op="fact")])[0]),
    "batch": ("Several writes, all or none. ops: [{op: node|edit|link|unlink|fact, ...}]; \"as\": \"$x\" names a new node. An edit "
              "takes body (the whole body) or set/unset (only those fields); a link kind is a number or a name, as brain_link takes it.",
              {"ops": OPS_SCHEMA}, ["ops"], lambda me, a: {"results": S.write(me, a["ops"])}),
    "apply": ("The operator's server-side apply of one manager's desired record set. The manager is the name its Setup is landed under "
              "on «all», and owns the records filed in that landed Setup and those at the keys its `owns` lists (under the operator that "
              "landed it). setup: {key, body} (a Setup named the manager, its body's owns: the keys it will own); desired: "
              "[{key, space?, body, links?: [{kind, dst | dst_key, dst_space?}], grants?: [{kind: see|change, holder | holder_key, "
              "holder_space?}]}]. In one transaction the owned and desired records are diffed (create, edit, unend, retire = end), missing "
              "links and grants added, the Setup landed. A key another manager owns (filed or listed), one two managers own, or a "
              "record no manager owns refuses the whole apply (409 apply_conflict, by key and holder), but a record in no Setup that the "
              "operator wrote in every revision, whose body names the manager as its package (or, with no package field, that the "
              "operator filed only in an older Setup named the manager, or an automation's own Identity the manager's Automation runs as) and whose kind is the desired kind, which is taken into the "
              "manager in the same apply (facts.adopted, with by: package, by: setup or by: automation). dry_run: answers {plan_sha256, base, ops, facts}, keeps "
              "nothing; expect: that hash writes that diff, else 409 apply_stale. Facts are reported, not decided: ops per kind, "
              "misfits, dropped fields still filled, frozen kinds, declarations, retired records others touched, access (grants, members, "
              "filings, links outside the set, unknown, setup_changed_by). commit_if_only: [key names] writes in this one call only when "
              "every key the answer carries is named (a fact, access.<fact>, op:<kind>, kind_changed, rev_differs against revs {key: rev}; "
              "the closed list: contracts api.v1 apply.keys.json); else it keeps nothing and answers as dry_run, with stopped.",
              {"manager": {"type": "string"}, "setup": {"type": "object"}, "desired": {"type": "array"},
               "expect": {"type": "string"}, "commit_if_only": {"type": "array"}, "revs": {"type": "object"}},
              ["manager", "setup", "desired"], lambda me, a: S.apply.run(me, a)),
    "count": ("How many links of a kind whose other end the caller may see; ended=1 counts links to ended nodes too. dir: in (default) or out.",
              {"node": ID, "kind": {"type": ["string", "integer"]}, "dir": {"enum": ["in", "out"]}, "ended": {"type": "integer"}}, ["node", "kind"],
              lambda me, a: S.count(me, {k: [str(v)] for k, v in a.items()})),
    "get_bytes": ("The node's stored bytes (from its body; no file store yet). encoding: text (default) or base64.",
                  {"id": ID, "encoding": {"enum": ["text", "base64"]}}, ["id"],
                  lambda me, a: (lambda ct, b, csp=None: {"content_type": ct, "encoding": a.get("encoding", "text"),
                                 "content": base64.b64encode(b).decode() if a.get("encoding") == "base64" else b.decode(errors="replace")})(*S.get_bytes(me, S.U(a["id"])))),
    "put_bytes": ("Store bytes behind a node: content (base64), content_type; with id + rev it replaces that node's bytes, without id it makes a new node.",
                  {"id": ID, "rev": {"type": "integer"}, "content": {"type": "string"}, "content_type": {"type": "string"}}, ["content"],
                  lambda me, a: S.doors.put_bytes(me, S.U(a["id"]) if a.get("id") else None, a)),
    "find": ("Nodes by kind, words (q) and where (a condition on record fields: {all|any: [{path: record.<field>, op, value}]}; "
             "record.facts.<kind>.at is when that kind of fact was last written on the record, record.facts.<kind>.<field> that fact's field; ops eq ne lt "
             "le gt ge in contains starts_with exists missing past future past_within future_within), in a collection (in) or held by a "
             "group (held_by, held: see|change), newest first; order: seq | at | record.<field> (a field the kind's Type lists in "
             "list_orders); desc false for oldest first; a cursor continues. max_bytes counts the answer (default tool_get_bytes; left_out "
             "names a cut). A result's body is its first body_bytes bytes (no body_bytes: its first 200 characters; at most get_bytes; fields: only those top-level fields "
             "of a JSON object body); a body cut there carries left_out on its result, and get_nodes reads the rest. owned_by on each result with a kind: the id "
             "of the Type that owns the kind, core for the core's own kinds, or null when no Type owns it (stale: substrate).",
             {"kind": {"type": "string"}, "q": {"type": "string"}, "where": {"type": "object"}, "in": {"type": "string"}, "held_by": {"type": "string"},
              "held": {"enum": ["see", "change"]}, "order": {"type": "string"}, "desc": {"type": "boolean"}, "lim": {"type": "integer"},
              "cursor": {"type": "string"}, "max_bytes": {"type": "integer"}, "body_bytes": {"type": "integer"},
              "fields": {"type": "array", "items": {"type": "string"}}, "ended": {"type": "boolean"}}, [],
             lambda me, a: S.reads.find(me, dict(tool_bytes(), **{k: [json.dumps(v) if k == "where" else ("0" if v is False else "1") if isinstance(v, bool)
                                                                     else str(v)] if not isinstance(v, list) else [str(x) for x in v] for k, v in a.items()}))),
    "search": ("Text search over what the caller may see: nodes whose body holds every term of q, newest first; a cursor continues; "
               "max_bytes counts the answer (default tool_get_bytes). owned_by on each result with a kind: the id of the Type that "
               "owns the kind, core, or null when no Type owns it (stale: substrate).",
               {"q": {"type": "string"}, "lim": {"type": "integer"}, "cursor": {"type": "string"}, "max_bytes": {"type": "integer"}, "ended": {"type": "integer"}}, ["q"],
               lambda me, a: S.reads.search(me, dict(tool_bytes(), **as_query(a)))),
    "walk": ("From a node, follow links of a kind up to depth steps (depth-first, path order, only through nodes the caller may see). A cursor continues.",
             {"node": ID, "kind": {"type": ["string", "integer"]}, "dir": {"enum": ["out", "in"]}, "depth": {"type": "integer"}, "lim": {"type": "integer"},
              "cap": {"type": "integer"}, "cursor": {"type": "string"}, "ended": {"type": "integer"}}, ["node", "kind"], lambda me, a: S.reads.walk(me, {k: [str(v)] for k, v in a.items()})),
    "sum": ("The sum of a numeric field over a node's linked members, counting only members a named group linked, created and last wrote (and you may see). dir: out (default) or in; of: only members of that kind.",
            {"node": {"type": "string"}, "kind": {"type": ["string", "integer"]}, "field": {"type": "string"}, "group": {"type": "string"}, "dir": {"enum": ["out", "in"]},
             "of": {"type": "string"}}, ["node", "kind", "field", "group"], lambda me, a: S.reads.sum_(me, {k: [str(v)] for k, v in a.items()})),
    "tally": ("How many nodes find answers for kind and where, in one call: grouped by time (record.<field>) in buckets of an hour, day, "
              "week (from Monday) or month (from its 1st), UTC, over within hours ending before hours ago (every bucket, empty ones 0; no "
              "time: one bucket); split: up to 8 conditions, each counted on its own in every bucket. Only nodes you may see. partial: true "
              "when the scan bound ended the read (scanned: the nodes read). of (record.<field>) with agg: v beside each n (count, sum, "
              "least, most, or latest: the value on the newest), skipped: values that were missing or not numbers; by (record.<field>): "
              "groups in each bucket by that value, the 50 largest, the rest in other. group_by (1 or 2 record.<field> the kind declares, with "
              "kind and where only): one bucket of groups {values, n, hits}, hits the nodes passing count_where (a where); over 200 groups refused.",
              {"kind": {"type": "string"}, "where": {"type": "object"}, "time": {"type": "string"}, "bucket": {"enum": ["hour", "day", "week", "month"]},
               "within": {"type": "integer"}, "before": {"type": "integer"}, "split": {"type": "array"}, "of": {"type": "string"},
               "agg": {"enum": ["count", "sum", "least", "most", "latest"]}, "by": {"type": "string"},
               "group_by": {"type": "array", "items": {"type": "string"}}, "count_where": {"type": "object"}}, [],
              lambda me, a: S.reads.tally(me, {k: v if k == "group_by" and isinstance(v, list) else [json.dumps(v) if k in ("where", "split", "count_where") else str(v)]
                                               for k, v in a.items()})),
    "stream": ("Events (facts) on the nodes given, or all, that the caller may see; the cursor continues with no loss or repeat; wait long-polls.",
               {"cursor": {"type": "string"}, "nodes": {"type": "string"}, "wait": {"type": "number"}, "lim": {"type": "integer"}}, [],
               lambda me, a: S.flow.stream(me, {k: [str(v)] for k, v in a.items()})),
    "claim": ("Take one piece of queued work (an item in the queue node) under a lease; runs as the caller's own identity.",
              {"queue": ID, "seconds": {"type": "integer"}}, ["queue"], lambda me, a: S.no_limited("claim") or S.flow.claim(me, a) or {"item": None}),
    "done": ("Report a claimed item finished, with its lease and a result object; exactly once, only while the lease lives.",
             {"item": ID, "lease": ID, "result": {"type": "object"}}, ["item", "lease"], lambda me, a: S.no_limited("finish") or S.flow.done(me, a)),
    "sign": ("Submit a person's signature over exact content ({v:1, act: batch|erase, ..., nonce, exp}); the act runs only then, as the signer.",
             {"content": {"type": "string"}, "signer": ID, "sig": {"type": "string"}, "sig_pq": {"type": "string"}, "presses": {"type": "array"}}, ["content"],
             lambda me, a: S.doors.sign(me, a)),
    "erase": ("Erase the signer and every trace (signed content with act: erase, who: the signer); leaves a receipt.",
              {"content": {"type": "string"}, "signer": ID, "sig": {"type": "string"}, "sig_pq": {"type": "string"}}, ["content", "signer", "sig"],
              lambda me, a: S.doors.erase(me, a)),
    "tool_counts": ("Shape-only use counts per tool per UTC day (calls, errors, retries, latency buckets) for the tools you are offered. "
                    "No arguments, ids or text are ever counted.", {"tool": {"type": "string"}, "days": {"type": "integer"}}, [],
                    lambda me, a: counts_for(me, a)),
    "report_friction": ("Report friction with a tool or setup: what went wrong and which tools you tried. Kept as your own Friction node, "
                        "readable by the tool keepers who improve the tools.",
                        {"what": {"type": "string"}, "tried": {"type": "array"}, "on": ID}, ["what"], lambda me, a: friction(me, a)),
}
# test people for a subagent, from the caller's own credential (signin.owner_cred: never a test token's); the same functions
# as POST /v1/test-account, GET /v1/test-accounts and POST /v1/test-account/{id}/enter
GENERIC.update({
    "test_account_new": ("Make one of your test people and a token for it (a subagent acts as it on /mcp with this token); with person, "
                         "a fresh token for one of yours. The token ends with your own token or session, and lasts at most 1 h.",
                         {"person": ID}, [], lambda me, a: S.signin.test_new(a)),
    "test_accounts": ("Your live test people.", {}, [], lambda me, a: S.signin.test_accounts()),
    "test_account_enter": ("A one-time link (about 2 minutes) that puts a browser already signed in as you inside one of your test people.",
                           {"person": ID}, ["person"], lambda me, a: S.signin.test_enter(a["person"])),
})
# call_tool: a declared tool by its name, for a client whose tool list was read before that tool was declared or landed (its list
# is stale). call_tool() below unwraps it before anything else, so the named tool runs exactly as its own tools/call would: the
# same lookup (declared, as the caller), checks, R2, write checks, request_id, dry_run and log line. No new right: a tool the caller is
# not offered is 404 as it is directly, and a core call is refused (it is called by its own name).
GENERIC["call_tool"] = ("Run a declared tool by name, as if it were called directly: name, and args (its inputs, with request_id "
                        "and dry_run where it has them). For a tool declared after your tool list was read.",
                        {"name": {"type": "string"}, "args": {"type": "object"}}, ["name"],
                        lambda me, a: unwrap_refused(a))
# every call of docs/api.md is offered, plus the loop's two (tool_counts, report_friction)
import brain_tools                                 # the brain_* names chats already use (brain_tools.py): adapters over the calls above
import toolsession                                 # which declared tools fit the node open in a session
import declared_call                                 # a declared tool's call and the refusals of its write steps
import toolfield                                    # an edit step's computed values: op trees and $field (19 Dec 2026)
import inbox                                       # step 56: the inbox block on tools/call replies, from what Setups declare
GENERIC.update(brain_tools.TOOLS)
# (7.5): /mcp offers only what pkg (brain/pkg) calls; every other call stays on REST, and a package may declare
# its own tools over them. batch keeps every op, so writes stay possible.
MCP_OFFER = ("whoami", "get_node", "get_nodes", "find", "walk", "batch", "apply", "call_tool")
ALL_CALLS = GENERIC                                # every call above; a declared read tool's steps run these (TOOL_READS)
GENERIC = {k: GENERIC[k] for k in MCP_OFFER}


def id_text(ids):
    """a list of ids as the read door's comma-separated text"""
    text = ""
    for one in ids:
        text += ("," if text else "") + str(one)
    return text


def read_get_nodes(me, args):
    """get_nodes: ids (a list, or comma-separated text) or keys, with of or space as get_node's"""
    args = dict(args)
    if isinstance(args.get("ids"), list):
        args["ids"] = id_text(args["ids"])
    return ALL_CALLS["get_nodes"][3](me, args)


# (7.6): a declared read tool's steps run the same functions the core's calls run, with the caller's own rights
TOOL_READS = {"get": ALL_CALLS["get_node"][3], "get_many": read_get_nodes, "find": ALL_CALLS["find"][3],
              "sum": ALL_CALLS["sum"][3], "tally": ALL_CALLS["tally"][3], "get_bytes": ALL_CALLS["get_bytes"][3], "size": tool_bytes, "ids": id_text}
WRITE_ARGS = {"request_id": {"type": "string", "pattern": "^[A-Za-z0-9._:-]{8,120}$"}, "dry_run": {"type": "boolean"}}   # C3a
ALSO_WRITE = ("edit_fields", "report_friction", "apply")   # tools that write with no door of their own in V1 (write_args)

# A Tool is offered from a parent it is `in`: a Setup node or a Collection node.
# shared = the Tool's current revision is not the operator's while its parent's is (no collection named by a key): anyone who
# may change it edits a tool the operator's parent offers, so it may not hold grant operations.
# R2 (rights plan): a tool is offered only from a parent the caller has taken on: a Setup or Collection landed (kind 110) on the caller
# or on a group the caller is in, or on "all" (only the operator lands there, R9). (7.4): a parent the operator
# wrote is no longer offered by that alone; only a landing offers. Visibility alone offers nothing. Name clashes: a vouched tool first, then the earliest landing (core seq), never id.
DECLARED = """SELECT t.id, t.body, t.rev, s.id,
    (s.id = %(sh)s::uuid OR EXISTS (SELECT 1 FROM link x WHERE x.src = s.id AND x.kind = 5 AND x.dst = %(sh)s::uuid)) AS shared,
    core_operator_member(t.by) AS tv,
    (SELECT min(g.seq) FROM link g WHERE g.dst = s.id AND g.kind = 110
       AND g.src = ANY (core_groups())) AS landed_seq,
    core_operator_member(s.by) AS sv
  FROM node t JOIN link l ON l.src = t.id AND l.kind = 5 JOIN node s ON s.id = l.dst
  WHERE t.body LIKE '%%"Tool"%%' AND (s.body LIKE '%%"Setup"%%' OR s.body LIKE '%%"Collection"%%')
    AND core_may_see(t.id) AND core_may_see(s.id)"""
# corefast.2, step 31 (core/sql/43-page-path.sql): the same rows from core_declared, which reads no row policy (DECLARED's plan inlined
# node's and link's walls four times: ~15 ms and ~1,200 buffers to plan alone, 0.96 s mean under the u100 load) and judges only the tools
# whose parent is landed on the caller's side or the operator's, in one access call. DECLARED stays for a database before step 31.
DECLARED_CALL = "SELECT tid, body, rev, sid, shared, tv, landed_seq, sv FROM core_declared(%(sh)s::uuid)"
DECLARED_FN = None
NO_SHARED = "00000000-0000-0000-0000-000000000000"   # core_declared(sh)'s own `shared` names no collection; see shared()


def shared(tv, sv):
    """a tool someone other than the operator wrote last, offered from a parent the operator wrote: it may not hold grant operations"""
    return bool(sv) and not tv


def parent_kind(body):
    try: return json.loads(body).get("kind")
    except (ValueError, AttributeError): return None


LANDED_ERR: set = set()


def landed_tools_failed(e):
    """core_landed_tools() failed: every tool landed on "all" drops out of tools/list. Said once per error class and SQLSTATE on stderr
    (the pod log), the error's own words cut to 300 characters: names of functions and columns, never a body, a key or a caller."""
    k = (type(e).__name__, getattr(e, "sqlstate", None))
    if k in LANDED_ERR: return
    LANDED_ERR.add(k)
    import sys
    print("mcp: core_landed_tools failed (%s, sqlstate %s): %s" % (k[0], k[1], str(e).splitlines()[0][:300] if str(e) else ""),
          file=sys.stderr, flush=True)


def declared(me, coll=None):
    """name -> (tool node, parent id, shared) for every Tool node the caller may see that is `in` a Setup or Collection node the caller
    may see. coll: a set of parent ids; when given, only tools in those parents are offered (the client's choice of collections)."""
    global DECLARED_FN
    out = {}
    with S.tx(me) as c:
        if DECLARED_FN is None:
            DECLARED_FN = c.execute("SELECT to_regprocedure('core_declared(uuid)') IS NOT NULL").fetchone()[0]
        rows = c.execute(DECLARED_CALL if DECLARED_FN else DECLARED, {"sh": NO_SHARED}).fetchall()
    rows = [r for r in rows if r[6] is not None]                     # landed on the caller's scope only (no vouched offer)
    try:                                                             # step 17: a setup landed on a group the caller is in, by the group's
        with S.tx(me) as c:                                          # creator, offers its tools even when the setup node is not shared
            seen = {str(r[0]) for r in rows}
            for tid, body, rev, sid, lseq, tv in c.execute("SELECT tid, body, rev, sid, landed_seq, tv FROM core_landed_tools()").fetchall():
                if str(tid) not in seen: rows.append((tid, body, rev, sid, False, tv, lseq, False))
    except S.psycopg.Error as e:                                     # a database before step 17; any other error is said once (not data)
        landed_tools_failed(e)
    rows.sort(key=lambda r: (0 if r[5] else 1, r[6] if r[6] is not None else 0, str(r[0])))
    for tid, body, rev, sid, _sh, tv, _lseq, sv in rows:
        if coll and str(sid) not in coll: continue
        try: t = json.loads(body)
        except ValueError: continue
        if not isinstance(t, dict) or t.get("kind") != "Tool" or not isinstance(t.get("name"), str): continue
        if t["name"] in GENERIC or t["name"] in out: continue          # a generic call's name is never shadowed; the first in R2's order wins
        out[t["name"]] = (dict(t, id=str(tid), rev=rev, vouched=bool(tv)), str(sid), shared(tv, sv))
    return out


def gone_state(t, now=None):
    """None for a live tool; "gone" while a gone tool still answers 410 (until `until`); "past" after it (not offered at all)"""
    if t.get("status") != "gone": return None
    import datetime
    now = now or datetime.datetime.now(datetime.timezone.utc)
    try: until = datetime.datetime.fromisoformat(str(t.get("until")).replace("Z", "+00:00"))
    except ValueError: return "past"                                 # a gone tool with no readable until is simply not offered
    if until.tzinfo is None: until = until.replace(tzinfo=datetime.timezone.utc)
    return "gone" if now < until else "past"


GRANT_KINDS = {1, 2, 3, 5}           # member, see, change, in


def grant_ops(calls):
    """the steps of a tool's calls that could grant or take rights: a link/unlink of kind member/see/change/in, a sign or an erase,
    or a step whose op or kind is a placeholder (it could become any of those). [] when there is none."""
    bad = []
    if not isinstance(calls, list): return ["calls is not a list"]
    for i, a in enumerate(calls):
        if not isinstance(a, dict): bad.append("step %d is not an object" % i); continue
        op = a.get("op")
        if not isinstance(op, str): bad.append("step %d: op is not fixed" % i); continue
        if op in ("sign", "erase"): bad.append("step %d: %s" % (i, op)); continue
        if op in ("link", "unlink"):
            k = a.get("kind")
            if isinstance(k, (dict, list)): bad.append("step %d: link kind is not fixed" % i); continue
            try: kn = S.kind_of(k)                                   # a name stands only for 100..32767: never a grant kind
            except S.Fail: continue                                  # an unknown kind fails in the core anyway
            if kn in GRANT_KINDS: bad.append("step %d: %s link" % (i, S.KIND_NAMES.get(kn, kn)))
    return bad


def schema(props, req): return {"type": "object", "properties": props, "required": req, "additionalProperties": False}


def tools_list(me, coll=None):
    return _list_of(declared(me, coll))


def _list_of(found):
    tools = [{"name": n, "description": d, "inputSchema": schema(dict(p, **write_args(n)), r)} for n, (d, p, r, _) in GENERIC.items()]
    for n, (t, sid, shared) in found.items():
        g = gone_state(t)
        if g == "past": continue
        offer = toolsession.offer_of(t)
        if offer is None:
            continue                                     # an offer that cannot be read: not offered at all
        desc = "Gone: use %s instead (until %s)." % (_q(t.get("use"), 80), _q(t.get("until"), 40)) if g else _q(t.get("description", ""), 300)   # D3: author text is quoted data
        sch = t.get("input_schema") or schema({}, [])
        meta = {"brain/tool_node": t["id"], "brain/setup": sid, "brain/rev": t["rev"], "brain/shared": shared}
        if offer.declares_anything():
            meta["brain/offer"] = offer._asdict()        # only_fitting reads it there (kept with the cached list)
        if toolsession.is_read_tool(t.get("calls")):
            listed_schema = sch                          # a read tool has no request_id and no dry_run
        else:
            listed_schema = with_write_args(sch)
        tools.append({"name": n, "description": desc, "inputSchema": listed_schema, "_meta": meta})
    return {"tools": tools}


TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "object": dict, "array": list}


def check(sch, args):
    """the small part of JSON Schema a tool's inputs need: object, required, properties' types, additionalProperties false, and
    the bounds a declared tool's Field states (input-max, 19 Dec 2026: a declared max was listed and not checked)"""
    if not isinstance(args, dict): raise S.Fail(400, "arguments must be an object")
    props = sch.get("properties", {})
    for k in sch.get("required", []):
        if k not in args: raise S.Fail(400, "missing input %r" % k)
    for k, v in args.items():
        if k not in props:
            if sch.get("additionalProperties") is False: raise S.Fail(400, "unknown input %r" % k)
            continue
        check_value(props[k], v, "input %r" % k)


def check_value(p, v, what):
    """one value against its property: type, enum, maxLength and pattern of a string, maximum/minimum of a number,
    maxItems and items of a list. A null passes the bounds: whether it may be sent is the type's matter"""
    ty = p.get("type")
    tys = ty if isinstance(ty, list) else [ty] if ty else []
    if tys and not any(isinstance(v, TYPES[x]) and not (x in ("integer", "number") and isinstance(v, bool)) for x in tys if x in TYPES):
        raise S.Fail(400, "%s is not %s" % (what, "/".join(tys)))
    if "enum" in p and v not in p["enum"]: raise S.Fail(400, "%s is not one of %s" % (what, p["enum"]))
    if isinstance(v, str):
        if isinstance(p.get("maxLength"), int) and len(v) > p["maxLength"]:
            raise S.Fail(400, "%s is %d characters, more than its max %d" % (what, len(v), p["maxLength"]), reason="too_long")
        if isinstance(p.get("pattern"), str):
            try: rx = re.compile(p["pattern"])
            except re.error as e: raise S.Fail(400, "%s: the tool's pattern does not compile" % what) from e
            if not rx.search(v): raise S.Fail(400, "%s does not match %s" % (what, p["pattern"]))
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(p.get("maximum"), (int, float)) and v > p["maximum"]:
            raise S.Fail(400, "%s is %s, more than its maximum %s" % (what, v, p["maximum"]))
        if isinstance(p.get("minimum"), (int, float)) and v < p["minimum"]:
            raise S.Fail(400, "%s is %s, less than its minimum %s" % (what, v, p["minimum"]))
    elif isinstance(v, list):
        if isinstance(p.get("maxItems"), int) and len(v) > p["maxItems"]:
            raise S.Fail(400, "%s has %d items, more than its max %d" % (what, len(v), p["maxItems"]))
        if isinstance(p.get("items"), dict):
            for i, x in enumerate(v): check_value(p["items"], x, "%s item %d" % (what, i))


OWN_KEY = toolsession.KEY_NAME   # a key in the caller's own group's key space (connections.ENTRY_KEY): [a-z][a-z0-9_-]{0,63}


def own_keyed(me, name):
    """{"$account": "<name>"} in a declared tool's calls: the caller's OWN node at key <name> in the key space of its own group
    (the one sign-in writes at the caller's key), worked out here from the caller's identity alone; never an id the caller sends.
    400 when the author's name is not such a key; 403 when the caller has none there it may see (no such group, or no node at
    that key). -> its id"""
    if not (isinstance(name, str) and OWN_KEY.fullmatch(name)): raise S.Fail(400, "$account names a key: [a-z][a-z0-9_-]{0,63}")
    me = str(me)
    group = S.seedkeys.key_id(me, "account-group:" + me)
    coll = S.seedkeys.space_key_id(group, name)
    if not (S.may_see(me, group) and S.may_see(me, coll)):
        raise S.Fail(403, "the caller has no node of its own at %s" % name, reason="no_account")
    return coll


def own_tool_node(me, tool_id, name):
    """{"$own": "<key>"} in a declared tool's calls: the CALLER's own node this tool keyed at <key>, the node a keyed create of
    this tool writes for the caller: key "tool:<this Tool's id>:<key>" in the caller's own key space (no space), so its id is
    core_key_id(key) as the caller (seedkeys.key_id(me, key), core/sql/23-own-ids.sql). Worked out from the caller and the tool
    alone, not from what the caller sends: another person's node, or a node another tool keyed, has another id. 400 when
    <key> is not a key name; 404 when the caller has no such node it may see (no create). -> its id"""
    if not (isinstance(name, str) and OWN_KEY.fullmatch(name)): raise S.Fail(400, "$own names a key: [a-z][a-z0-9_-]{0,63}")
    nid = S.seedkeys.key_id(str(me), "tool:%s:%s" % (tool_id, name))
    if not S.may_see(str(me), nid):
        raise S.Fail(404, "the caller has no node of its own at this tool's key", reason="not_found")
    return nid


def fill(x, args, names, own=None, own_tool=None):
    """the caller's inputs into {"$in": name}; own(name) into the author's {"$account": name}, the caller's own node (own_keyed);
    own_tool(name) into the author's {"$own": name}, the caller's own node this tool keyed (own_tool_node).
    A value the caller sent is put in as sent and never filled again: that placeholder is the author's, never the caller's."""
    if isinstance(x, dict):
        if set(x) == {"$account"}:
            if own is None: raise S.Fail(400, "$account is filled only when a declared tool runs")
            return own(x["$account"])
        if set(x) == {"$own"}:
            if own_tool is None: raise S.Fail(400, "$own is filled only when a declared tool runs")
            return own_tool(x["$own"])
        if set(x) == {"$in"}:
            n = x["$in"]
            if n not in names: raise S.Fail(400, "the tool's calls name an input it does not declare: %r" % n)
            if n not in args: raise S.Fail(400, "missing input %r" % n)
            return args[n]
        return {k: fill(v, args, names, own, own_tool) for k, v in x.items()}
    if isinstance(x, list): return [fill(v, args, names, own, own_tool) for v in x]
    return x


def with_write_args(sch):
    """a declared tool's input schema as listed: every declared tool writes, so it is listed with request_id and dry_run (C3a)"""
    return dict(sch, properties=dict(sch.get("properties") or {}, **WRITE_ARGS)) if isinstance(sch, dict) else sch


def write_args(n):
    """which of request_id and dry_run a GENERIC tool is listed with (C3a): both for ALSO_WRITE and the brain_* writers; else those
    its door in V1 (the tool's name, - for _, any method but GET) has in its body; none for a tool that reads"""
    if n in ALSO_WRITE + brain_tools.WRITERS: return WRITE_ARGS
    d = [d for d in S.V1 if d.name == n.replace("_", "-") and set(d.methods) != {"GET"}]
    return {k: v for k, v in WRITE_ARGS.items() if d and k + "?" in d[0].body}


def unwrap_refused(a):
    """call_tool reached as a plain GENERIC call (a door that does not unwrap it): refused"""
    raise S.Fail(400, "call_tool runs only as a tools/call")


def unwrap(name, args):
    """call_tool(name, args) -> (name, args) of the declared tool it names; any other call as it is"""
    if name != "call_tool": return name, args
    d, p, r, _ = GENERIC["call_tool"]
    check(schema(p, r), args if args is not None else {})
    inner = args["name"]
    if inner in GENERIC: raise S.Fail(400, "%s is a core call: call it by its own name" % inner, reason="not_declared")
    S.AGENT.tool = obs_tool_name(inner)                  # obs's line names the tool run, as its own tools/call does
    return inner, args.get("args") or {}


def call_tool(me, name, args, coll=None, session=None, *, guard=None):
    """one tool call. request_id: one per call, sent again on a retry: its writes apply once (write() numbers them <id>:<n> and hashes
    the call's name and arguments). dry_run: its writes run and roll back. call_tool(name, args) is the declared tool it names (unwrap)."""
    name, args = unwrap(name, args)
    args = dict(args or {})
    rid, dry = args.pop("request_id", None), args.pop("dry_run", False)
    if rid is not None and not (isinstance(rid, str) and re.fullmatch(r"[A-Za-z0-9._:-]{8,120}", rid)): raise S.Fail(400, "request_id: 8 to 120 of A-Z a-z 0-9 . _ : -")
    if not isinstance(dry, bool): raise S.Fail(400, "dry_run is true or false")
    w = write_args(name) if name in GENERIC else WRITE_ARGS
    if rid is not None and "request_id" not in w: raise S.Fail(400, "%s has no request_id: it is for tools that write" % name)
    if dry and "dry_run" not in w: raise S.Fail(400, "%s has no dry_run" % name)
    S.AGENT.rid, S.AGENT.nwrite, S.AGENT.dry = rid, 0, dry
    S.AGENT.rsum = hashlib.sha256(json.dumps([name, args], sort_keys=True, separators=(",", ":")).encode()).hexdigest() if rid else None
    try: return _call(me, name, args, coll, session, guard)   # session: the session id (toolsession.py), None on REST
    finally: S.AGENT.rid = S.AGENT.rsum = None; S.AGENT.dry = False


def _call(me, name, args, coll=None, session=None, guard=None):
    if name in GENERIC:
        if guard: guard(name, None, None, None)
        d, p, r, f = GENERIC[name]; check(schema(p, r), args); return f(me, args)
    t = declared(me, coll).get(name)
    g = gone_state(t[0]) if t else None
    if not t or g == "past": raise S.Fail(404, "no such tool %r for this caller" % name)
    t, shared = t[0], t[2]
    if g: raise S.Fail(410, "gone, use %s" % t.get("use"), use=t.get("use"), until=t.get("until"))
    return run_declared(me, name, t, shared, args, session, guard)


def run_declared(me, name, tool, shared, args, session, guard=None):
    """Run one declared tool for the caller:
      1. it must fit the node open in the session now (on, needs_change, when), or it is refused
         409 "not offered now";
      2. the open node's id and rev go into its {"$open": ...} placeholders, the server's time into its {"now": "time"} values
         (with plus_minutes or plus_days: toolsession.fill_now), then the caller's inputs
         into {"$in": ...}, the caller's own node into {"$account": "<key>"} (own_keyed) and the caller's own node this tool
         keyed into {"$own": "<key>"} (own_tool_node; only an end's, unend's or edit's id: toolsession.own_step_problems);
      3. a read tool runs its reads, each answering what the REST read answers;
      4. a write tool runs as one batch with the caller's own rights (run_writes);
      5. after a tool that opens, its first answer's node is the session's open node, and the
         session's streams are told; opens: "<field>" opens the node that field of the first answer's record names;
      6. a tool with lease: "take" leases the record its first step edited, at the rev it left ({job, rev} in the
         answer): the session's writes carry it as their cause until a tool with lease: "end" clears it (core/sql/66-job-lease.sql)."""
    offer = declared_call.declared_offer(name, tool, session)
    fact_kinds = toolsession.fact_kinds_read(offer.when)
    open_node = None
    if offer.on is not None:
        open_node = toolsession.open_node_of(me, session, fact_kinds)
    refuse_unless_offered(name, offer, open_node)

    input_schema = tool.get("input_schema") or schema({}, [])
    check(input_schema, args)
    if offer.like_open and open_node is not None:          # each input like_open names: another node of the open node's kind
        with S.tx(me) as c:
            toolsession.refuse_unlike_open(c, name, offer, open_node, args)
    calls = tool.get("calls")
    if open_node is not None:
        calls = toolsession.fill_open(calls, open_node)
    calls = toolsession.fill_now(calls)                     # the server's clock, before the caller's inputs: a sent {now} is data
    names = set(input_schema.get("properties", {}))
    if toolsession.is_read_tool(calls):                     # a read step leaves out what an optional input the call left out names
        calls = toolsession.leave_out_unsent(calls, args, names, set(input_schema.get("required") or ()))
    misplaced = toolsession.own_step_problems(calls)       # $own and existing as the author wrote them, before the inputs are filled
    misplaced += [p for i, step in enumerate(calls if isinstance(calls, list) else []) if isinstance(step, dict)
                  for p in toolfield.step_problems(i, step)]      # computed values (toolfield.py), checked again as the tool runs
    if misplaced:
        raise S.Fail(403, "a tool step may not do this (R2)", steps=misplaced)
    calls = toolfield.bind(calls, lambda x: fill(x, args, names))   # an edit's computed places: worked out by op_edit, at its rev
    mine, kept = {}, {}                                      # name -> the caller's own node there, each worked out once
    ops = fill(calls, args, names, lambda n: mine[n] if isinstance(n, str) and n in mine else mine.setdefault(n, own_keyed(me, n)),
               lambda n: kept[n] if isinstance(n, str) and n in kept else kept.setdefault(n, own_tool_node(me, tool["id"], n)))
    if not isinstance(ops, list) or not ops:
        raise S.Fail(400, "the tool declares no calls")

    if guard: guard(name, tool, ops, open_node)
    if toolsession.is_read_tool(ops):
        if S.AGENT.rid is not None or S.AGENT.dry:
            raise S.Fail(400, "%s reads: request_id and dry_run are for tools that write" % name)
        answer = {"tool": tool["id"], "results": toolsession.run_reads(me, ops, tool.get("vouched"), TOOL_READS)}
    else:
        answer = run_writes(me, name, tool, shared, args, input_schema, ops, offer, open_node, fact_kinds, tuple(mine.values()),
                            tuple(kept.values()))

    return declared_call.after_declared(me, session, offer, answer)


def refuse_unless_offered(name, offer, open_node):
    """A tool that does not fit what is open now is refused, naming the check that failed (on, when or needs_change)."""
    failed = toolsession.failed_check(offer, open_node)
    if failed is not None:
        raise S.Fail(409, "not offered now", tool=name, failed=failed, reason="not_offered")


def run_writes(me, name, tool, shared, args, input_schema, ops, offer, open_node, fact_kinds, own=(), owned=()):
    # ops may carry toolfield.Computed objects (a declared edit's computed set and checks): resolved in op_edit; do not json.dumps them here
    """The write half of run_declared: today's checks on the steps, then one batch with the caller's own rights.

    When the tool is for an open node, the batch's own transaction first reads that node again (still_offered) and
    refuses the call, writing nothing, when the node is no longer the one the tool was offered on:
      - its revision changed since run_declared read it (409 "not offered now", failed "rev"): any change to its body,
        including a field a `when` reads, or its kind;
      - or it no longer fits (on, needs_change, when), read with the caller's rights at that moment.
    An edit step must also carry {"$open": "rev"}, so the edit itself is refused by the core if the node moves after
    that read. What is left: a fact a `when` reads (record.facts.<kind>) is not in the revision. A fact of that
    kind committed by someone else after still_offered read it and before this batch commits is not seen; the window is
    that one transaction, and the tool runs as if offered on the facts as they were at its start.
    A keyed create with existing: "unend" (re-press) leaves the batch without that field; its key goes to server.op_node through
    AGENT.repress for this one write, so a create that finds the caller's own node at that key unends it and answers it.
    like_open is checked there again after the batch's steps (still_like_open), with plain reads and no lock: a kind edit
    committed before that read refuses (400) and the batch rolls back; one committed after it, before the commit, is not
    seen (the same one-transaction window as the facts above)."""
    off_the_open_node = toolsession.edits_off_the_open_node(tool.get("calls")) if offer.on is not None else []
    if off_the_open_node:
        raise S.Fail(403, "a tool step may not do this", steps=off_the_open_node)
    if shared and grant_ops(ops):                                    # checked again when it runs, on the filled steps
        raise S.Fail(403, "a shared tool may not hold grant operations", steps=grant_ops(ops))
    open_ids = ()
    if open_node is not None:
        open_ids = (open_node.id,)                   # the caller chose to open it: it counts as an id the caller sent
    ops = keyed_by_inputs(me, tool, args, ops)       # a create keyed by the call's inputs: its key text, worked out here
    calls = tool.get("calls")
    bad = step_limits(me, ops, args, tool.get("vouched"), tool["id"], input_schema, calls, open_ids, own, owned)
    if bad:
        raise S.Fail(403, "a tool step may not do this (R2)", steps=bad)

    def still_offered(c):
        now = toolsession.read_open_node(c, open_node.id, fact_kinds)
        if now is not None and now.rev != open_node.rev:
            raise S.Fail(409, "not offered now", tool=name, failed="rev", reason="not_offered")
        refuse_unless_offered(name, offer, now)

    def still_like_open(c, out):
        """like_open again, after the batch's steps and in its own transaction, with plain reads (no lock: a caller may name a
        node it may only read). A named node whose kind changed meanwhile refuses with 400, and the whole batch rolls back."""
        toolsession.refuse_unlike_open(c, name, offer, open_node, args)
        return None                                  # adds no answer (server.write)

    check_first = still_offered if open_node is not None else None
    check_last = still_like_open if offer.like_open and open_node is not None else None
    repress = frozenset(a["key"] for a in ops if isinstance(a, dict) and a.get("op") == "node" and a.get("existing") == toolsession.EXISTING)
    ops = [{k: v for k, v in a.items() if k != "existing"} if isinstance(a, dict) else a for a in ops]
    # AGENT.repress is the one thread-state side path of $own and existing: set here around this one write, read only by
    # server.op_node (a re-press of the caller's own key), emptied after it whatever happens; nothing else is passed that way
    S.AGENT.repress = repress
    try:
        # Only a declared, vouched tool can supply destinations resolved from $account.
        results = S.write(me, ops, pre=check_first, post=check_last,
                          account_folders=own if tool.get("vouched") and not shared else ())
    finally: S.AGENT.repress = frozenset()
    return {"tool": tool["id"], "results": results}


def keyed_by_inputs(me, tool, args, ops):
    """A create step keyed by the call's inputs (toolstep.v1 input_key): key {"args": [<input>, ...]} and/or
    {"field": {"arg": <an input naming a record>, "path": <a field of that record>}}. Its key becomes the text
    toolsession.input_key_text works out: "tool:<this Tool's id>:" + sha256 of the canonical JSON of the values it names, in the
    caller's own key space (no space, so the node's id is key_id(caller, that text)); not a text the caller sends.
      * args: the named inputs' values, in the order named (one not sent is null; a record's id lowercase, as field's arg);
      * field: the record the input names is read AS THE CALLER; one it may not see, or none, is 404 not_found and nothing is
        written; a record without that field is 400 and nothing is written.
    The same inputs give the same key, so a second call finds the record its first made: op_node raises server.Existing and the
    WHOLE call answers [{id, rev, existing: true}] and writes nothing (no edit, no fact, no link from any other step).
    Which steps are keyed by inputs is read from the Tool's own steps as the author wrote them (tool["calls"], before any input
    is filled), not from the filled ops: a key the author wrote as {"$in": ...} is filled with what the caller sent and goes on
    as it is (a key that is not text is refused by step_limits, as before), so a caller does not choose the names or the path. -> ops"""
    declared = tool.get("calls") if isinstance(tool.get("calls"), list) else []
    keyed = [i for i, step in enumerate(declared) if isinstance(step, dict) and toolsession.is_input_key(step.get("key"))]
    if not keyed:
        return ops
    if len(declared) != len(ops):
        raise S.Fail(403, "a tool step may not do this (R2)", steps=["a key of inputs: the steps run are not the steps written"])
    wrong = toolsession.input_key_name_problems(tool)
    if wrong:
        raise S.Fail(403, "a tool step may not do this (R2)", steps=wrong)
    out = list(ops)
    for i in keyed:
        out[i] = dict(ops[i], key=toolsession.input_key_text(tool["id"], input_key_read(me, declared[i]["key"], args)))
    return out


def input_key_read(me, key, args):
    """what a key of inputs (as the author wrote it) names, for this call: {"args": [...]} and/or {"field": value}"""
    read = {}
    if "args" in key:
        read["args"] = [toolsession.input_key_value(args.get(n)) for n in key["args"]]
    if "field" in key:
        named = args.get(key["field"]["arg"])
        try: named = S.U(named, key["field"]["arg"])
        except S.Fail: raise S.Fail(400, "%s names a record: an id" % key["field"]["arg"]) from None
        visible, found, value = toolsession.field_value(me, named, key["field"]["path"])
        if not visible:
            raise S.Fail(404, "the record the key reads is not there for the caller", reason="not_found")
        if not found:
            raise S.Fail(400, "the record the key reads has no %s" % key["field"]["path"])
        read["field"] = value
    return read


NO_TOOL_KINDS = {1, 2, 3, 110}       # member, see, change, landing: never from a tool step (R2)


def _strings(x):
    if isinstance(x, str): yield x
    elif isinstance(x, dict):
        for v in x.values(): yield from _strings(v)
    elif isinstance(x, list):
        for v in x: yield from _strings(v)


def author_values(sch):
    """values the tool's author fixed in its schema (a default, a const, an enum of one): never "sent by the caller" (S8)"""
    out = set()
    for v in ((sch or {}).get("properties") or {}).values():
        if not isinstance(v, dict): continue
        for x in ([v.get("default"), v.get("const")] + (v["enum"] if isinstance(v.get("enum"), list) and len(v["enum"]) == 1 else [])):
            out |= set(_strings(x))
    return out


def step_limits(me, ops, args, vouched, tool_id="", sch=None, calls=None, open_ids=(), own=(), owned=()):
    """R2: a declared tool's step touches only what the same call creates and the ids the caller sent; never a grant, membership or
    landing link, a consent fact, the caller's own identity node (but a link to or from it of a kind >= 100, not landing) or an
    operator-vouched node; a fixed id the author wrote only when
    the tool itself is vouched by the operator at its current revision. own: the ids own_keyed filled, not counted
    as sent: each only as the dst of an `in` link whose src this call made, refused anywhere else. owned: the ids own_tool_node
    filled ($own), not counted as sent: each only as the id of an end, unend or edit. existing: only "unend", on a keyed create
    with no space (the key is the tool's own, as every key a tool step writes). -> list of refusals ([] = fine)"""
    # S8: only a value the caller supplied counts as sent; any string the author wrote, anywhere in the schema or the
    # calls at any depth, never does
    bad, made, sent = [], set(), {v for v in _strings(args)} - set(_strings(sch)) - set(_strings(calls))
    sent |= set(open_ids)                            # the node open in the session counts as an id the caller sent
    prefix = "tool:%s:" % tool_id
    ids = []
    for i, a in enumerate(ops):
        if not isinstance(a, dict): bad.append("step %d is not an object" % i); continue
        op = a.get("op")
        why = declared_call.step_refusal(i, a, op, prefix)
        if why: bad.append(why); continue
        declared_call.step_ids(me, i, a, op, made, sent, own, owned, vouched, bad, ids)
        if op == "node" and isinstance(a.get("as"), str): made.add(a["as"])
    if ids and not vouched:                                          # a vouched tool is the operator's own: its fixed targets stand
        with S.tx(me) as c:
            vv = {str(r[0]) for r in c.execute("SELECT n.id FROM node n WHERE n.id = ANY (%s::uuid[]) AND core_operator_member(n.by)", ([v for _, v in ids],)).fetchall()}
        bad += ["step %d: an operator-vouched node" % i for i, v in ids if v in vv]
    return bad


TOOL_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def obs_tool_name(name):
    """the tool name as obs's log line carries it: a name as tools are named, else "?" (a caller's free text never reaches the log)"""
    return name if isinstance(name, str) and TOOL_NAME.fullmatch(name) else "?"


def result(obj, err=False):
    return {"content": [{"type": "text", "text": json.dumps(obj, default=str)}], "structuredContent": obj, "isError": err}


def run_tool(me, name, args):
    """one declared tool run outside tools/call (POST /v1/tool): the same call_tool, so the same caller, rights, placeholders and
    existing, with no collection and no session; its answer is the result object tools/call answers. A core call (GENERIC) is
    refused: it has its own door."""
    if name in GENERIC: raise S.Fail(403, "%s is a core call, not a declared tool: not for this door" % name, reason="not_declared")
    S.AGENT.tool = obs_tool_name(name)                                   # obs's line for this request names the tool, as tools/call does
    return result(call_tool(me, name, args))


# ---- (a) server instructions: fixed text plus a description generated from the setups the caller may see ----------------------
BASE = ("This is the brain: nodes (a JSON body with a \"kind\"), links between them and facts on them, each fact with its source. "
        "Read with find, get_node, get_nodes and walk; write with batch. Prefer a declared tool when one "
        "fits: it writes the right shape. A refusal is the core's own answer; it is never worked around.")
SETUPS = """SELECT t.body FROM (
  SELECT DISTINCT ON (s.body::jsonb ->> 'name', s.by) s.body, s.seq FROM node s
  WHERE s.body LIKE '%"Setup"%' AND s.body::jsonb ->> 'kind' = 'Setup' AND core_ended_at(s.id) IS NULL AND core_may_see(s.id)
    AND EXISTS (SELECT 1 FROM link g WHERE g.dst = s.id AND g.kind = 110 AND g.src = ANY (core_groups()))
  ORDER BY s.body::jsonb ->> 'name', s.by, s.seq DESC) t
  ORDER BY t.seq LIMIT 40"""     # run with NO parameters, so a single % is sent as written and node_setup's predicate matches it; R9/D3: only setups the caller has taken on (landed on its scope) or the operator's. R2: one per (name, writer), the newest that has not ended (another writer's Setup of the same name shows beside it and does not hide it) (every version used to count, and the oldest 20 won, so later Setups of a name did not reach the instructions); then by core seq, 40 at most


def _q(x, n=200):
    """setup text goes into instructions as data: one line, no control characters, at most n characters, quoted"""
    t = "".join(ch for ch in str(x) if ch.isprintable()).replace("«", "").replace("»", "")
    return "«" + (t[:n] + "…" if len(t) > n else t) + "»"


def describe(d):
    """one Setup body -> lines; every value from the setup is quoted data (_q), one line each"""
    out = ["Setup %s:" % _q(d.get("name", "?"), 80)]
    dec = d.get("declares") or {}
    if not isinstance(dec, dict): return out
    kinds = dec.get("kinds")
    if isinstance(kinds, list): out.append("- kinds: " + _q(", ".join(map(str, kinds))))
    elif isinstance(kinds, dict):
        for k, v in list(kinds.items())[:30]:
            f = (v or {}).get("fields") or {} if isinstance(v, dict) else {}
            out.append("- kind %s: fields %s" % (_q(k, 60), _q("; ".join(str(n) for n in f) or "none")))
    if dec.get("rules"): out.append("- constraints: " + _q("; ".join(map(str, dec["rules"]))))
    if dec.get("tools"): out.append("- tools: " + _q(", ".join(map(str, dec["tools"]))))
    return out


_INSTR, _ILK = {}, threading.Lock()  # type: ignore[var-annotated]   # caller key -> (listener tools_ver, monotonic time, text): initialize's text, kept per version


def instructions(me):
    """initialize's instructions: kept per caller key while the change listener's tool counter (which moves on Setup writes, landings,
    memberships and grants that reach a Setup) stays put, at most SSE_REFRESH_S; read again otherwise (corefast.1)"""
    L = S.listen.L; k = _key(me, None)
    if L is not None and L.up:
        with _ILK: hit = _INSTR.get(k)
        if hit and hit[0] == L.tools_ver and time.monotonic() - hit[1] < SSE_REFRESH_S: return hit[2]
    seen = L.tools_ver if L is not None else None
    text = _instructions(me)
    if L is not None and L.up and seen == L.tools_ver:
        with _ILK:
            if len(_INSTR) > 10000: _INSTR.clear()
            _INSTR[k] = (seen, time.monotonic(), text)
    return text


def _instructions(me):
    lines = [BASE]
    with S.tx(me) as c: rows = c.execute(SETUPS).fetchall()
    seen = set()
    for (b,) in rows:
        try: d = json.loads(b)
        except ValueError: continue
        if not isinstance(d, dict) or d.get("kind") != "Setup" or json.dumps(d, sort_keys=True) in seen: continue
        seen.add(json.dumps(d, sort_keys=True)); lines += describe(d)
    return "\n".join(lines)


# ---- (d) shape-only counts: per tool per UTC day, in this process; never arguments, ids or text ---------------------------------
import threading, datetime
_cl = threading.Lock()
COUNTS: dict = {}          # (tool name, day) -> {"calls", "errors", "retries", "lat": {bucket: n}}
_last_err: dict = {}       # (caller, tool) -> monotonic time of the last error: a call within 60 s after it counts as a retry
BUCKETS = ((50, "<50ms"), (200, "<200ms"), (1000, "<1s"), (10 ** 9, ">=1s"))


def count_call(me, name, ms, err):
    day = datetime.datetime.now(datetime.timezone.utc).date().isoformat(); now = time.monotonic()
    with _cl:
        r = COUNTS.setdefault((name, day), {"calls": 0, "errors": 0, "retries": 0, "lat": {}})
        r["calls"] += 1
        if now - _last_err.get((me, name), -1e9) < 60: r["retries"] += 1
        if err: r["errors"] += 1; _last_err[(me, name)] = now
        else: _last_err.pop((me, name), None)
        b = next(lbl for lim, lbl in BUCKETS if ms < lim); r["lat"][b] = r["lat"].get(b, 0) + 1
        if len(_last_err) > 100000: _last_err.clear()


def counts_for(me, a):
    names = set(GENERIC) | set(declared(me))               # only the tools this caller is offered
    if a.get("tool"): names &= {a["tool"]}
    days = max(1, min(int(a.get("days") or 14), 90))
    first = (datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(days=days - 1)).isoformat()
    with _cl: rows = [dict(v, tool=n, day=d, lat=dict(v["lat"])) for (n, d), v in COUNTS.items() if n in names and d >= first]
    return {"counts": sorted(rows, key=lambda r: (r["day"], r["tool"])), "kept": "in this brain-api process since it started"}


# ---- (e) the friction fact: the caller's own Friction node, readable by the operator ------------------------------------------
def friction(me, a):
    body = {"kind": "Friction", "what": a["what"][:2000], "tried": [str(x)[:100] for x in (a.get("tried") or [])][:20]}
    if a.get("on"): body["on"] = S.U(a["on"], "on")
    ops = [{"op": "node", "as": "$f", "body": body}]
    with S.tx(S.ALL) as c:
        op = c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END").fetchone()[0]
    if op is not None and str(op) != str(me): ops.append({"op": "link", "src": str(op), "dst": "$f", "kind": "see"})
    try: r = S.write(me, ops)
    except S.Fail as f:
        if f.status not in (403, 404) or len(ops) == 1: raise
        r = S.write(me, ops[:1])                                      # the operator not reachable here: the node stays the caller's own
    marks = {k: True for k in ("replayed", "dry_run") if r[0].get(k)}      # C3a: as write() marked its answers
    return dict({"friction": r[0]["id"], "shared_with_keepers": len(r) == 2}, **marks)   # api.v1's name: shared with the operator


# ---- (f) security: no grant operations in a shared tool --------------------------------------------------------------------
def before_write(c, me, ops, refs):
    """in the write's own transaction, before its ops: nothing now (the tool-keepers group and its daily cap were package
    records at fixed keys; the core reads none). Kept as the seam server.write and gatebatch call."""
    return

TOOL_FIELDS = {"name", "calls", "on", "when", "needs_change", "opens", "like_open", "lease", "input_schema"}


def refuse_tools_that_cannot_run(c, ops, refs, out):
    """Every Tool node this batch writes must be one that could run (toolsession.problems_in_tool): its calls all read
    or all write, a reading one never grants, signs or erases, its offer fields are readable, and, in a tool with `on`,
    its edits are only of the open node at the revision offered. Else the whole batch is refused (400) before it
    commits, so a broken tool is refused when it is written, not when it is called."""
    for number, step in enumerate(ops):
        answer = out[number] if number < len(out) else None
        body = written_tool_body(c, step, refs, answer)
        if body is None:
            continue
        problems = toolsession.problems_in_tool(body)
        if body.get("name") in GENERIC:              # never offered: declared() skips it, so a generic call is never shadowed
            problems.append("the name %s is a generic call's" % body["name"])
        if problems:
            raise S.Fail(400, "this tool could never run as written", steps=problems, reason="refused")
        if toolsession.declares_offer(body) and not offers_served_everywhere():
            raise S.Fail(400, "on, when, needs_change and opens wait until every replica runs step-49 code",
                         reason="refused")
        if body.get("like_open") and not offers_served_everywhere(toolsession.LIKE_OPEN_STEP):   # an empty list names nothing
            raise S.Fail(400, "like_open waits until every replica runs step-51 code", reason="refused")
        if toolsession.declares_lease(body) and not offers_served_everywhere(toolsession.LEASE_STEP):
            raise S.Fail(400, "lease and opens: \"<field>\" wait until every replica runs step-56 code", reason="refused")


def offers_served_everywhere(need=None):
    """toolsession.every_replica_reads_offers, for this process: its deploy step, and the schema record the listener
    read last (the same record readiness judges). need: the code step every serving replica must have reached
    (OFFERS_STEP by default; LIKE_OPEN_STEP for like_open, which older code would ignore and so run unchecked)."""
    deployed_step = os.environ.get("BRAIN_SCHEMA_SEQ") or None
    return toolsession.every_replica_reads_offers(deployed_step, _listener().schema, need or toolsession.OFFERS_STEP)


def written_tool_body(c, step, refs, answer):
    """The Tool body a node or edit step leaves behind, or None when the step leaves no Tool. An edit that sets or
    unsets only some fields is read back from the node, and only when it touches a field a tool's checks read."""
    if step.get("op") not in ("node", "edit"):
        return None
    touched = set(step.get("set") or {}) | set(step.get("unset") or [])
    if "body" in step:
        body = step["body"]
        if isinstance(body, str):
            try:
                body = json.loads(body)
            except ValueError:
                return None
    elif TOOL_FIELDS & touched and isinstance(answer, dict) and answer.get("id"):
        text = c.execute("SELECT body FROM node WHERE id = %s", (answer["id"],)).fetchone()
        try:
            body = json.loads(text[0]) if text else None
        except ValueError:
            return None
    else:
        return None
    if isinstance(body, dict) and body.get("kind") == "Tool":
        return body
    return None


SHARED_TOOLS = """WITH ids AS (SELECT DISTINCT unnest(%(ids)s::uuid[]) AS id),
  cand AS (SELECT id FROM ids UNION SELECT l.src FROM link l JOIN ids ON l.dst = ids.id AND l.kind = 5)
SELECT n.id, n.body FROM node n JOIN cand ON cand.id = n.id WHERE n.body LIKE '%%"Tool"%%' AND n.by <> core_operator()
  AND EXISTS (SELECT 1 FROM link a JOIN node p ON p.id = a.dst WHERE a.src = n.id AND a.kind = 5 AND p.by = core_operator()
              AND (p.body LIKE '%%"Setup"%%' OR p.body LIKE '%%"Collection"%%'))"""


def after_write(c, me, ops, refs, out):
    """in the write's own transaction, after its ops: every Tool the batch made, edited or linked that is now shared (written last by
    someone other than the operator, `in` a Setup or Collection the operator wrote) must hold no grant operation; else the whole batch is
    refused (403) and rolls back. Other tools are not re-checked here (one bad tool must not block every change); the run-time check covers them."""
    refuse_tools_that_cannot_run(c, ops, refs, out)
    ids = set()
    for a in ops:
        for k in ("id", "src", "dst", "as"):
            v = a.get(k)
            if isinstance(v, str): ids.add(S.as_id(refs, v))
    for r in out:
        if isinstance(r, dict) and isinstance(r.get("id"), str): ids.add(r["id"])
    ids = [i for i in ids if re.fullmatch(r"[0-9a-f-]{36}", str(i))]
    if not ids: return
    for tid, body in c.execute(SHARED_TOOLS, {"ids": ids}).fetchall():
        try: t = json.loads(body)
        except ValueError: continue
        if not isinstance(t, dict) or t.get("kind") != "Tool": continue
        bad = grant_ops(t.get("calls")) if t.get("status") != "gone" else []
        if bad: raise S.Fail(403, "a shared tool may not hold grant operations", tool=str(tid), steps=bad, reason="not_allowed")


# ---- (c) listChanged: GET /mcp opens an SSE stream that says notifications/tools/list_changed when the caller's tool list changes --
# corefast.1 (27 Nov 2026): ONE shared list per process per caller key (caller, chosen collections, a task token's bound: everything
# tx() and declared() read), rebuilt only when the change listener's tool version moves (core/api/listen.py reads core_tools_moved per
# changed window, core/sql/41-tool-changes.sql), then fanned out only when the list really changed. At idle no database work.
# corefast.2 (27 Nov 2026, x100 rerun: one thread per held stream, each waking every few seconds; 1,000 streams pinned a 1-CPU API at
# 101%, readyz missed 150/150, page p95 90 s): a stream holds NO thread. After the handshake the socket is handed to this process's one
# stream hub (one thread, a timer heap): the connection's thread returns at once, and an idle stream is a socket in a selector and a few fields.
# The hub wakes only for (1) the listener's tool version moving (one callback, then one rebuild per caller key, in a small worker pool,
# never per stream), (2) its timer heap: a keep-alive comment per stream every MCP_SSE_PING_S (one scheduler, staggered), a stream's
# end at MCP_SSE_MAX_S, a key's clocks the database writes nothing for (a gone tool's `until`; MCP_SSE_REFRESH_S for a link's until),
# (3) posted work (a stream joining, a build done), and (4) one process-wide check every MCP_SSE_POLL_S (the listener up or down; while it is down each
# caller key rebuilds every MCP_SSE_POLL_S, never each stream).
SSE_MAX_S = float(os.environ.get("MCP_SSE_MAX_S", "600"))
SSE_POLL_S = float(os.environ.get("MCP_SSE_POLL_S", "2"))          # the hub's one process-wide check; key polls only while the listener is down
SSE_PING_S = 50.0                                                        # keep-alive comment per stream, under an edge's 60 s idle limit
SSE_REFRESH_S = 300.0   # the longest a key's list lives with no change named
SSE_GAP_S = 2.0         # at most one rebuild per key per gap (a burst of changes: one rebuild)
SSE_COUNTS = {"builds": 0, "changed": 0, "streams": 0, "pings": 0}
SSE_EVENT = b"event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}).encode() + b"\n\n"


def list_hash(me, coll=None):
    return _hash(tools_list(me, coll))


def _hash(lst):
    return json.dumps([(t["name"], t["description"], (t.get("_meta") or {}).get("brain/rev")) for t in lst["tools"]])


def _key(me, coll):
    return (str(me), frozenset(coll) if coll else None, getattr(S.AGENT, "bound", None))


def _listener():
    return S.listen.ensure(S.listen.dsn())


def _build(e, me, coll):
    """build one key's list; the listener version is read FIRST, so a change landing during the build moves it again"""
    L = _listener()
    seen, now = L.tools_ver, time.monotonic()
    found = declared(me, coll)
    lst = _list_of(found)
    exp = now + SSE_REFRESH_S
    wall = datetime.datetime.now(datetime.timezone.utc)
    for _n, (t, _sid, _shared) in found.items():
        if gone_state(t, wall) == "gone":
            until = datetime.datetime.fromisoformat(str(t.get("until")).replace("Z", "+00:00"))
            if until.tzinfo is None: until = until.replace(tzinfo=datetime.timezone.utc)
            exp = min(exp, now + max(0.0, (until - wall).total_seconds()) + 0.05)
    SSE_COUNTS["builds"] += 1
    return lst, seen, now, exp


class _Key:
    """one caller key's shared list in the hub: h as last built, seen = the listener's tools_ver it was built at"""
    __slots__ = ("key", "me", "coll", "h", "seen", "built", "exp", "busy", "streams", "due")
    def __init__(k, key, me, coll):
        k.key, k.me, k.coll = key, me, coll
        k.h = k.seen = None; k.built, k.exp, k.busy, k.streams, k.due = 0.0, 0.0, False, set(), None


class _Stream:
    """one held stream: a socket (or, offline, a writer), its key, the list hash it last told its client about. A stream
    started with a session (its session header) also knows that session, the node open in it, and the hash of the tools
    that fit it: its client is told when that hash moves, not when the caller's whole list does (_SESSION_STREAMS)"""
    __slots__ = ("sock", "w", "key", "h", "end", "out", "gone", "session", "open_node", "fitting", "__weakref__")
    def __init__(st, sock, w, key, h, session=None, open_node=None, fitting=None):
        st.sock, st.w, st.key, st.h = sock, w, key, h
        st.end, st.out, st.gone = time.monotonic() + SSE_MAX_S, b"", False
        st.session, st.open_node, st.fitting = session, open_node, fitting


_ENTRIES: dict = {}                 # caller key -> _Key, while it has streams (the hub's thread owns them; _HLK guards the map)
_HLK = threading.Lock()
_OPENING: dict = {}                 # caller key -> [event, (hash, build)]: one starting build shared by a key's concurrent openers
DETACHED: set = set()              # sockets handed to the hub: server.Server.shutdown_request leaves them open


class _Hub:
    """one thread per process: a timer heap (pings, ends, key clocks) and a queue of posted work, waiting on one condition; a pool of
    two builder threads. Only stdlib modules codegate allows (threading, socket, collections): no selector, so a closed client is seen
    when its next keep-alive comment is written (a peek first, then the send), at most SSE_PING_S later"""
    def __init__(h):
        import collections
        h.cv = threading.Condition()
        h.posted, h.timers, h.seq = collections.deque(), [], 0
        h.jobs, h.jcv = collections.deque(), threading.Condition()
        h.subbed = False
        threading.Thread(target=h.run, daemon=True, name="sse-hub").start()
        for i in range(2): threading.Thread(target=h.worker, daemon=True, name="sse-build-%d" % i).start()

    def post(h, fn):
        with h.cv: h.posted.append(fn); h.cv.notify()

    def at(h, t, fn):                                        # a binary heap of (t, seq, fn), kept by hand (heapq is not on the allow-list)
        h.seq += 1; q = h.timers; q.append((t, h.seq, fn)); i = len(q) - 1
        while i and q[(i - 1) // 2][:2] > q[i][:2]: q[i], q[(i - 1) // 2] = q[(i - 1) // 2], q[i]; i = (i - 1) // 2

    def pop(h):
        q = h.timers; top = q[0]; last = q.pop()
        if q:
            q[0] = last; i, n = 0, len(q)
            while True:
                c = 2 * i + 1
                if c >= n: break
                if c + 1 < n and q[c + 1][:2] < q[c][:2]: c += 1
                if q[i][:2] <= q[c][:2]: break
                q[i], q[c] = q[c], q[i]; i = c
        return top

    def run(h):
        h.at(time.monotonic() + SSE_POLL_S, h.tick)
        while True:
            with h.cv:
                if not h.posted:
                    wait = (h.timers[0][0] - time.monotonic()) if h.timers else None
                    if wait is None or wait > 0: h.cv.wait(wait)
                fns = list(h.posted); h.posted.clear()
            for fn in fns:
                try: fn()
                except Exception: traceback.print_exc()
            now = time.monotonic()
            while h.timers and h.timers[0][0] <= now:
                fn = h.pop()[2]
                try: fn()
                except Exception: traceback.print_exc()

    def worker(h):
        while True:
            with h.jcv:
                while not h.jobs: h.jcv.wait()
                job = h.jobs.popleft()
            try: job()
            except Exception: traceback.print_exc()

    # ---- streams
    def add(h, st, me, coll):
        with _HLK:
            k = _ENTRIES.get(st.key)
            if k is None: k = _ENTRIES[st.key] = _Key(st.key, me, coll)
            if st.session is not None:
                _SESSION_STREAMS.setdefault(st.session, set()).add(st)
        k.streams.add(st); SSE_COUNTS["streams"] += 1
        if k.h is not None and k.h != st.h and k.seen is not None: h.send(st, SSE_EVENT); st.h = k.h   # moved while it opened
        h.at(time.monotonic() + SSE_PING_S * (0.5 + 0.5 * ((id(st) >> 4) % 997) / 997.0), lambda: h.ping(st))   # staggered
        h.at(st.end, lambda: h.drop(st))
        h.plan(k)

    def ping(h, st):
        if st.gone: return
        if st.sock is not None:                              # a client that closed: its socket reads end-of-file
            try:
                if st.sock.recv(1, socket.MSG_PEEK) == b"": h.drop(st); return
            except (BlockingIOError, InterruptedError): pass
            except OSError: h.drop(st); return
        SSE_COUNTS["pings"] += 1; h.send(st, b": ping\n\n")
        if not st.gone: h.at(time.monotonic() + SSE_PING_S, lambda: h.ping(st))

    def send(h, st, b):
        if st.gone: return
        if st.sock is None:                                  # offline writer (the test's handler): written at once
            try: st.w.write(b); st.w.flush()
            except (BrokenPipeError, ConnectionResetError, OSError): h.drop(st)
            return
        st.out += b; h.flush(st)

    def flush(h, st):
        if st.gone: return
        try:
            while st.out:
                n = st.sock.send(st.out)
                st.out = st.out[n:]
        except (BlockingIOError, InterruptedError): pass
        except OSError: h.drop(st); return
        if len(st.out) > 65536: h.drop(st)                   # a client that stopped reading is let go
        elif st.out: h.at(time.monotonic() + 0.2, lambda: h.flush(st))   # the socket's buffer was full: try again shortly

    def drop(h, st):
        if st.gone: return
        st.gone = True; SSE_COUNTS["streams"] -= 1
        if st.sock is not None:
            try: st.sock.close()
            except OSError: pass
        with _HLK:
            k = _ENTRIES.get(st.key)
            if k is not None:
                k.streams.discard(st)
                if not k.streams: del _ENTRIES[st.key]
            if st.session is not None:
                same_session = _SESSION_STREAMS.get(st.session)
                if same_session is not None:
                    same_session.discard(st)
                    if not same_session:
                        del _SESSION_STREAMS[st.session]

    # ---- sessions: a stream started in a session is told when the tools that fit its open node change
    def session_changed(self, session):
        """the session has another node open (a call in this process): its streams look again"""
        with _HLK:
            streams = list(_SESSION_STREAMS.get(session, ()))
        for stream in streams:
            self.look_again(stream)

    def on_nodes(self, nodes):
        self.post(lambda: self.nodes_written(nodes))      # from the listener's thread: never blocks it

    def nodes_written(self, nodes):
        """nodes were written (None: any): every session stream whose open node is one of them looks again (its kind, a
        field a `when` reads, a fact, or the caller's right to change it may have changed)"""
        with _HLK:
            streams = [stream for group in _SESSION_STREAMS.values() for stream in group]
        for stream in streams:
            if stream.open_node is None:
                continue
            if nodes is None or stream.open_node in nodes:
                self.look_again(stream)

    def look_again(self, stream):
        """work out, on a builder thread, which tools fit the stream's session now; tell its client when that changed"""
        if stream.gone:
            return
        entry = _ENTRIES.get(stream.key)
        if entry is None:
            return

        def job():
            S.AGENT.bound = entry.key[2]
            try:
                fitting, open_node = fitting_now(entry.me, entry.coll, stream.session)
            except S.Fail:
                return                               # a refusal (a session gone, 404): nothing to tell this stream
            self.post(lambda: self.told(stream, fitting, open_node))

        with self.jcv:
            self.jobs.append(job)
            self.jcv.notify()

    def told(self, stream, fitting, open_node):
        stream.open_node = open_node
        if fitting != stream.fitting:
            stream.fitting = fitting
            self.send(stream, SSE_EVENT)

    # ---- keys: one rebuild per key, when its list may have moved
    def on_tools(h):
        h.post(h.check)                                      # from the listener's thread: never blocks it

    def check(h):
        now = time.monotonic()
        for k in list(_ENTRIES.values()):
            if not k.streams and not k.busy and now - k.built > SSE_MAX_S:   # an opener that never joined: its key is let go
                with _HLK:
                    if _ENTRIES.get(k.key) is k and not k.streams: del _ENTRIES[k.key]
                continue
            h.plan(k)

    def tick(h):                                             # the one process-wide timer: catches the listener going down or a missed callback
        h.check(); h.at(time.monotonic() + SSE_POLL_S, h.tick)

    def due(h, k, L, now):
        if k.h is None: return now
        if L.up and k.seen != L.tools_ver: return max(now, k.built + SSE_GAP_S)
        return k.exp if L.up else min(k.exp, k.built + SSE_POLL_S)

    def plan(h, k):
        if k.busy or not k.streams: return
        L = _listener(); now = time.monotonic(); t = h.due(k, L, now)
        if t <= now: return h.start(k)
        if k.due is None or t < k.due - 1e-6 or k.due <= now:
            k.due = t; h.at(t, lambda: h.fire(k))

    def fire(h, k):
        k.due = None
        if _ENTRIES.get(k.key) is k: h.plan(k)

    def start(h, k):
        k.busy = True
        def job():
            S.AGENT.bound = k.key[2]                          # what tx() passes to the core for this key (a task token's bound)
            try: r = _build(None, k.me, k.coll)
            except Exception: r = None; traceback.print_exc()
            h.post(lambda: h.built(k, r))
        with h.jcv: h.jobs.append(job); h.jcv.notify()

    def built(h, k, r):
        k.busy = False
        if r is None: k.built = time.monotonic(); k.exp = k.built + SSE_POLL_S; return h.plan(k)
        lst, seen, at, exp = r
        h.take(k, _hash(lst), seen, at, exp)
        h.plan(k)

    def take(h, k, nh, seen, at, exp):
        if k.built and at < k.built: return                  # an older build than the one it has
        k.seen, k.built, k.exp = seen, at, exp
        if nh != k.h:
            if k.h is not None: SSE_COUNTS["changed"] += 1
            k.h = nh
            for st in list(k.streams):                       # the fan-out: only streams whose client saw another list
                if st.session is not None:               # a session stream: told only if what fits it changed
                    st.h = nh
                    h.look_again(st)
                elif st.h != nh: st.h = nh; h.send(st, SSE_EVENT)


_HUB: list = []
_HUBLK = threading.Lock()
_SESSION_STREAMS: dict = {}         # session id -> its held streams (owned like _ENTRIES; _HLK guards it)


def fitting_now(me, coll, session):
    """(hash of the tools that fit the session's open node now, the open node's id): what a session stream compares"""
    fitting = toolsession.only_fitting(me, tools_list_kept(me, coll), session)
    return _hash(fitting), toolsession.open_node_id(me, session)


def session_changed(session):
    """a call in this process put another node open in this session: the session's streams here are told if what fits
    changed. A stream held by another process learns it when its caller's list is next rebuilt (at most
    SSE_REFRESH_S)."""
    if session is None:
        return
    for one in _HUB:                                         # none yet: no stream to tell
        one.post(lambda one=one: one.session_changed(session))


def _hub():
    with _HUBLK:
        if not _HUB: _HUB.append(_Hub())
        hb = _HUB[0]
        if not hb.subbed:
            L = _listener(); L.subscribe_tools(hb.on_tools)
            if hasattr(L, "subscribe_nodes"):
                L.subscribe_nodes(hb.on_nodes)               # a write to a node open in a session (session streams)
            hb.subbed = True
    return hb


_TL, _TLK = {}, threading.Lock()  # type: ignore[var-annotated]   # caller key -> (listener tools_ver, monotonic expiry, list): tools/list answers, kept per version


def tools_written():
    """a write in this process committed a node or link: no kept tools/list answer of this process is served again"""
    with _TLK: _TL.clear(); _TLGEN[0] += 1


_TLGEN = [0]


def tools_list_kept(me, coll=None):
    """tools/list (corefast.2): a caller key's list is kept while the change listener's tool counter stays put, as initialize's
    instructions are, and expires like a stream's shared list (SSE_REFRESH_S, or a gone tool's `until`);
    a write this process commits drops every kept answer (tools_written). Before, every tools/list (every MCP connect, and every session
    re-reading it) ran the tool-list query again. With the listener down: built every time, as before."""
    L = S.listen.L; k = _key(me, coll); now = time.monotonic()
    if L is not None and L.up:
        with _TLK: hit = _TL.get(k)
        if hit and hit[0] == L.tools_ver and now < hit[1]: return hit[2]
    gen = _TLGEN[0]
    lst, seen, _, exp = _build(None, me, coll)       # reads the listener's counter before the list
    if L is not None and L.up and seen == L.tools_ver:
        with _TLK:
            if gen == _TLGEN[0]:                     # no write of this process committed while it was built
                if len(_TL) > 10000: _TL.clear()
                _TL[k] = (seen, exp, lst)
    return lst


def sse(h, me, coll=None, session=None):
    """open one stream: a fresh starting list (built no longer than SSE_POLL_S ago at the listener's current counter; independent review
    27 Nov: a stale start could hide a later change from it for good), the headers and ": open", then the socket goes to the hub and
    this thread returns"""
    hb = _hub(); key = _key(me, coll); L = _listener(); now = time.monotonic(); mine = None
    with _HLK:
        k = _ENTRIES.get(key); fl = _OPENING.get(key)
        if k is not None and k.h is not None and not k.busy and now - k.built <= SSE_POLL_S and (not L.up or k.seen == L.tools_ver):
            base, fresh = k.h, None
        elif fl is None:
            mine = fl = _OPENING[key] = [threading.Event(), None]   # this opener builds; the key's other openers wait for it
    if mine is not None:
        try:
            lst, seen, at, exp = _build(None, me, coll); fl[1] = (_hash(lst), (seen, at, exp))
        finally:
            with _HLK:
                _OPENING.pop(key, None)
                if fl[1] is not None and key not in _ENTRIES:   # a new key starts from this build at once, so openers after it reuse it
                    kk = _ENTRIES[key] = _Key(key, me, coll); kk.h = fl[1][0]; kk.seen, kk.built, kk.exp = fl[1][1]
            fl[0].set()
    if fl is not None:
        fl[0].wait(30)
        if fl[1] is None:                                    # the shared build failed: build alone
            lst, seen, at, exp = _build(None, me, coll); fl = [None, (_hash(lst), (seen, at, exp))]
        base, fresh = fl[1]
    h.send_response(200)
    h.send_header("Content-Type", "text/event-stream"); h.send_header("Cache-Control", "no-store"); h.send_header("X-Content-Type-Options", "nosniff")
    h.end_headers(); h.close_connection = True
    try: h.wfile.write(b": open\n\n"); h.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError): return
    sock = getattr(h, "connection", None)
    if sock is not None:
        sock.setblocking(False); DETACHED.add(sock)
    fitting, open_node = fitting_now(me, coll, session) if session is not None else (None, None)
    st = _Stream(sock, None if sock is not None else h.wfile, key, base, session, open_node, fitting)
    def opened():
        if fresh is not None:                                # the fresh list becomes the key's (when no newer one is there), then the stream joins
            with _HLK:
                kk = _ENTRIES.get(key)
                if kk is None: kk = _ENTRIES[key] = _Key(key, me, coll)
            if not kk.busy: hb.take(kk, base, *fresh)
        hb.add(st, me, coll)
    hb.post(opened)


def handle(me, msg, coll=None, session=None):
    """one JSON-RPC message -> its answer (None for a notification)"""
    mid, m, p = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None: return None                                        # notifications/initialized and any other notification
    ok = lambda r: {"jsonrpc": "2.0", "id": mid, "result": r}
    if m == "initialize":
        return ok({"protocolVersion": PROTOCOL, "capabilities": {"tools": {"listChanged": True}},
                   "serverInfo": {"name": "brain-api", "version": S.VERSION}, "instructions": instructions(me)})
    if m == "ping": return ok({})
    if m == "tools/list":                                              # the tools that fit what is open in the session
        return ok(toolsession.only_fitting(me, tools_list_kept(me, coll), session))
    if m == "tools/call":
        S.AGENT.tool = obs_tool_name(p.get("name"))                    # obs's line for this request names the tool (per-tool counts)
        t0, name = time.monotonic(), p.get("name")
        counted = name                                                 # counted under the tool it ran, as a direct call is;
        if name == "call_tool" and isinstance(p.get("arguments"), dict) and isinstance(p["arguments"].get("name"), str):
            counted = p["arguments"]["name"]                           # the call goes in whole: unwrap swaps name and args and refuses a core call
        try: r = ok(result(call_tool(me, name, p.get("arguments"), coll, session))); err = False
        except S.Fail as f: r = ok(result(dict({"status": f.status, "error": f.msg}, **f.extra), True)); err = True   # the core's answer, unchanged
        if isinstance(counted, str) and len(counted) <= 100: count_call(me, counted, (time.monotonic() - t0) * 1000, err)
        return inbox.attach(me, getattr(S.AGENT, "roles", ()), r)   # step 56: what Setups declare as due for the caller
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found: %s" % m}}
