"""What a step writes, worked out from its declaration: its fields, its source, its keys; and whether an account's collection may take it."""

import hashlib
import json
import psycopg

from core.api.connections import grants
from core.api.language import check
from core.api.language import paths
from core.api.language import values
from core.api.request import transaction
from core.api.runs import loading
from core.api.runs import outcomes


BUSY_STATES = ("55P03", "40P01", "40001", "57014", "53300")   # lock wait, deadlock, serialization, statement time, connections

def fill(fields, ctx):
    out = {}
    for k, v in fields.items():
        ok, x = values.value(v, ctx)
        if ok: out[k] = x   # a missing copy writes no field, never a guess
        # a multiplied copy is never left out silently
        elif values.is_times(v) or values.is_multiplied(v): raise outcomes.Refused("%s is not a whole number: nothing written" % k)
    return out


def fact_source(st, ctx, aid):
    """A write_fact's source: automation:<id>, unless the step names `source`, a copy of one field of the trigger record whose whole value
    values.copied_source accepts (a fixed prefix, then a bounded set of characters). Absent or anything else is refused and nothing is
    written: falling back to automation:<id> would hide a wrong copy. The fact is written by run_as either way."""
    if "source" not in st: return "automation:%s" % aid
    src = st["source"]
    if not (isinstance(src, dict) and set(src) == {"copy"} and isinstance(src["copy"], str) and check.SOURCE_FROM.match(src["copy"])):
        raise outcomes.Refused("source copy refused: the step's source is not one field of the trigger record")
    x = values.at_path(src["copy"], ctx)
    if x is paths.MISSING: raise outcomes.Refused("source copy refused: %s is absent: nothing written" % src["copy"])
    v = values.copied_source(x)
    if v is None: raise outcomes.Refused("source copy refused: %s is not one of the fixed prefixes then 3 to 200 of [A-Za-z0-9._/:#-]: nothing written" % src["copy"])
    return v


KEY_MAX = 200   # the most characters the core takes in a key


def mapped_key(conn, match, person, key):
    """A mapped item's node key: <conn>:<match>[:<person>]:<outside id>. Past KEY_MAX it is the same head, "h:" and the first 32 hex digits
    of the whole key's sha256, so every later read finds the same node; the body keeps the full id in its match field."""
    head = "%s:%s:%s" % (conn, match, person) if person is not None else "%s:%s" % (conn, match)
    k = "%s:%s" % (head, key)
    return k if len(k) <= KEY_MAX else "%s:h:%s" % (head, hashlib.sha256(k.encode("utf-8")).hexdigest()[:32])


def extra_key(prefix, owner, key):
    """The key of an extra node of a mapping: <prefix>[:<person>]:<the item's key>. The person is there for a per_person mapping, as in
    mapped_key, so that two people's runs on one outside id never share a node. Past KEY_MAX it is shortened as mapped_key does, so a repeat
    finds the same node."""
    head = "%s:%s" % (prefix, owner) if owner is not None else prefix
    k = "%s:%s" % (head, key)
    return k if len(k) <= KEY_MAX else "%s:h:%s" % (head, hashlib.sha256(k.encode("utf-8")).hexdigest()[:32])


def account_checks(c, me, op, person, group, coll, gid, connection, trusted, broker):
    """The checks of an account target, in the step's own transaction (c) and before its write -> None, or why the step is refused. The
    letters a to f in the reasons name the checks. Each read runs as the caller the access rules need (set for this transaction, set back to
    run_as at the end); a read that fails or cannot be made is a failed check. First run_as must hold change on the target. Its row is
    locked, so a grant written meanwhile waits for this write (a link's foreign key to the node waits for the lock)."""
    def as_(who): transaction.act_as(c, who)
    def jb(t):
        try: b = json.loads(t) if isinstance(t, str) else t
        except (TypeError, ValueError): return {}
        return b if isinstance(b, dict) else {}
    try:
        as_(me)
        if not c.execute("SELECT core_may_see(%s)", (coll,)).fetchone()[0]: return "b: no Collection run_as can see at that key"
        r = c.execute("SELECT body FROM node WHERE id = %s AND core_may_change(id) FOR UPDATE", (coll,)).fetchone()
        if not r: return "run_as does not hold change on the target"
        cb = jb(r[0])
        as_(op)   # a: the account group, read as the operator (sign-in gives the operator see on it)
        g = c.execute("SELECT body FROM node WHERE id = %s AND core_may_see(id)", (group,)).fetchone()
        if not g: return "a: no account group"
        if jb(g[0]).get("kind") != "Group": return "a: the account group is not a Group"
        if cb.get("kind") != "Collection": return "b: the target is not a Collection"
        creator = None   # c: the links out of the Collection are read as its creator, who alone sees every one of them
        as_(person)   # the Person first, as sign-in makes the Collection as the Person; the group's members only if that is not so
        if c.execute("SELECT 1 FROM core_creator WHERE node = %s", (coll,)).fetchone(): creator = person
        else:
            for w in [str(x[0]) for x in c.execute("SELECT node FROM closure WHERE kind = 1 AND anc = %s ORDER BY node LIMIT %s",
                                                   (group, loading.LIMS["creator_try"])).fetchall() if str(x[0]) != person]:
                as_(w)
                if c.execute("SELECT 1 FROM core_creator WHERE node = %s", (coll,)).fetchone(): creator = w; break
        if not creator: return "c: the Collection's creator cannot be read"
        if c.execute("SELECT count(*) FROM link WHERE src = %s AND kind = 5 AND (until IS NULL OR until > now())", (coll,)).fetchone()[0]: return "c: the Collection is filed in another Collection"
        as_(me)   # d, e: every live grant on it with its writer, read as run_as, which holds change on it
        rows = c.execute("SELECT src::text, kind, by::text FROM link WHERE dst = %s AND kind IN (2, 3) AND (until IS NULL OR until > now())", (coll,)).fetchall()
        if any(src == transaction.ALL for src, _, _ in rows): return "d: a grant on the Collection is held by all"
        ok = {}
        for _, _, w in rows:
            if w in ok: continue
            if not w: return "e: a grant on the Collection has no writer"
            as_(w)
            ok[w] = c.execute("SELECT 1 FROM node WHERE id = %s AND core_may_change(id) UNION ALL "
                              "SELECT 1 FROM closure WHERE kind = 1 AND node = %s AND anc = %s", (group, w, group)).fetchone() is not None
            if not ok[w]: return "e: a grant on the Collection was written outside the account"
        as_(op)   # f: the Person's Grant naming the trusted identity, read as the operator
        # core_ended_at: get_node's `ended`
        n = c.execute("SELECT body, by::text, at, core_ended_at(id) FROM node WHERE id = %s AND core_may_see(id)", (gid,)).fetchone()
        fs = c.execute("SELECT body, by::text FROM fact WHERE node = %s AND body->>'kind' = 'grant' ORDER BY at DESC, id DESC LIMIT 200", (gid,)).fetchall() if n else []
        why = grants.grant_problem({"body": n[0], "by": n[1], "at": n[2], "ended": n[3]} if n else None, [{"body": b, "by": w} for b, w in fs], person, connection, trusted, broker)
        if why: return "f: " + why
        return None
    except psycopg.Error as e:
        if e.sqlstate in BUSY_STATES: raise   # the database was busy, not the account: the run is tried again as any read is
        return "a check could not be read (%s)" % type(e).__name__
    finally:   # every return above leaves run_as in force; a transaction the database already failed acts as nobody
        try: as_(me)
        except psycopg.errors.InFailedSqlTransaction: pass   # the database already failed the transaction: it acts as nobody
