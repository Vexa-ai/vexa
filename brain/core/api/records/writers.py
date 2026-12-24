"""Whose hand wrote a record, and whether its word counts for the operator or a group."""

import json
import psycopg
import time

from core.api.language import check
from core.api.language import forms
from core.api.records import keys
from core.api.records import search
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction

_SEALED: dict = {}   # caller -> True (for good: a self-held identity's own node is never edited) or the time a "no" was read (kept 30 s)


def sealed_identity(nid):
    """True when nid is a sealed automation's self-held identity (runs/steps_sealed.py): its own node, made by itself and still its first
    revision, {kind: Identity, sealed: true}. Only the worker acts as it; a signed token naming it is refused."""
    nid = str(nid); hit = _SEALED.get(nid)
    if hit is True: return True
    if hit and time.monotonic() - hit < 30: return False
    try:
        with transaction.tx(nid) as c:
            r = c.execute("SELECT body FROM node WHERE id = %s AND by = id AND rev = 1", (nid,)).fetchone()
    except psycopg.Error as exc:
        raise errors.Fail(503, "busy, retry") from exc                         # never cached, never "not sealed"
    ans = False
    if r:
        try: b = json.loads(r[0]); ans = isinstance(b, dict) and b.get("kind") == "Identity" and b.get("sealed") is True
        except ValueError: ans = False
    if len(_SEALED) > 10000: _SEALED.clear()
    _SEALED[nid] = True if ans else time.monotonic(); return ans


_WORKER: list = []   # the worker's identity (core_worker()), kept for good once read: it is the operator's seed key core:worker and never moves


def worker_identity():
    """the worker's identity (core_worker()), or None on a brain without one (nothing is refused, and the read runs again on the next
    signed request). Only brain-api's own worker acts as it, in this process (runs/steps.py act calls write directly); a signed
    statement naming it is refused, as a sealed identity's is."""
    if _WORKER: return _WORKER[0]
    try:
        with transaction.shared() as c:                                 # nobody acts: core_worker() is its owner's read
            w = c.execute("SELECT CASE WHEN to_regprocedure('core_worker()') IS NULL THEN NULL ELSE core_worker() END").fetchone()[0]
    except psycopg.Error as exc:
        raise errors.Fail(503, "busy, retry") from exc                         # never cached, never "not the worker"
    if w is None: return None
    _WORKER.append(str(w)); return _WORKER[0]


def joined_into(caller, nid):
    """how many links of kind 1 point at nid, read as caller (the walls show them to a holder of change on nid): runs/steps_sealed.py"""
    with transaction.tx(caller) as c:
        return c.execute("SELECT count(*) FROM link WHERE dst = %s AND kind = 1", (nid,)).fetchone()[0]


_OPW: dict = {}   # writer -> (answer, when): op_writer's answers, kept 60 s


def op_writer(by):
    """True when `by` is a member of the operator's group at any depth (operator rights are that group's, never one id's, and
    change on the group node is not membership). Inside an automation's step (the worker's thread, core.cause set) no writer is the
    operator, as core_is_operator answers there: an automation gets no operator rights through what it reads"""
    if getattr(context.LOCAL, "cause", None): return False
    return op_member(by)


def op_member(by):
    """True when `by` is a member of the operator's group at any depth, for any caller (in a step too): "who wrote this record",
    e.g. the operator's Limits record (limits.py), not "does this caller get operator rights" (that is op_writer)"""
    if by is None: return False
    by = str(by); hit = _OPW.get(by)
    if hit and time.monotonic() - hit[1] < 60: return hit[0]
    try:
        with transaction.tx(transaction.ALL) as c: ans = c.execute("SELECT core_operator_member(%s::uuid)", (by,)).fetchone()[0] is True
    except psycopg.Error as exc:
        # a failed read is not an answer: never cached, never "not the operator"
        raise errors.Fail(503, "busy, retry") from exc
    if len(_OPW) > 10000: _OPW.clear()
    _OPW[by] = (ans, time.monotonic()); return ans


_HELD: dict = {}   # writer -> (answer, until): self_held's answers. a node that is not a self-held identity is kept for good (an identity is rev 1
             # by itself, and a revision only grows); an identity's automation is read again after 10 s


