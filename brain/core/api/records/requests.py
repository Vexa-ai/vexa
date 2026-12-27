"""A request that is sent twice is written once: its id, and the answer kept for the second time."""

import hashlib
import json
import psycopg
import re

from core.api.records import batch
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction

RID = re.compile(r"[A-Za-z0-9._:-]{8,128}")


def next_rid():
    """the current tool call's id for its next write, <id>:<n> (tools/call.py sets AGENT.rid, AGENT.nwrite and AGENT.rsum); else None"""
    r = getattr(context.AGENT, "rid", None)
    if not r: return None
    context.AGENT.nwrite += 1
    return "%s:%d" % (r, context.AGENT.nwrite)


def request(rid, dry, what, sent=None):
    """(rid, dry, sent) of one write: rid as sent, else the tool call's next <id>:<n>; dry also from the tool call; sent, the hash
    kept with the receipt: as given, else the tool call's, else what was sent (ops, or a door's body). 400 on a bad id, or an id with a dry run"""
    dry = bool(dry or getattr(context.AGENT, "dry", False))
    if rid is None: rid = next_rid()
    elif not (isinstance(rid, str) and RID.fullmatch(rid)): raise errors.Fail(400, "request_id: 8 to 128 of A-Z a-z 0-9 . _ : -")
    if rid and dry: raise errors.Fail(400, "a dry run keeps nothing: request_id and dry_run are not sent together")
    if not rid: return None, dry, None
    return rid, dry, sent or getattr(context.AGENT, "rsum", None) or hashlib.sha256(json.dumps(what, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def once(caller, run, rid=None, dry=False, what=None):
    """a write door outside write() (claim, done, vouch, erase, the two-press act): run(c) gives its answer in one transaction, kept
    as write() keeps one: a resend is answered from the receipt, marked replayed; a dry run rolls back, marked dry_run; an answer of
    None (a claim that took nothing) keeps no receipt. A psycopg error goes on to the door's own db_fail."""
    rid, dry, sent = request(rid, dry, what)
    try:
        with transaction.tx(caller) as c:
            kept = replayed(c, rid, sent) if rid else None
            if kept is not None: return kept[0]
            out = run(c)
            if dry: raise batch.Dry([out])
            if rid and out is not None: c.execute("SELECT core_receipt(%s, %s, %s::jsonb)", (rid, sent, json.dumps([out])))
        return out
    except batch.Dry as d: return dict(d.out[0], dry_run=True) if isinstance(d.out[0], dict) else d.out[0]
    except psycopg.Error as e:
        if rid and twin(e):
            with transaction.tx(caller) as c: kept = replayed(c, rid, sent)      # a twin committed first: its answer
            if kept is not None: return kept[0]
        raise


def twin(e):
    """a twin of this request committed its receipt first"""
    return getattr(e, "sqlstate", None) == "23505" and getattr(getattr(e, "diag", None), "constraint_name", None) == "receipt_once"


def replayed(c, rid, sent):
    """the answers kept under this request id, each marked replayed; 409 when the id was sent with something else; None when it is new"""
    r = c.execute("SELECT core_receipt_of(%s)", (rid,)).fetchone()[0]
    if r is None: return None
    if r.get("ops") != sent: raise errors.Fail(409, "request_id was sent before with another write", reason="request_reused", request_id=rid)
    return [dict(x, replayed=True) if isinstance(x, dict) else x for x in (r.get("answer") or [])]


def resent(caller):
    """the kept answers of the current tool call's next write when it already committed (a resend), else None: for a tool that checks
    a revision before it writes (brain_document_edit), so a resend is answered from its receipt, not refused as stale"""
    r = getattr(context.AGENT, "rid", None)
    if not r: return None
    with transaction.tx(caller) as c: return replayed(c, "%s:%d" % (r, context.AGENT.nwrite + 1), context.AGENT.rsum)
