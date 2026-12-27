"""The tools packages declare: found, checked when written, and offered to who may use them."""

import json
import os
import psycopg
import re
import uuid

from core.api.records import kinds
from core.api.request import errors
from core.api.request import transaction
from core.api.tools import generic_tools
from core.api.tools import offer
from core.api.tools import problems as tools_problems
from core.api.tools import tool_list
from core.api.tools import tool_names

# A Tool is offered from a parent it is `in`: a Setup node or a Collection node.
# shared = the Tool's current revision is not the operator's while its parent's is (no collection named by a key): anyone who
# may change it edits a tool the operator's parent offers, so it may not hold grant operations.
# A tool is offered only from a parent the caller has taken on: a Setup or Collection landed (kind 110) on the caller
# or on a group the caller is in, or on "all" (only the operator lands there). Who wrote the parent offers nothing by itself, and
# neither does seeing it. Name clashes: a vouched tool first, then the earliest landing (core seq), never id; a place's tool of a
# name another tool has is called by its full name (tool_names).
DECLARED = """SELECT t.id, t.body, t.rev, s.id,
    (s.id = %(sh)s::uuid OR EXISTS (SELECT 1 FROM link x WHERE x.src = s.id AND x.kind = 5 AND x.dst = %(sh)s::uuid)) AS shared,
    core_operator_member(t.by) AS tv,
    (SELECT min(g.seq) FROM link g WHERE g.dst = s.id AND g.kind = 110
       AND g.src = ANY (core_groups())) AS landed_seq,
    core_operator_member(s.by) AS sv
  FROM node t JOIN link l ON l.src = t.id AND l.kind = 5 JOIN node s ON s.id = l.dst
  WHERE t.body LIKE '%%"Tool"%%' AND (s.body LIKE '%%"Setup"%%' OR s.body LIKE '%%"Collection"%%')
    AND core_may_see(t.id) AND core_may_see(s.id)"""
# The same rows from core_declared, which reads no row policy and judges only the tools whose parent is landed on the caller's side or the
# operator's, in one access call; DECLARED's own plan repeats the policies of node and link for each join, and planning that alone is slow.
# DECLARED serves a database without the function.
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
FAILED: dict = {}   # a function of the tool list that failed -> how many times


def landed_tools_failed(e, what="core_landed_tools"):
    """a function of the tool list failed: core_landed_tools, and every tool landed on "all" drops out of tools/list; core_tool_places, and the
    list is made as if no place were known. Counted each time; said once per function, error class and SQLSTATE on stderr (the pod log), the
    error's own words cut to 300 characters: names of functions and columns, never a body, a key or a caller."""
    FAILED[what] = FAILED.get(what, 0) + 1
    k = (what, type(e).__name__, getattr(e, "sqlstate", None))
    if k in LANDED_ERR: return
    LANDED_ERR.add(k)
    import sys
    print("mcp: %s failed (%s, sqlstate %s): %s" % (what, k[1], k[2], str(e).splitlines()[0][:300] if str(e) else ""),
          file=sys.stderr, flush=True)


def declared(me, coll=None):
    """name -> (tool node, parent id, shared) for every Tool node the caller may see that is `in` a Setup or Collection node landed on the
    caller's side. coll: a set of parent ids; when given, only tools in those parents are offered (the client's choice of collections)."""
    global DECLARED_FN
    with transaction.tx(me) as c:
        if not DECLARED_FN:   # kept once found; asked again while missing, so a migration that adds it takes effect without a restart
            DECLARED_FN = c.execute("SELECT to_regprocedure('core_declared(uuid)') IS NOT NULL").fetchone()[0]
        rows = c.execute(DECLARED_CALL if DECLARED_FN else DECLARED, {"sh": NO_SHARED}).fetchall()
    rows = [r for r in rows if r[6] is not None]   # landed on the caller's side only
    try:   # a setup landed on a group the caller is in, by the group's
        with transaction.tx(me) as c:                                          # creator, offers its tools even when the setup node is not shared
            seen = {str(r[0]) for r in rows}
            for tid, body, rev, sid, lseq, tv in c.execute("SELECT tid, body, rev, sid, landed_seq, tv FROM core_landed_tools()").fetchall():
                if str(tid) not in seen: rows.append((tid, body, rev, sid, False, tv, lseq, False))
    except psycopg.Error as e:   # a database without the function; any other error is said once (not data)
        landed_tools_failed(e)
    rows.sort(key=lambda r: (0 if r[5] else 1, r[6] if r[6] is not None else 0, str(r[0])))
    entries = []
    for tid, body, rev, sid, _sh, tv, _lseq, sv in rows:
        try: t = json.loads(body)
        except ValueError: continue
        if not isinstance(t, dict) or t.get("kind") != "Tool" or not isinstance(t.get("name"), str): continue
        if t["name"] in generic_tools.GENERIC: continue   # a generic call's name is never shadowed
        entries.append((t["name"], dict(t, id=str(tid), rev=rev, vouched=bool(tv)), str(sid), shared(tv, sv)))
    try:
        with transaction.tx(me) as c:
            places = tool_names.places(c, {e[2] for e in entries}) if entries else {}
    except psycopg.Error as e:   # a database without core_tool_places, or any error of it: the list as if no place were known
        landed_tools_failed(e, "core_tool_places")
        places = None
    by_operator = {str(r[3]) for r in rows if r[7]}
    out = tool_names.named(me, entries, places, by_operator)   # names are given before the collections are chosen, so a choice renames nothing
    for name in [n for n, (_t, sid, _s) in out.items() if coll and sid not in coll]: del out[name]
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
            try: kn = kinds.kind_of(k)                                   # a name stands only for 100..32767: never a grant kind
            except errors.Fail: continue                                  # an unknown kind fails in the core anyway
            if kn in GRANT_KINDS: bad.append("step %d: %s link" % (i, kinds.KIND_NAMES.get(kn, kn)))
    return bad


