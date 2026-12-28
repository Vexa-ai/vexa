"""One or several releases of packages, looked at or put in force in one transaction.

The database compares what a request holds with what stands there, writes the difference and says what it did (core_apply in
core/sql/packages/release/release.sql). Its answer, and what each of dry_run, digest and only means, are in shared/contracts/api.v1/README.md.

A look writes everything and takes it back, so what a write would be refused for, a look is refused for too. In the same transaction,
before it is kept, the records that changed are judged by the checks every other write passes: a mapping or an automation the worker's
checker refuses, a tool that could never run, a shared tool that gives access.

It has a longer bound than any other request (time_bound.RELEASE_MAX_S), since a release compares every record of the kinds it changes. The
database refuses a caller who is no operator, and a second release beside the first, at once, so one
request at most works that long; any other that asks can only wait that long for a connection, when none is free.
"""

import json

import psycopg

from core.api.records import needs_above
from core.api.records import operations
from core.api.records import requests
from core.api.request import context
from core.api.request import errors
from core.api.request import time_bound
from core.api.request import transaction

ONLY = ("new", "changed", "gone", "gains", "loses", "misfits")   # every kind of change there is
REASONS = {"apply_changed_since": "changed_since", "apply_in_the_way": "in_the_way", "apply_not_only_these": "not_only_these"}
FIELDS = {"releases", "digest", "only", "at"}
TOUCHED = """SELECT n.id::text, n.body, bool_or(f.body->>'op' <> 'link.add' OR f.body->>'kind' = '5')
  FROM fact f JOIN node n ON n.id = f.node
 WHERE f.tx = pg_current_xact_id() AND f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.edit', 'link.add')
 GROUP BY n.id, n.body ORDER BY min(f.id)"""   # what this transaction wrote, and whether its body or where it is filed is new


def apply(me, body, rid=None, dry=False):
    """POST /v1/apply {releases, one of dry_run, digest and only, at?, request_id?}: the database's answer. What it refuses is 409 with the
    reason and, under `answer`, what it saw. at: the group where they then hold, and every group below it; everyone, when it is not said. The
    person who made that group asks, acting for themselves; the database checks it."""
    own_hand_only()
    asked = said(body, dry)
    with time_bound.longer(time_bound.RELEASE_MAX_S): return within(me, body, asked, rid, dry)


def within(me, body, asked, rid, dry):
    """apply, inside its bound"""
    try:
        out = requests.once(me, lambda c: put_in_force(c, me, body["releases"], asked, transaction.U(body.get("at") or transaction.ALL, "at")), rid, dry, body)
    except psycopg.Error as e:
        name = getattr(e.diag, "constraint_name", None) or ""
        if name == "apply_another_runs": raise errors.Fail(503, e.diag.message_primary, reason="another_runs") from e
        reason = REASONS.get(name)
        if reason is None: raise errors.db_fail(e, me) from e
        answer = json.loads(e.diag.message_detail or "null")   # null: the database refused before it had looked
        if answer and dry and reason == "in_the_way": return dict(answer, dry_run=True)   # a look says it; nothing was written
        raise errors.Fail(409, e.diag.message_primary, reason=reason, **({"answer": answer} if answer else {})) from e
    if not dry: needs_above.tool_list.tools_written()   # a caller reads its own write at once
    return out


def own_hand_only():
    """a release gives and takes access, so no automation's step, no task, no session held to its account and no open account applies one"""
    if getattr(context.LOCAL, "cause", None): raise errors.Fail(403, "not from an automation's step", reason="not_allowed")
    if getattr(context.AGENT, "bound", None) or getattr(context.AGENT, "limited", None) or getattr(context.AGENT, "validate_effects", None):
        raise errors.Fail(403, "this session cannot change access", reason="not_allowed")


def said(body, dry):
    """what the request asks for, as core_apply's (looked_at, only_these). 400 unless it says exactly one of three things"""
    extra = sorted(set(body) - FIELDS)
    if extra: raise errors.Fail(400, "apply takes releases, dry_run, digest, only, at and request_id, not %s" % ", ".join(extra[:5]), reason="unknown_field")
    if not isinstance(body.get("releases"), list): raise errors.Fail(400, "releases is a list")
    digest, only = body.get("digest"), body.get("only")
    if (digest is not None) + (only is not None) + dry != 1: raise errors.Fail(400, "say one of three: dry_run, digest or only")
    if dry: return None, list(ONLY)
    if digest is not None and not isinstance(digest, str): raise errors.Fail(400, "digest is the one a look answered")
    if only is not None and not (isinstance(only, list) and only and set(map(str, only)) <= set(ONLY)):
        raise errors.Fail(400, "only is a list of %s" % ", ".join(ONLY))
    return digest, only


def put_in_force(c, me, releases, asked, at):
    """the write, and the judgement of what it wrote: as the place's keeper, whose records they are (core_place_reader)"""
    c.execute("SELECT set_config('statement_timeout', %s, true)", (time_bound.statement_ms(),))   # this transaction's alone
    answer = c.execute("SELECT core_apply(%s::json, looked_at => %s, only_these => %s::text[], at => %s)", (json.dumps(releases), *asked, at)).fetchone()[0]
    keeper = c.execute("SELECT core_place_reader(%s)::text", (at,)).fetchone()[0] or me
    transaction.act_as(c, keeper); judge(c, keeper); transaction.act_as(c, me)
    return answer


def judge(c, me):
    """the checks of a batch (operations.refused_body, declared_tools.after_write), on every record this transaction made, changed or linked"""
    ops, out = [], []
    for node, text, new in c.execute(TOUCHED).fetchall():
        why = operations.refused_body(c, node, text) if new else None
        if why: raise errors.Fail(409, "the worker's checker refuses the body of %s: %s" % (json.loads(text).get("name") or node, why), reason="refused", id=node)
        ops.append({"op": "edit", "id": node, "body": text} if new else {"op": "link", "src": node}); out.append({"id": node})
    if ops: needs_above.declared_tools.after_write(c, me, ops, {}, out)
