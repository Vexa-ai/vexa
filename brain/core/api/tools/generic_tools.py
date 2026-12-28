"""The tools every brain has: read, find, walk and batch."""

import base64
import json

from core.api.records import apply
from core.api.records import batch
from core.api.limits import budget
from core.api.records import bytes as records_bytes
from core.api.records import find
from core.api.records import keys
from core.api.records import nodes
from core.api.records import nodes as earlier_texts
from core.api.records import whoami
from core.api.records import search
from core.api.records import tally
from core.api.records import used
from core.api.request import errors
from core.api.request import transaction
from core.api.tools import needs_above
from core.api.tools import call
from core.api.tools import reads

ID = {"type": "string", "description": "a node id (uuid)"}
OPS_SCHEMA = {"type": "array", "minItems": 1, "items": {"type": "object", "properties": {"op": {"enum": ["install", "node", "edit", "link", "unlink", "fact", "alias", "end", "unend"]}}, "required": ["op"]}}



def one_id(me, a):
    """get_node's node: its id, or the id its key names (keys.key_ids: of or space say whose key)"""
    if ("id" in a) == ("key" in a): raise errors.Fail(400, "id or key, one of them")
    if "key" not in a and ("of" in a or "space" in a): raise errors.Fail(400, "of and space say whose key: they go with key")
    return transaction.U(a["id"]) if "id" in a else keys.key_ids(me, [a["key"]], a.get("of"), a.get("space"))[0]


def tool_bytes():
    """the tool door's default max_bytes: the setting tool_get_bytes, below the largest result a tool client takes"""
    return {"max_bytes": [str(budget.limit("tool_get_bytes"))]}


