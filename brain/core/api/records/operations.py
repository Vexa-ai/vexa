"""What each operation of a batch does: node, edit, link, unlink, fact, end and unend."""

import json
import psycopg
import re

from core.api.language import check
from core.api.language import computed_fields
from core.api.language.ops import core
from core.api.records import keys
from core.api.records import kinds
from core.api.records import nodes
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction

# Operator content (templates, menus, settings, scripts) is served at its CURRENT revision when that revision's writer counts for the
# operator: a member of the operator's group, or a sealed automation's self-held identity (records/writers.py vouches). `vouched` in node
# answers means exactly that. POST /v1/vouch has no effect on serving.
HAS_VOUCH = False  # no code reads it
OWN_IDS = False  # the database has core_node_new (asked once per process until true)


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
    op = c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END").fetchone()[0]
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
    extra = sorted(str(k) for k in a if k != "op" and k not in NODE_FIELDS)
    if extra: raise errors.Fail(400, "a node op takes body, key, id, as and space only, not %s; file a record with a link op (kind in) "
                              "in the same batch" % ", ".join(extra[:5]), reason="unknown_field")
    b = nodes.body_text(a.get("body")); me = c.execute("SELECT core_caller()").fetchone()[0]
    if a.get("space") is not None and (a.get("key") is None or a.get("id") is not None): raise errors.Fail(400, "space goes with a key, never alone or with an id")
    global OWN_IDS
    if not OWN_IDS: OWN_IDS = c.execute("SELECT to_regprocedure('core_node_new(text)') IS NOT NULL").fetchone()[0]   # once true, stays
    if not OWN_IDS:  # a database without core_node_new
        nid = transaction.R(refs, a["id"]) if a.get("id") else c.execute("SELECT core_new_id()").fetchone()[0]
        c.execute("INSERT INTO node (id, body) VALUES (%s, %s)", (nid, b))
        if a.get("as"): refs[a["as"]] = str(nid)
        return {"id": str(nid), "rev": 1}, [str(nid)]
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
    other field keeps its bytes and its place; patched() below). Either way the same UPDATE, so every rule the database holds on a
    node (node_edit: the right to change and the revision; b2_node: the type's fields) judges the new body, and the record (node.edit)
    keeps the whole previous body."""
    nid = transaction.R(refs, a.get("id"))
    if not isinstance(a.get("rev"), int):
        raise errors.Fail(400, "an edit of %s names the revision it read: rev (the rev get_node answered for it)" % str(a.get("id"))[:100])
    if "set" in a or "unset" in a or "patch" in a:
        if a.get("body") is not None: raise errors.Fail(400, "an edit sends body (the whole new body) or patch/set/unset, not both")
        if computed_fields.carries(a): a = computed_fields.resolved(a, read_at(c, nid, a)[0], errors._refuse)   # a tool's computed values, at a["rev"]
        body = patched(c, nid, a)
    else: body = nodes.body_text(a.get("body"))
    why = refused_body(c, nid, body)
    if why: raise errors.Fail(409, "the worker's checker refuses this body: %s" % why, reason="refused")
    r = c.execute("UPDATE node SET body = %s, rev = %s WHERE id = %s", (body, a["rev"] + 1, nid)).rowcount
    if r == 0: raise errors.Fail(0, "no row", id=nid)          # resolved by the caller: 403 if seen, else 404
    return {"id": nid, "rev": a["rev"] + 1}, [nid]


# The byte styles a stored body may be in: the stored text is re-serialised in each until one gives back its bytes exactly; none ->
# refused, never re-formatted.
MERGE_STYLES = (
    (dict(ensure_ascii=True, separators=(",", ":")), ""), (dict(ensure_ascii=True), ""),
    (dict(ensure_ascii=False, separators=(",", ":")), ""), (dict(ensure_ascii=False), ""),
    (dict(ensure_ascii=True, indent=1), "\n"), (dict(ensure_ascii=False, indent=1), "\n"),
    (dict(ensure_ascii=True, indent=1), ""), (dict(ensure_ascii=False, indent=1), ""),
    (dict(ensure_ascii=False, indent=2), "\n"),
)
MERGE_FIELDS_MAX = 200


def _no_constant(x): raise ValueError("NaN or Infinity")


def patched(c, nid, a):
    """the new body text of a patch edit: the stored body with only the named paths changed, written back in its own byte style.
    patch: entries applied in order, {path, set}, {path, unset: true}, {path, old, new} (old occurs exactly once in the text at path),
    {path, is} (writes nothing: refused unless the value at path equals is exactly, any JSON type, so a tool's expect guards the
    whole field and not a substring of it) or {path, lines: [a, b], text} (lines a..b of the text at path, counted as
    brain_document_edit counts them); path is a non-empty list of keys and indexes, a key first, never kind. set {field: value} and
    unset [field] are entries at a top-level path, with their own refusals. Refused: a stale revision (409, before anything else is
    told), a stored body that is not a JSON object in a known style (409), a text entry that does not match (409), a path that is not in
    the body (409), a patch with no effect."""
    st, un = a.get("set"), a.get("unset")
    if st is not None and not isinstance(st, dict): raise errors.Fail(400, "set is an object {field: value}")
    if un is not None and not (isinstance(un, list) and all(isinstance(k, str) for k in un)): raise errors.Fail(400, "unset is a list of field names")
    st, un = st or {}, un or []
    names = list(st) + un
    if len(set(names)) != len(names): raise errors.Fail(400, "a field is named twice in set and unset")
    if any(not k or "\x00" in k for k in names): raise errors.Fail(400, "a field name is non-empty text with no NUL character")
    for v in st.values():
        try: json.dumps(v, allow_nan=False)
        except ValueError as exc: raise errors.Fail(400, "set holds NaN or Infinity, which is not JSON") from exc
    es = list(a.get("patch") or []) if isinstance(a.get("patch", []), list) else None
    if es is None: raise errors.Fail(400, "patch is a list of entries")
    es += [{"path": [k], "set": v} for k, v in st.items()] + [{"path": [k], "unset": True} for k in un]
    if not es: raise errors.Fail(400, "an edit names at least one entry in patch, set or unset")
    if len(es) > MERGE_FIELDS_MAX: raise errors.Fail(400, "an edit names at most %d entries" % MERGE_FIELDS_MAX)
    for e in es: entry_ok(e)
    tops = {e["path"][0] for e in es}
    if "kind" in tops: raise errors.Fail(400, "kind cannot be patched: a node's kind stays what it is")
    raw = read_at(c, nid, a)[0]
    try: body = json.loads(raw, parse_constant=_no_constant)
    except ValueError as exc: raise errors.Fail(409, "the stored body is not strict JSON: a merge cannot apply; send the whole body", reason="merge_refused") from exc
    if not isinstance(body, dict): raise errors.Fail(409, "the stored body is not a JSON object: a merge cannot apply; send the whole body", reason="merge_refused")
    style = next((s for s in MERGE_STYLES if json.dumps(body, **s[0]) + s[1] == raw), None)
    if style is None: raise errors.Fail(409, "the stored body's bytes match no known serialisation, so a merge cannot keep the other fields "
                                      "byte-identical; send the whole body", reason="merge_refused")
    for k in un:
        if k not in body: raise errors.Fail(400, "unset names %r, a field the body does not have" % k)
    new = json.loads(raw)                                        # key order kept; a new field goes last
    for e in es: apply_entry(new, e)
    out = json.dumps(new, **style[0]) + style[1]
    if out == raw: raise errors.Fail(400, "every named path already holds that value; nothing to change")
    back = json.loads(out)                                       # the allow-list, checked on the result itself
    if any(k not in tops and (k not in back or json.dumps(back[k], **style[0]) != json.dumps(body[k], **style[0])) for k in body) \
            or any(k not in body and k not in tops for k in back) or back.get("kind") != body.get("kind"):
        raise errors.Fail(500, "patch: a field outside the named paths changed")
    return out


def read_at(c, nid, a):
    """(body text, rev) of the node an edit is on, at the revision the edit names: 404/403 when the caller may not change it, 409
    stale_revision when its revision is not a["rev"]. The UPDATE after it is refused by the database too if the revision moves
    (its node_edit check), so what an edit computes from this text (language/computed_fields.py resolved) is of the revision it writes over."""
    got = c.execute("SELECT body, rev, core_may_change(id) FROM node WHERE id = %s", (nid,)).fetchone()
    if not got or not got[2]: raise errors.Fail(0, "no row", id=nid)   # not visible: 404; visible but not the caller's to change: 403
    if a["rev"] != got[1]:
        raise errors.stale(a["rev"], got[1])
    return got[0], got[1]


def entry_ok(e):
    """the shape of one patch entry (400 before the body is read)"""
    p = e.get("path") if isinstance(e, dict) else None
    if not (isinstance(p, list) and p and isinstance(p[0], str)
            and all((isinstance(k, str) and k and "\x00" not in k) or (type(k) is int and k >= 0) for k in p)):
        raise errors.Fail(400, "a patch entry names path: a non-empty list of keys and indexes, a key first")
    if set(e) - {"path"} not in ({"set"}, {"unset"}, {"old", "new"}, {"lines", "text"}, {"is"}):
        raise errors.Fail(400, "a patch entry is {path, set}, {path, unset}, {path, old, new}, {path, lines, text} or {path, is}")
    for f in ("set", "is"):
        if f not in e: continue
        try: json.dumps(e[f], allow_nan=False)
        except ValueError as exc: raise errors.Fail(400, "%s: NaN and Infinity are not JSON" % f) from exc
    if "unset" in e and e["unset"] is not True: raise errors.Fail(400, "unset is true")
    if "old" in e and not (isinstance(e["old"], str) and e["old"] and isinstance(e["new"], str)): raise errors.Fail(400, "old and new are text, old not empty")
    if "lines" in e and not (isinstance(e["lines"], list) and len(e["lines"]) == 2 and all(type(x) is int for x in e["lines"])
                             and isinstance(e["text"], str)): raise errors.Fail(400, "lines [a, b] and text")


def apply_entry(body, e):
    """one patch entry on the parsed body, in place; 409 when the body lacks what the entry names"""
    p, box = e["path"], body
    for k in p[:-1]:
        if (isinstance(box, dict) and isinstance(k, str) and k in box) or (isinstance(box, list) and type(k) is int and k < len(box)): box = box[k]
        else: raise errors.Fail(409, "path %s is not in the body" % json.dumps(p), reason="path_missing")
    k = p[-1]
    there = (isinstance(box, dict) and isinstance(k, str) and k in box) or (isinstance(box, list) and type(k) is int and k < len(box))
    if "set" in e and (there or (isinstance(box, dict) and isinstance(k, str))): box[k] = e["set"]; return
    if not there: raise errors.Fail(409, "path %s is not in the body" % json.dumps(p), reason="path_missing")
    if "unset" in e: del box[k]; return
    if "is" in e:                                       # exact equality, JSON types kept apart (1, 1.0 and true differ), checks only
        if json.dumps(box[k], sort_keys=True) != json.dumps(e["is"], sort_keys=True):
            raise errors.Fail(409, "the value at %s is not the one expected" % json.dumps(p), reason="value_mismatch")
        return
    t = box[k]
    if not isinstance(t, str): raise errors.Fail(409, "the value at %s is not text" % json.dumps(p), reason="text_mismatch")
    if "old" in e:
        n = t.count(e["old"])
        if n != 1: raise errors.Fail(409, "old occurs %d times at %s (exactly once is needed)" % (n, json.dumps(p)), reason="text_mismatch", count=n)
        box[k] = t.replace(e["old"], e["new"], 1); return
    L, (x, y), u = t.split("\n"), e["lines"], t + "\n"
    if not (1 <= x <= len(L) + 1 and x - 1 <= y <= len(L)): raise errors.Fail(409, "lines out of range (1..%d) at %s" % (len(L), json.dumps(p)), reason="text_mismatch")
    head, tail = sum(len(s) + 1 for s in L[:x - 1]), sum(len(s) + 1 for s in L[:y])      # where line x starts; where line y + 1 starts
    box[k] = u[:head] + e["text"] + ("\n" + u[tail:-1] if y < len(L) else "")         # the other lines keep their bytes


REPRESSED = object()  # the key of the nodes a re-press in this write() resolved to an existing node (op_node); like BEGUN, this
                      # write()'s own and not a JSON name. op_link counts such a node's live link already there as found.
BEGUN = object()     # refs[BEGUN] is True once this batch called core_install_begin(); refs is one write()'s own dict and
                     # no JSON name equals this key, so the mark cannot come from a body, outlive its batch or reach another request


def op_begin(c, a, refs):
    """this op, a batch's first op only, by a member of the operator's group only. The mark is refs[BEGUN], this write()'s own: it never
    reaches another batch. core_install_begin() checks the member (42501) and also marks this transaction for the database's own
    admission; on a database without it the check is core_is_operator(core_caller()). Then a landing on "all" in the same batch is
    allowed (op_link); link_rights still checks the member."""
    if set(a) != {"op"}: raise errors.Fail(400, "this op has no fields")
    if BEGUN in refs: raise errors.Fail(400, "a batch's first op only, once")
    if getattr(context.LOCAL, "cause", None): raise errors.Fail(403, "not from an automation's step", reason="not_allowed")
    refs[BEGUN] = False  # seen: a second one in this batch is refused
    if c.execute("SELECT to_regprocedure('public.core_install_begin()') IS NOT NULL").fetchone()[0]:
        c.execute("SELECT core_install_begin()")  # refuses a non-member (42501) and keeps its own mark too
    elif c.execute("SELECT core_is_operator(core_caller())").fetchone()[0] is not True:  # without it: a member, stepped up
        raise errors.Fail(403, "a member of the operator's group only", reason="not_allowed")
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
    k = kinds.kind_written(a.get("kind")); until = a.get("until")
    _link_goes(k, s, a, refs)
    if until is not None and not isinstance(until, str): raise errors.Fail(400, "until is an ISO 8601 time as a string")
    if isinstance(until, str) and "\x00" in until: raise errors.Fail(400, "a NUL character is not allowed")
    if k in (2, 3) and c.execute("UPDATE link SET until = %s WHERE src = %s AND dst = %s AND kind = %s AND until IS NOT NULL AND until <= now() "
                                 "RETURNING 1", (until, s, d, k)).fetchone():
        return {"src": s, "dst": d, "kind": kinds.KIND_NAMES.get(k, k)}, [d]      # an expired grant is renewed, not "already exists"
    if k == 1 and a.get("until") is None and not c.execute("SELECT core_may_change(%s)", (s,)).fetchone()[0]:
        # joining a person who consented (a consent fact on their own node) goes through core_member_add, which decides
        try: c.execute("SELECT core_member_add(%s, %s)", (s, d))
        except psycopg.errors.UndefinedFunction as exc: raise errors.Fail(403, "may not add this link", reason="not_allowed") from exc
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
            with c.transaction(): c.execute("INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, %s)", (s, d, k, a.get("until")))
        except psycopg.errors.UniqueViolation:
            if not c.execute("SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = %s AND (until IS NULL OR until > now()) "
                             "AND core_ended_at(dst) IS NULL", (s, d, k)).fetchone(): raise
            if k == 3: c.execute("SELECT core_release_right_hand(%s, %s)", (s, d))   # given by hand now: no release takes it back
            return {"src": s, "dst": d, "kind": kinds.KIND_NAMES.get(k, k), "existing": True}, [d] if k in (2, 3) else [s, d]
    return {"src": s, "dst": d, "kind": kinds.KIND_NAMES.get(k, k)}, [d] if k in (2, 3) else [s, d]


def op_unlink(c, a, refs):
    s, d = transaction.R(refs, a.get("src"), "src"), transaction.R(refs, a.get("dst"), "dst")
    k = kinds.kind_written(a.get("kind"))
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
OP_FIELDS = {"node": ("body", "key?", "id?", "as?", "space?"), "edit": ("id", "rev", "body?", "set?", "unset?", "patch?"), "link": ("src", "dst", "kind", "until?", "at?"),
             "unlink": ("src", "dst", "kind"), "fact": ("node", "body", "source"), "alias": ("key", "node", "space?"),
             "end": ("id", "reason?"), "unend": ("id", "reason?"), "install": ()}   # op_begin
NODE_FIELDS = frozenset(f.rstrip("?") for f in OP_FIELDS["node"])  # op_node refuses any other field


BODY_MAX = 8 << 20  # the most bytes of a /v1 or /mcp request body