# ---- security: no grant operations in a shared tool ------------------------------------------------------------------------
TOOL_FIELDS = {"name", "calls", "on", "when", "needs_change", "opens", "like_open", "lease", "input_schema"}


def refuse_tools_that_cannot_run(c, ops, refs, out):
    """Every Tool node this batch writes must be one that could run (problems.problems_in_tool): its calls all read
    or all write, a reading one never grants, signs or erases, its offer fields are readable, and, in a tool with `on`,
    its edits are only of the open node at the revision offered. Else the whole batch is refused (400) before it
    commits, so a broken tool is refused when it is written, not when it is called."""
    for number, step in enumerate(ops):
        answer = out[number] if number < len(out) else None
        body = written_tool_body(c, step, refs, answer)
        if body is None:
            continue
        problems = tools_problems.problems_in_tool(body)
        if body.get("name") in generic_tools.GENERIC:              # never offered: declared() skips it, so a generic call is never shadowed
            problems.append("the name %s is a generic call's" % body["name"])
        if problems:
            raise errors.Fail(400, "this tool could never run as written", steps=problems, reason="refused")
        if offer.declares_offer(body) and not offers_served_everywhere():
            raise errors.Fail(400, "on, when, needs_change and opens wait until every replica runs step-49 code",
                         reason="refused")
        if body.get("like_open") and not offers_served_everywhere(offer.LIKE_OPEN_STEP):   # an empty list names nothing
            raise errors.Fail(400, "like_open waits until every replica runs step-51 code", reason="refused")
        if offer.declares_lease(body) and not offers_served_everywhere(offer.LEASE_STEP):
            raise errors.Fail(400, "lease and opens: \"<field>\" wait until every replica runs step-56 code", reason="refused")


def offers_served_everywhere(need=None):
    """offer.every_replica_reads_offers, for this process: its deploy step, and the schema record the listener
    read last (the same record readiness judges). need: the code step every serving replica must have reached
    (OFFERS_STEP by default; LIKE_OPEN_STEP for like_open, which older code would ignore and so run unchecked)."""
    deployed_step = os.environ.get("BRAIN_SCHEMA_SEQ") or None
    return offer.every_replica_reads_offers(deployed_step, tool_list._listener().schema, need or offer.OFFERS_STEP)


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


# wider: the records whose contents are looked at too. OFFSET 0 keeps the lookup one index probe for each of them: joined, the
# database reads every filing there is once one collection has a large share of them.
SHARED_TOOLS = """WITH cand AS (SELECT unnest(%(ids)s::uuid[]) AS id
    UNION SELECT l.src FROM unnest(%(wider)s::uuid[]) e(id), LATERAL (SELECT src FROM link WHERE dst = e.id AND kind = 5 OFFSET 0) l)
SELECT n.id, n.body FROM node n JOIN cand ON cand.id = n.id WHERE n.body LIKE '%%"Tool"%%' AND n.by <> core_operator()
  AND EXISTS (SELECT 1 FROM link a JOIN node p ON p.id = a.dst WHERE a.src = n.id AND a.kind = 5 AND p.by = core_operator()
              AND (p.body LIKE '%%"Setup"%%' OR p.body LIKE '%%"Collection"%%'))"""


def one_form(x):
    """an id as the database writes it, or None when x is none"""
    try: return str(uuid.UUID(str(x)))
    except ValueError: return None


def shares_contents_of(a):
    """which of the records an op names it shares the contents of: a filing, of what is filed, not of where it goes; a right given or a
    landing, of both; a new record, of none. An edit, or a link whose kind is not said, may share any."""
    if a.get("op") == "node": return ()
    if a.get("op") not in ("link", "unlink") or a.get("kind") is None: return ("id", "src", "dst", "as")
    k = kinds.kind_of(a["kind"])
    return ("src",) if k == kinds.KINDS["in"] else ("src", "dst") if k in (kinds.KINDS["see"], kinds.KINDS["change"], 110) else ()


def after_write(c, me, ops, refs, out):
    """in the write's own transaction, after its ops: every Tool the batch made, edited or linked that is now shared (written last by
    someone other than the operator, `in` a Setup or Collection the operator wrote) must hold no grant operation; else the whole batch is
    refused (403) and rolls back. Other tools are not re-checked here (one bad tool must not block every change); the run-time check covers them.
    What is in a Setup or Collection already is looked at when the batch can share it: shares_contents_of, and a record its key brought
    back. Filing into one reads what is filed: what lies beside it is not read, however many there are."""
    refuse_tools_that_cannot_run(c, ops, refs, out)
    ids, wider = set(), set()
    for a in ops:
        read = shares_contents_of(a)
        for k in ("id", "src", "dst", "as"):
            v = one_form(transaction.as_id(refs, a[k])) if isinstance(a.get(k), str) else None
            if v: ids.add(v)
            if v and k in read: wider.add(v)
    for r in out:
        v = one_form(r["id"]) if isinstance(r, dict) and isinstance(r.get("id"), str) else None
        if v: ids.add(v)
        if v and r.get("existing"): wider.add(v)
    if not ids: return
    for tid, body in c.execute(SHARED_TOOLS, {"ids": list(ids), "wider": list(wider)}).fetchall():
        try: t = json.loads(body)
        except ValueError: continue
        if not isinstance(t, dict) or t.get("kind") != "Tool": continue
        bad = grant_ops(t.get("calls")) if t.get("status") != "gone" else []
        if bad: raise errors.Fail(403, "a shared tool may not hold grant operations", tool=str(tid), steps=bad, reason="not_allowed")
