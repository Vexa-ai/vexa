"""What each operation of a batch does: node, edit, link, unlink, fact, end and unend."""

import json
import psycopg
import re

from core.api.language import check
from core.api.language import computed_fields
from core.api.language import ops as core
from core.api.records import keys
from core.api.records import kinds
from core.api.records import nodes
from core.api.records import patch
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction

class Existing(Exception):
    """a keyed create found the caller's node already there: the write (one call or a whole batch) applies nothing"""
    def __init__(s, ans, learn=None): s.ans = ans; s.learn = learn   # learn: (key, space) to keep once the batch is rolled back


OWN_ID = "a node's id is minted by the core, or derived from your own key, or is your own id"


def refused_body(c, nid, body, into=None):
    """the checker the worker runs answers at write too: a Mapping always, an Automation once it is filed in the operator's
    worker:automations (into: the collection a link is filing it in); None, or the checker's reason"""
    try: b = json.loads(body)
    except (TypeError, ValueError): return None
    if not isinstance(b, dict) or b.get("kind") not in ("Mapping", "Automation"): return None
    if b["kind"] == "Mapping": return check.check_mapping(b) or core.typecheck_body(b)
    op = c.execute("SELECT core_operator()").fetchone()[0]
    filed = keys.key_id(str(op), "worker:automations") if op else None
    if filed is None or not (into == filed or c.execute("SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = 5",
                                                        (nid, filed)).fetchone()): return None
    return check.check_automation(b) or core.typecheck_body(b)  # types are checked on a new write only, never on a stored body


def op_node(c, a, refs):
    """Only the caller's own id may be named; any other node gets a minted id, or the id derived from the caller and a key. Any other
    explicit id is refused the same way whether or not it exists.
    A field the node op does not read (OP_FIELDS) is refused (400) before anything is read or written, so nothing a caller sends is
    silently dropped: a create carrying {"in": <collection>} would otherwise be written and filed nowhere. Filing goes by a link op
    (kind in) in the same batch, judged by link_rights and answered 404 when the caller may not see the collection, as any link."""
    b = nodes.body_text(a.get("body")); me = c.execute("SELECT core_caller()").fetchone()[0]
    if a.get("space") is not None and (a.get("key") is None or a.get("id") is not None): raise errors.Fail(400, "space goes with a key, never alone or with an id")
    if a.get("id") is not None:
        if transaction.U(a["id"]) != str(me): raise errors.Fail(403, OWN_ID, reason="not_allowed")
        nid = c.execute("SELECT core_node_self(%s)", (b,)).fetchone()[0]; out = {"id": str(nid), "rev": 1}
    elif a.get("key") is not None:
        if not isinstance(a["key"], str): raise errors.Fail(400, "key is text")
        if a.get("space") is not None:  # a node in a group's key space, made only by a member
            nid, created = c.execute("SELECT id, created FROM core_node_space_key(%s, %s, %s)", (transaction.R(refs, a["space"], "space"), a["key"], b)).fetchone()
        else:
            nid, created = c.execute("SELECT id, created FROM core_node_key(%s, %s)", (a["key"], b)).fetchone()
        if not created and a.get("space") is None and a["key"] in (getattr(context.AGENT, "repress", None) or ()) \
                and str(nid) == keys.key_id(str(me), a["key"]):  # a declared tool's re-press (tools/call.py run_writes, existing: "unend");
            # AGENT.repress is its one thread-state side path: set by run_writes for one write only, empty everywhere else
            f = c.execute("SELECT core_unend(%s, 'person')", (nid,)).fetchone()[0]   # the caller's own node at its own key, not an
            rv = c.execute("SELECT rev FROM node WHERE id = %s", (nid,)).fetchone()     # alias: back if ended, body as it is
            out = {"id": str(nid), "rev": rv[0] if rv else None, "existing": True, "unend": f}
            refs.setdefault(REPRESSED, set()).add(str(nid))   # for op_link: this call's re-pressed nodes, whose live links it finds
        elif not created:   # a repeat: the same shape as a first create plus existing; the whole write is rolled back, nothing half-applied
            rv = c.execute("SELECT rev FROM node WHERE id = %s", (nid,)).fetchone()
            raise Existing({"id": str(nid), "rev": rv[0] if rv else None, "existing": True},
                           learn=(a["key"], transaction.R(refs, a["space"], "space") if a.get("space") is not None else None))
        else:
            out = {"id": str(nid), "rev": 1}
    else:
        nid = c.execute("SELECT core_node_new(%s)", (b,)).fetchone()[0]; out = {"id": str(nid), "rev": 1}
    why = refused_body(c, nid, b) if not out.get("existing") else None   # a re-press writes no body
    if why: raise errors.Fail(409, "the worker's checker refuses this body: %s" % why, reason="refused")
    if a.get("as"): refs[a["as"]] = str(nid)
    return out, [str(nid)]


