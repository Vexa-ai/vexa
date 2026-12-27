"""The runs' own table: one row a run, from the moment it is queued until it is let go (core/sql/work/runs.sql). A run is no record: it is not
found, walked or read as one. A run queued before the table was there is a node in worker:queue; the database gives those first, and every
function here answers for both."""

import json

import psycopg

from core.api.records import nodes as records_nodes
from core.api.records import requests
from core.api.request import errors
from core.api.request import transaction


def asked(wid, run, about=(), dry=False):
    """run(c) in one transaction as the worker, a refusal of the database as the core says it. dry: what it wrote is taken back"""
    try: return requests.once(wid, run, None, dry)
    except psycopg.Error as e: raise errors.db_fail(e, wid, list(about)) from e


def queue(wid, automation, body):
    """Queues a run -> whether it is new. The same automation and trigger again, from any process, writes nothing"""
    return asked(wid, lambda c: c.execute("SELECT core_run_queue(%s, %s::jsonb)", (automation, json.dumps(body))).fetchone()[0])


def claim(wid, a, dry=False):
    """The next run, held by a lease of a["seconds"] -> {item, id, lease, until, body, by, at}, or None (id is item: a claimed run is
    read as a record is). in_order: never one while an earlier one of the same order key is open. by and at are None for a run of the older
    form, which is read as the node it is"""
    def took(c):
        r = c.execute("SELECT item, lease, until, body, by, at FROM core_run_claim(%s, %s)", (a["seconds"], a.get("in_order") is True)).fetchone()
        return {"item": str(r[0]), "id": str(r[0]), "lease": str(r[1]), "until": r[2].isoformat(), "body": r[3] or {}, "by": r[4] and str(r[4]), "at": r[5] and r[5].isoformat()} if r else None
    return asked(wid, took, dry=dry)


def renew(wid, item, lease, seconds):
    """The worker's live lease runs on for `seconds` from now. Refused when it is no longer the run's"""
    with transaction.tx(wid) as c: c.execute("SELECT core_run_renew(%s, %s, %s)", (item, lease, seconds))


def done(wid, a):
    """The run ended with a["result"]. Refused when the lease is no longer its own"""
    asked(wid, lambda c: c.execute("SELECT core_run_done(%s, %s, %s::jsonb)", (a["item"], a["lease"], json.dumps(a.get("result") or {}))).fetchone(), [a["item"]])


def release(wid, a):
    """Gives back a run that has not begun: its lease ends at once, so any worker may take it -> {item, released}; released is false, and
    nothing is written, when the lease is no longer its own"""
    return asked(wid, lambda c: {"item": a["item"], "released": c.execute("SELECT core_run_release(%s, %s)", (a["item"], a["lease"])).fetchone()[0]}, [a["item"]])


def read(wid, op, item):
    """A run as it was queued -> {id, body, by, at}, or None when there is none"""
    n = records_nodes.node_or_none(op, item)   # of the older form
    if n: return n
    r = asked(wid, lambda c: c.execute("SELECT id, body, by, at FROM core_run_read(%s)", (item,)).fetchone())
    return {"id": str(r[0]), "body": r[1] or {}, "by": str(r[2]), "at": r[3].isoformat()} if r else None


def noted(wid, item):
    """What a run's steps left to say -> a list, oldest first; None when it is a run of the older form, whose notes are facts"""
    r = asked(wid, lambda c: c.execute("SELECT notes FROM core_run_read(%s)", (item,)).fetchone())
    return r[0] if r else None


def newest_of(wid, automation, lim=50):
    """An automation's newest runs -> [{id, body, said}], newest first; said: the run as its automation tells it"""
    rs = asked(wid, lambda c: c.execute("SELECT id, body, said FROM core_runs_of(%s, %s)", (automation, lim)).fetchall())
    return [{"id": str(i), "body": b or {}, "said": s or {}} for i, b, s in rs]


def due(wid, automation, schedule, made):
    """The schedule's row, made or changed (work/due.sql) -> (since, newest slot queued or None)"""
    return asked(wid, lambda c: c.execute("SELECT since, slot FROM core_run_due(%s, %s::jsonb, %s)", (automation, json.dumps(schedule), made)).fetchone())


def due_queued(wid, automation, slot):
    """The schedule's row keeps the newest slot queued"""
    asked(wid, lambda c: c.execute("SELECT core_run_due_queued(%s, %s)", (automation, slot)))


def due_fill(wid, lim):
    """The next lim automations are looked at, and those with a schedule get their row -> how many; None once done"""
    return asked(wid, lambda c: c.execute("SELECT core_run_due_fill_more(%s)", (lim,)).fetchone()[0])


def kept_at(wid, node, slot):
    """What the worker said about node under one slot of run_kept, by its key -> {id, body, source, by, at}, or None"""
    r = asked(wid, lambda c: c.execute("SELECT id, body, by, at FROM core_run_kept_at(%s, %s)", (node, slot)).fetchone())
    return {"id": r[0], "body": r[1], "source": "worker", "by": str(r[2]), "at": r[3].isoformat()} if r else None


def newer(op, node, event, kinds=None):
    """Whether node has a fact of those kinds written after the event and not in the event's own transaction, as op sees it"""
    with transaction.tx(op) as c: return c.execute("SELECT core_run_newer(%s, %s, %s)", (node, event, kinds)).fetchone()[0]


def restored(wid, place):
    """Whether this brain was found restored from a copy just now, before the stream is read from the kept place (work/due.sql)"""
    return asked(wid, lambda c: c.execute("SELECT core_stream_restored(%s::numeric)", (place,)).fetchone()[0])


def let_go(wid, lim):
    """Lets go at most lim runs that ended longer ago than the term an operator set (runs_keep_days) -> how many. No term set: none"""
    with transaction.tx(wid) as c: return c.execute("SELECT core_runs_end(%s)", (lim,)).fetchone()[0]