GENERIC = {
    "whoami": ("Who the caller is: own node, groups, own space; ended=1 adds ended nodes, each marked.", {"ended": {"type": "integer"}}, [],
               lambda me, a: whoami.whoami(me, {k: [str(v)] for k, v in a.items()})),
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
                 lambda me, a: earlier_texts.get_revision(me, one_id(me, a), a["rev"], dict(tool_bytes(), **reads.as_query(a, ("id", "key", "of", "space", "rev"))))
                 if "rev" in a else used.opened(me, nodes.get_node(me, one_id(me, a), dict(tool_bytes(), **reads.as_query(a, ("id", "key", "of", "space")))))),
    "get_nodes": ("Several nodes in one call: ids (comma-separated, or a list) or keys (with of or space, as get_node), at most 50, each with "
                  "get_node's include, fields, facts and links inputs; max_bytes counts the whole answer (default tool_get_bytes). A node "
                  "that comes back cut stops the call: what was not read is in unread, in the order given; hidden or absent in missing. Two keys "
                  "that name one node each get their own entry, carrying its key.",
                  {"ids": {"type": ["string", "array"]}, "keys": {"type": "array", "items": {"type": "string"}}, "of": {"type": "string"},
                   "space": {"type": "string"}, "include": {"type": "string"}, "fields": {"type": "string"}, "max_bytes": {"type": "integer"},
                   "facts_limit": {"type": "integer"}, "fact_kinds": {"type": "string"}, "links_limit": {"type": "integer"},
                   "link_kind": {"type": ["string", "integer"]}}, [],
                  lambda me, a: nodes.get_nodes(me, dict(tool_bytes(), key=[str(k) for k in a.get("keys") or []],
                                                     **reads.as_query(dict(a, ids=id_text(a["ids"])) if isinstance(a.get("ids"), list) else a, ("keys",))))),
    "batch": ("Several writes, all or none. ops: [{op: node|edit|link|unlink|fact, ...}]; \"as\": \"$x\" names a new node. An edit "
              "takes body (the whole body) or set/unset (only those fields); a link kind is a number or a name, as brain_link takes it.",
              {"ops": OPS_SCHEMA}, ["ops"], lambda me, a: {"results": batch.write(me, a["ops"])}),
    "apply": ("The operator's server-side apply of one manager's desired record set. The manager is the name its Setup is landed under "
              "on «all», and owns the records filed in that landed Setup and those at the keys its `owns` lists (under the operator that "
              "landed it). setup: {key, body} (a Setup named the manager, its body's owns: the keys it will own); desired: "
              "[{key, space?, body, links?: [{kind, dst | dst_key, dst_space?}], grants?: [{kind: see|change, holder | holder_key, "
              "holder_space?}]}]. In one transaction the owned and desired records are diffed (create, edit, unend, retire = end), missing "
              "links and grants added, the Setup landed. A key another manager owns (filed or listed), one two managers own, or a "
              "record no manager owns refuses the whole apply (409 apply_conflict, by key and holder), but a record in no Setup that the "
              "operator wrote in every revision, whose body names the manager as its package (or, with no package field, that the "
              "operator filed only in an older Setup named the manager, or an automation's own Identity the manager's Automation runs as, or a "
              "Collection at a key under the folder of the manager's landed Setup, when that Setup has no `owns`) and whose kind is the desired kind, which is taken into the "
              "manager in the same apply (facts.adopted, with by: package, setup, automation or key). dry_run: answers {plan_sha256, base, ops, facts}, keeps "
              "nothing; expect: that hash writes that diff, else 409 apply_stale. Facts are reported, not decided: ops per kind, "
              "misfits, dropped fields still filled, frozen kinds, declarations, retired records others touched, access (grants, members, "
              "filings, links outside the set, unknown, setup_changed_by). commit_if_only: [key names] writes in this one call only when "
              "every key the answer carries is named (a fact, access.<fact>, op:<kind>, kind_changed, rev_differs against revs {key: rev}; "
              "the closed list: contracts api.v1 apply.keys.json); else it keeps nothing and answers as dry_run, with stopped.",
              {"manager": {"type": "string"}, "setup": {"type": "object"}, "desired": {"type": "array"},
               "expect": {"type": "string"}, "commit_if_only": {"type": "array"}, "revs": {"type": "object"}},
              ["manager", "setup", "desired"], lambda me, a: apply.run(me, a)),
    "get_bytes": ("The node's stored bytes (from its body; no file store yet). encoding: text (default) or base64.",
                  {"id": ID, "encoding": {"enum": ["text", "base64"]}}, ["id"],
                  lambda me, a: (lambda ct, b, csp=None: {"content_type": ct, "encoding": a.get("encoding", "text"),
                                 "content": base64.b64encode(b).decode() if a.get("encoding") == "base64" else b.decode(errors="replace")})(*records_bytes.get_bytes(me, transaction.U(a["id"])))),
    "find": ("Nodes by kind, words (q) and where (a condition on record fields: {all|any: [{path: record.<field>, op, value}]}; "
             "record.facts.<kind>.at is when that kind of fact was last written on the record, record.facts.<kind>.<field> that fact's field; ops eq ne lt "
             "le gt ge in contains starts_with exists missing past future past_within future_within), in a collection (in; at: whose, the id of a group, when "
             "the caller works in several that each keep their own of it: 409 which_place names them) or held by a "
             "group (held_by, held: see|change), newest first; order: seq | at | record.<field> (a field the kind's Type lists in "
             "list_orders); desc false for oldest first; a cursor continues. max_bytes counts the answer (default tool_get_bytes; left_out "
             "names a cut). A result's body is its first body_bytes bytes (no body_bytes: its first 200 characters; at most get_bytes; fields: only those top-level fields "
             "of a JSON object body); a body cut there carries left_out on its result, and get_nodes reads the rest. owned_by on each result with a kind: the id "
             "of the Type that owns the kind, core for the core's own kinds, or null when no Type owns it (stale: substrate).",
             {"kind": {"type": "string"}, "q": {"type": "string"}, "where": {"type": "object"}, "in": {"type": "string"}, "at": {"type": "string"}, "held_by": {"type": "string"},
              "held": {"enum": ["see", "change"]}, "order": {"type": "string"}, "desc": {"type": "boolean"}, "lim": {"type": "integer"},
              "cursor": {"type": "string"}, "max_bytes": {"type": "integer"}, "body_bytes": {"type": "integer"},
              "fields": {"type": "array", "items": {"type": "string"}}, "ended": {"type": "boolean"}}, [],
             lambda me, a: find.find(me, dict(tool_bytes(), **{k: [json.dumps(v) if k == "where" else ("0" if v is False else "1") if isinstance(v, bool)
                                                                     else str(v)] if not isinstance(v, list) else [str(x) for x in v] for k, v in a.items()}))),
    "walk": ("From a node, follow links of a kind up to depth steps (depth-first, path order, only through nodes the caller may see). A cursor continues.",
             {"node": ID, "kind": {"type": ["string", "integer"]}, "dir": {"enum": ["out", "in"]}, "depth": {"type": "integer"}, "lim": {"type": "integer"},
              "cap": {"type": "integer"}, "cursor": {"type": "string"}, "ended": {"type": "integer"}}, ["node", "kind"], lambda me, a: search.walk(me, {k: [str(v)] for k, v in a.items()})),
    "sum": ("The sum of a numeric field over a node's linked members, counting only members a named group linked, created and last wrote (and you may see). dir: out (default) or in; of: only members of that kind.",
            {"node": {"type": "string"}, "kind": {"type": ["string", "integer"]}, "field": {"type": "string"}, "group": {"type": "string"}, "dir": {"enum": ["out", "in"]},
             "of": {"type": "string"}}, ["node", "kind", "field", "group"], lambda me, a: tally.sum_(me, {k: [str(v)] for k, v in a.items()})),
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
              lambda me, a: tally.tally(me, {k: v if k == "group_by" and isinstance(v, list) else [json.dumps(v) if k in ("where", "split", "count_where") else str(v)]
                                               for k, v in a.items()})),
}
# call_tool: a declared tool by its name, for a client whose tool list was read before that tool was declared or landed (its list
# is stale). call.call_tool unwraps it before anything else, so the named tool runs exactly as its own tools/call would: the
# same lookup (declared, as the caller), checks, step limits, write checks, request_id, dry_run and log line. No new right: a tool the
# caller is not offered is 404 as it is directly, and a core call is refused (it is called by its own name).
GENERIC["call_tool"] = ("Run a declared tool by name, as if it were called directly: name, and args (its inputs, with request_id "
                        "and dry_run where it has them). For a tool declared after your tool list was read.",
                        {"name": {"type": "string"}, "args": {"type": "object"}}, ["name"],
                        lambda me, a: call.unwrap_refused(a))