def op_alias(c, a, refs):
    """key (in space, else the caller's own) names node from here on: core_key_alias decides who may"""
    if not isinstance(a.get("key"), str): raise errors.Fail(400, "key is text")
    sp = transaction.R(refs, a["space"], "space") if a.get("space") is not None else None
    nid = transaction.R(refs, a["node"], "node")
    c.execute("SELECT core_key_alias(%s, %s, %s)", (sp, a["key"], nid))
    return {"alias": a["key"], "node": nid}, [nid]


def op_edit(c, a, refs):
    """an edit at the revision read: body (the whole new body), or set/unset (a merge: only those top-level fields change, every
    other field keeps its bytes and its place; records/patch.py). Either way the same UPDATE, so every rule the database holds on a
    node (node_edit: the right to change and the revision; core_kind_node: the type's fields) judges the new body, and node_rev keeps the
    whole previous body."""
    nid = transaction.R(refs, a.get("id"))
    if not isinstance(a.get("rev"), int):
        raise errors.Fail(400, "an edit of %s names the revision it read: rev (the rev get_node answered for it)" % str(a.get("id"))[:100])
    if "set" in a or "unset" in a or "patch" in a:
        if a.get("body") is not None: raise errors.Fail(400, "an edit sends body (the whole new body) or patch/set/unset, not both")
        if computed_fields.carries(a): a = computed_fields.resolved(a, patch.read_at(c, nid, a)[0], errors._refuse)   # a tool's computed values, at a["rev"]
        body = patch.patched(c, nid, a)
    else: body = nodes.body_text(a.get("body"))
    why = refused_body(c, nid, body)
    if why: raise errors.Fail(409, "the worker's checker refuses this body: %s" % why, reason="refused")
    r = c.execute("UPDATE node SET body = %s, rev = %s WHERE id = %s", (body, a["rev"] + 1, nid)).rowcount
    if r == 0: raise errors.Fail(0, "no row", id=nid)          # resolved by the caller: 403 if seen, else 404
    return {"id": nid, "rev": a["rev"] + 1}, [nid]


REPRESSED = object()  # the key of the nodes a re-press in this write() resolved to an existing node (op_node); like BEGUN, this
                      # write()'s own and not a JSON name. op_link counts such a node's live link already there as found.
BEGUN = object()     # refs[BEGUN] is True once this batch called core_install_begin(); refs is one write()'s own dict and
                     # no JSON name equals this key, so the mark cannot come from a body, outlive its batch or reach another request


def op_begin(c, a, refs):
    """this op, a batch's first op only, by a member of the operator's group only. The mark is refs[BEGUN], this write()'s own: it never
    reaches another batch. core_install_begin() checks the member (42501) and also marks this transaction for the database's own
    admission. Then a landing on "all" in the same batch is
    allowed (op_link); link_rights still checks the member."""
    if set(a) != {"op"}: raise errors.Fail(400, "this op has no fields")
    if BEGUN in refs: raise errors.Fail(400, "a batch's first op only, once")
    if getattr(context.LOCAL, "cause", None): raise errors.Fail(403, "not from an automation's step", reason="not_allowed")
    refs[BEGUN] = False  # seen: a second one in this batch is refused
    c.execute("SELECT core_install_begin()")  # refuses a non-member (42501) and keeps its own mark too
    refs[BEGUN] = True
    return {"installing": True}, []


def _own_box(c, a, refs, d):
    """the collection a record is filed in: d itself, or of one that every place keeps for itself the caller's own (packages/places.sql).
    Who names a place means that place's own: a collection that all its readers share is then refused, not filed in"""
    transaction.work_at(c, transaction.R(refs, a["at"], "at") if a.get("at") is not None else None)
    box = str(c.execute("SELECT core_box(%s)", (d,)).fetchone()[0])
    if a.get("at") is not None and box == d: raise errors.Fail(409, "no place keeps its own of this collection: name none", reason="refused")
    return box