def self_held(w):
    """True when w is the self-held identity of a current sealed automation (shared/contracts/automation.v1): its own node, written
    by itself at rev 1, {kind: Identity, sealed: true, automation}, w = the operator's automation-identity:<automation> key, and
    that automation is `in` worker:automations, its current revision the operator's, valid, sealed, run_as w. The same check as
    self_held in runs/steps_sealed.py, read here without the worker's list."""
    if not isinstance(w, str) or not forms.UUID.match(w): return False
    hit = _HELD.get(w)
    if hit and time.monotonic() < hit[1]: return hit[0]
    try:
        n = transaction._row(w, w)                                   # read as itself (a plain row: get_node calls vouches, so never here)
        b = n[0] if n else {}
        aid = b.get("automation")
        if not (n and n[2] == w and n[1] == 1 and b.get("kind") == "Identity" and b.get("sealed") is True
                and isinstance(aid, str) and forms.UUID.match(aid)):
            return _held(w, False, float("inf") if n else 10)
        with transaction.tx(transaction.ALL) as c:
            op = c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END").fetchone()[0]
        ans = False
        if op is not None and identity_of(str(op), aid) == w:
            op = str(op)
            a = transaction._row(op, aid)
            ab = a[0] if a else {}
            coll = keys.key_id(op, "worker:automations")
            if (a and ab.get("kind") == "Automation" and op_writer(a[2]) and not check.check_automation(ab)
                    and check.is_sealed(ab) and ab.get("run_as") == w):
                up = search.walk(op, {"node": [aid], "kind": ["in"], "dir": ["out"], "depth": ["1"], "lim": ["500"]})
                ans = any(r.get("id") == coll for r in up.get("results", []))
        return _held(w, ans, 10)
    except psycopg.Error as exc:
        raise errors.Fail(503, "busy, retry") from exc                   # a failed read is not an answer: never kept


def _held(w, ans, ttl):
    if len(_HELD) > 10000: _HELD.clear()
    _HELD[w] = (ans, time.monotonic() + ttl); return ans


def vouches(by):
    """THE writer check for content the operator stands behind at its current revision (`vouched` in node answers): the
    operator (op_writer), or the self-held identity of a current sealed automation, which writes only copies its snapshot made
    of what the operator handed it. Settings, routes and hosts are op_writer's alone; a Type is read through op_wrote, the exact
    writer."""
    return op_writer(by) or self_held(None if by is None else str(by))


def op_wrote(by):
    """THE writer check for a Type at the operator's seed key type:<name>: its current revision was written by core_operator()
    itself (records/keys.py OPERATOR, read from the database at start), the identity Types are written as. Another member of the
    operator's group, or a sealed automation's self-held identity, vouches for content but writes no Type the core follows
    (an everyday member's session must not author what the worker's rulebook, a Request's
    answer, an order or the owner mark obey). Inside a step it is False, as op_writer is."""
    return by is not None and str(by) == str(keys.OPERATOR) and op_writer(by)


def wrote_as(nid, grp):
    """True when node nid's current revision was written by a holder of change on group grp or a member of it. Both are read as
    the writer itself, the one view the walls give of anyone's rights and memberships (closure_see: own rows)."""
    with transaction.tx(transaction.ALL) as c:
        r = c.execute("SELECT by FROM node WHERE id = %s AND core_may_see(id)", (nid,)).fetchone()
    if not r: raise errors.Fail(404, "no such path")
    return holds(str(r[0]), grp)


def holds(by, grp):
    """True when `by` holds change on group grp or is a member of it, read as `by` itself (closure_see: own rows)"""
    with transaction.tx(by) as c:
        return c.execute("SELECT 1 FROM node WHERE id = %s AND core_may_change(id) UNION ALL "
                         "SELECT 1 FROM closure WHERE kind = 1 AND node = %s AND anc = %s", (grp, by, grp)).fetchone() is not None


def writer_kept(by, grp):
    """the check above, its end aside: the public read's writer check (server/web_paths.py by_owner) only. One function call as `by` and
    nothing read through the walls, which are empty once `by` has ended"""
    with transaction.tx(by) as c:
        return c.execute("SELECT core_writer_kept(%s::uuid)", (grp,)).fetchone()[0] is True


def identity_of(op, aid): return keys.key_id(op, "automation-identity:%s" % aid)