# /mcp offers only what the package installer calls; every other call stays on REST, and a package may declare
# its own tools over them. batch keeps every op, so writes stay possible.
MCP_OFFER = ("whoami", "get_node", "get_nodes", "find", "walk", "batch", "apply", "call_tool")
ALL_CALLS = GENERIC                                # the calls above: /mcp offers MCP_OFFER; a declared read tool's steps run TOOL_READS
GENERIC = {k: GENERIC[k] for k in MCP_OFFER}


def id_text(ids):
    """a list of ids as the read door's comma-separated text"""
    return ",".join(map(str, ids))


def read_get_nodes(me, args):
    """get_nodes: ids (a list, or comma-separated text) or keys, with of or space as get_node's"""
    args = dict(args)
    if isinstance(args.get("ids"), list):
        args["ids"] = id_text(args["ids"])
    return ALL_CALLS["get_nodes"][3](me, args)


# a declared read tool's steps run the same functions the core's calls run, with the caller's own rights
TOOL_READS = {"get": ALL_CALLS["get_node"][3], "get_many": read_get_nodes, "find": ALL_CALLS["find"][3],
              "sum": ALL_CALLS["sum"][3], "tally": ALL_CALLS["tally"][3], "get_bytes": ALL_CALLS["get_bytes"][3], "size": tool_bytes, "ids": id_text}
WRITE_ARGS = {"request_id": {"type": "string", "pattern": "^[A-Za-z0-9._:-]{8,120}$"}, "dry_run": {"type": "boolean"}}   # on every tool that writes
ALSO_WRITE = ("apply",)   # tools that write with no door of their own in V1 (write_args)


def schema(props, req): return {"type": "object", "properties": props, "required": req, "additionalProperties": False}


def with_write_args(sch):
    """a declared tool's input schema as listed when the tool writes: with request_id and dry_run"""
    return dict(sch, properties=dict(sch.get("properties") or {}, **WRITE_ARGS)) if isinstance(sch, dict) else sch


def write_args(n):
    """which of request_id and dry_run a GENERIC tool is listed with: both for ALSO_WRITE; else those
    its door in V1 (the tool's name, - for _, any method but GET) has in its body; none for a tool that reads"""
    if n in ALSO_WRITE: return WRITE_ARGS
    d = [d for d in needs_above.routes.V1 if d.name == n.replace("_", "-") and set(d.methods) != {"GET"}]
    return {k: v for k, v in WRITE_ARGS.items() if d and k + "?" in d[0].body}