def _link_goes(k, s, a, refs):
    """what a link may not be, whoever adds it: a landing on «all» outside a batch that op_begin began, a place where it means nothing"""
    if k != 5 and a.get("at") is not None: raise errors.Fail(400, "a place goes with a link of kind in alone")
    if k == 110 and s == transaction.ALL and refs.get(BEGUN) is not True:
        raise errors.Fail(403, "a landing on «all» is made only in a batch whose first op is install", reason="not_allowed")


def op_link(c, a, refs):
    s, d = transaction.R(refs, a.get("src"), "src"), transaction.R(refs, a.get("dst"), "dst")
    k = kinds.kind_of(a.get("kind")); until = a.get("until")
    via = transaction.R(refs, a["via"], "via") if a.get("via") is not None else None   # the Grant a see link is given through
    if via is not None and k != 2: raise errors.Fail(400, "via goes with a see link only")
    _link_goes(k, s, a, refs)
    if until is not None and not isinstance(until, str): raise errors.Fail(400, "until is an ISO 8601 time as a string")
    if isinstance(until, str) and "\x00" in until: raise errors.Fail(400, "a NUL character is not allowed")
    if k in (2, 3) and c.execute("UPDATE link SET until = %s WHERE src = %s AND dst = %s AND kind = %s AND until IS NOT NULL AND until <= now() "
                                 "RETURNING 1", (until, s, d, k)).fetchone():
        return {"src": s, "dst": d, "kind": kinds.KIND_NAMES.get(k, k)}, [d]      # an expired grant is renewed, not "already exists"
    if k == 1 and a.get("until") is None and not c.execute("SELECT core_may_change(%s)", (s,)).fetchone()[0]:
        # joining a person who consented (a consent fact on their own node) goes through core_member_add, which decides
        c.execute("SELECT core_member_add(%s, %s)", (s, d))
    else:
        if k == 5:
            d = _own_box(c, a, refs, d)
            why = refused_body(c, s, (c.execute("SELECT body FROM node WHERE id = %s", (s,)).fetchone() or [None])[0], into=d)
            if why: raise errors.Fail(409, "the worker's checker refuses this body: %s" % why, reason="refused")
        # A link already there is found, not 409, so one existing link does not fail a whole batch or a declared tool's link to a record it
        # already linked. The INSERT still runs first, in a savepoint, so link_rights and the wall judge it (refused stays refused); only
        # its unique violation on exactly this (src, kind, dst), with that link live (no until or until ahead, its dst not ended) and
        # readable by the caller, counts as found: the answer carries existing: true and nothing is written. No link is revived here: an
        # in or member link has no end of its own, so a removed one is gone and is inserted as any link is; an expired grant was renewed
        # above; a link to an ended dst is 409.
        try:
            with c.transaction(): c.execute("INSERT INTO link (src, dst, kind, until, via) VALUES (%s, %s, %s, %s, %s)", (s, d, k, a.get("until"), via))
        except psycopg.errors.UniqueViolation:
            if not c.execute("SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = %s AND (until IS NULL OR until > now()) "
                             "AND core_ended_at(dst) IS NULL", (s, d, k)).fetchone(): raise
            if k == 3: c.execute("SELECT core_release_right_hand(%s, %s)", (s, d))   # given by hand now: no release takes it back
            return {"src": s, "dst": d, "kind": kinds.KIND_NAMES.get(k, k), "existing": True}, [d] if k in (2, 3) else [s, d]
    return {"src": s, "dst": d, "kind": kinds.KIND_NAMES.get(k, k)}, [d] if k in (2, 3) else [s, d]


def op_unlink(c, a, refs):
    s, d = transaction.R(refs, a.get("src"), "src"), transaction.R(refs, a.get("dst"), "dst")
    k = kinds.kind_of(a.get("kind"))
    r = c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s", (s, d, k)).rowcount
    if r == 0: raise errors.Fail(404, "no such link the caller may end", src=s, dst=d, reason="not_found")
    return {"ended": True}, [s, d]


def op_fact(c, a, refs):
    n = transaction.R(refs, a.get("node"), "node")
    if not isinstance(a.get("body"), dict): raise errors.Fail(400, "a fact body is a JSON object")
    if not a.get("source") or not isinstance(a.get("source"), str): raise errors.Fail(400, "a fact carries its source, a string")
    # Visibility and the right to act are asked BEFORE the insert: the gate is a BEFORE INSERT trigger and runs ahead of the fact_add wall
    # (RLS WITH CHECK), so without this a stranger's usage fact would be refused by the gate (429), and that refusal would tell them the
    # account exists. The core's own functions answer; the API adds no rule (same check as the wall).
    # A worker record (source worker) is judged by core_worker_record alone: the worker's own identity, on a node it may change or on an
    # Automation filed in a live Setup; any other caller is refused there (42501 -> 404 or 403, as here).
    if a.get("source") != "worker":
        sc = c.execute("SELECT core_may_see(%s), core_may_change(%s)", (n, n)).fetchone()
        if not (sc[0] and sc[1]): raise errors.Fail(0, "refused", id=n)     # resolved by the caller through refused(): 404, 403, or grant_ended
    if "\x00" in a["source"]: raise errors.Fail(400, "a NUL character is not allowed")
    if a["source"] == "sign": raise errors.Fail(403, "source \"sign\" is written by the sign door only", reason="not_allowed")
    if context.AGENT.v == context.TASK_AGENT and re.sub(r"[\s_-]", "", a["source"].lower()).startswith("consent"):
        raise errors.Fail(403, "a task may not write a consent", reason="not_allowed")  # no lasting membership through the task's own node
    b = a["body"]
    if context.AGENT.v and (("meter" in b and ("limit" in b or not (isinstance(b.get("use"), int) and b["use"] > 0))) or b.get("kind") == "loop-cap"):
        raise errors.Fail(403, "a token minted for an agent (%s) may not write limits, releases or caps" % context.AGENT.v, reason="not_allowed")
    if a["source"] == "worker":
        r = c.execute("SELECT core_worker_record(%s, %s)", (n, json.dumps(a["body"]))).fetchone()
    else:
        r = c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s) RETURNING id", (n, json.dumps(a["body"]), a["source"])).fetchone()
    return {"node": n, "id": r[0] if r else None}, [n]   # a use of a limit is counted, not kept: it has no id


def op_end(c, a, refs):
    """the core writes the node's end fact (core_end); who may see or change it does not move. reason: one word, default
    person. A node already ended: nothing written, end null."""
    nid = transaction.R(refs, a.get("id"), "id"); why = a.get("reason", "person")
    if not isinstance(why, str): raise errors.Fail(400, "reason is one word")
    f = c.execute("SELECT core_end(%s, %s)", (nid, why)).fetchone()[0]       # 42501 -> 403/404 by db_fail, as for an edit
    return {"id": nid, "end": f}, [nid]


def op_unend(c, a, refs):
    """the core writes the node's undo fact (core_unend) for the end it carries; who may see or change it does not move.
    reason: one word, default person. A node not ended: nothing written, unend null."""
    nid = transaction.R(refs, a.get("id"), "id"); why = a.get("reason", "person")
    if not isinstance(why, str): raise errors.Fail(400, "reason is one word")
    f = c.execute("SELECT core_unend(%s, %s)", (nid, why)).fetchone()[0]     # 22023 -> 400, 42501 -> 403/404 by db_fail, as for op_end
    return {"id": nid, "unend": f}, [nid]


OPS = {"install": op_begin, "node": op_node, "edit": op_edit, "link": op_link, "unlink": op_unlink, "fact": op_fact, "alias": op_alias, "end": op_end, "unend": op_unend}
# the fields each write op reads (? = may be absent); sealed with the contract (shared/contracts/api.v1)
OP_FIELDS = {"node": ("body", "key?", "id?", "as?", "space?"), "edit": ("id", "rev", "body?", "set?", "unset?", "patch?"), "link": ("src", "dst", "kind", "until?", "at?", "via?"),
             "unlink": ("src", "dst", "kind"), "fact": ("node", "body", "source"), "alias": ("key", "node", "space?"),
             "end": ("id", "reason?"), "unend": ("id", "reason?"), "install": ()}   # op_begin


def unknown_fields(a):
    """every write op is refused (400) when it carries a field it does not read (OP_FIELDS), before anything is read or written: a
    misspelt `untill` would otherwise write a grant that never ends"""
    names = OP_FIELDS.get(a.get("op"))
    if names is None: return                                          # not a write op of this table: its own reader judges it
    extra = sorted(str(k) for k in a if k != "op" and k not in {f.rstrip("?") for f in names})
    if extra: raise errors.Fail(400, "a %s op takes %s only, not %s" % (a["op"], ", ".join(f.rstrip("?") for f in names) or "no field",
                                                                       ", ".join(extra[:5])), reason="unknown_field")


BODY_MAX = 8 << 20  # the most bytes of a /v1 or /mcp request body
