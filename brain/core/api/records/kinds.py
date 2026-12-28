"""Kinds by number and by name, and the names packages declare for their links."""

import json
import uuid

import psycopg

from core.api.request import errors
from core.api.request import time_bound
from core.api.request import transaction

KINDS = {"member": 1, "see": 2, "change": 3, "same-as": 4, "in": 5, "owned_by": 6, "keeps": 7}
KIND_NAMES = {v: k for k, v in KINDS.items()}
CORE_KINDS = frozenset(("Person", "Group", "Identity", "Setup", "Tool", "Collection", "Automation", "Type", "Kind"))   # the record kinds the core gives its own meaning
KIND_WORDS = "unknown link kind %r (member, see, change, same-as, in, owned_by, keeps, 1..7 by number, or a number >= 100)"


def kind_of(k):
    if isinstance(k, bool) or (isinstance(k, int) and k > 32767) or (isinstance(k, str) and k.isdecimal() and int(k) > 32767):
        raise errors.Fail(400, KIND_WORDS % (k,))
    if isinstance(k, int) and (1 <= k <= 7 or k >= 100): return k
    if isinstance(k, str) and k in KINDS: return KINDS[k]
    if isinstance(k, str) and k.isdecimal() and (1 <= int(k) <= 7 or int(k) >= 100): return int(k)   # the worker's each_linked sends "6"
    raise errors.Fail(400, KIND_WORDS % (k,))


def kind_named(k):
    """kind_of, or a name from the brain's link-kind names, resolved by link_kind below (the one resolver brain_link uses)"""
    return link_kind(None, k)


def named_kinds(ops):
    """link and unlink ops whose kind is a name (not a core kind, not a number) get its number, before the transaction"""
    if not any(a.get("op") in ("link", "unlink") and isinstance(a.get("kind"), str) and a["kind"] not in KINDS and not a["kind"].isdecimal()
               for a in ops): return ops
    return [dict(a, kind=kind_named(a["kind"])) if a.get("op") in ("link", "unlink") and isinstance(a.get("kind"), str)
            and a["kind"] not in KINDS and not a["kind"].isdecimal() else a for a in ops]


LOCKED = (1, 2, 3, 5, 110)  # the kinds of link whose writes wait for each other: member, see, change, in, and a setup put in force


def _known(x):
    """the id x says, or None: a $ref or a name, whose record core_write_locks is not told"""
    try: return str(uuid.UUID(str(x)))
    except ValueError: return None


def links_of(ops):
    """the links these ops will add or end, as core_write_locks takes them"""
    links = []
    for a in ops:
        if a.get("op") == "node" and a.get("space") is not None: links.append({"kind": 3, "ends": True})   # the maker's own change link is dropped
        if a.get("op") not in ("link", "unlink"): continue
        try: k = kind_of(a.get("kind"))
        except errors.Fail: continue                                          # its own op refuses it, in order
        if k not in LOCKED: continue
        x = {"kind": k, "src": _known(a.get("src")), "dst": _known(a.get("dst")), "ends": a["op"] == "unlink" or None}
        links.append({f: v for f, v in x.items() if v is not None})
    return links


def write_locks(c, ops, alone, share=()):
    """every lock the ops will need, first and in one order (core_write_locks), so no two writes wait for each other in a circle. Writes that
    only file records of their own run beside each other; alone: this write keeps all other filings waiting. The database may refuse the
    first way with 40001, here or at a later statement: the write is then begun again, alone (records/batch.py).
    share: kind locks (7001 member, 7005 in) this write holds shared from the start, in core_write_locks' order (a checked session's)"""
    for kl in share: c.execute("SELECT pg_advisory_xact_lock_shared(%s)", (kl,))
    links = links_of(ops)
    if not links: return
    # These locks wait at most KIND_LOCK_MS, not the request's whole bound. A write that cannot get them that fast answers 503 lock_wait and
    # gives back its pool slot and its pooler server connection at once, instead of keeping both while it queues. The FROM subquery
    # (volatile, so not pulled up) sets the bound before core_write_locks runs; the request's own bound comes back after it.
    ms = int((time_bound.left() - 1.0) * 1000); ms = KIND_LOCK_MS if ms > KIND_LOCK_MS else max(1, ms)
    try:
        c.execute("SELECT core_write_locks(%s::jsonb, %s) FROM (SELECT set_config('lock_timeout', %s, true)) b", (json.dumps(links), alone, "%dms" % ms))
    except psycopg.errors.LockNotAvailable as exc:
        raise errors.Fail(503, "another write kept a brain-wide write lock for %g s: retry" % (KIND_LOCK_MS / 1000.0), reason="lock_wait") from exc
    c.execute("SELECT set_config('lock_timeout', %s, true)", (time_bound.wait_ms(),))


KIND_LOCK_MS = 3000  # the longest a write waits for core_write_locks (a batch of many grants keeps 7005 shared for its whole run)


def link_names():
    """{code: name} from the LinkKind records the setups landed on "all" carry (core_link_names())"""
    try:
        with transaction.tx(transaction.ALL) as c:
            return {int(a): b for a, b in c.execute("SELECT code, name FROM core_link_names()").fetchall()}
    except psycopg.Error as exc: raise (errors.Fail(503, "busy, retry") if errors.passes(exc) else errors.Fail(500, "server error")) from exc


def link_kind(me, k):
    """a core kind, a number >= 100, or a declared link name (core_link_names) -> the kind the core takes. The one resolver for brain_link
    and for batch link/unlink (kind_named), read as "all". A name stands only for a number >= 100, never for member, see, change, same-as
    or in: a name cannot reach a grant, and a declared tool's step checks see the number it stands for."""
    try: return kind_of(k)
    except errors.Fail: pass
    if not isinstance(k, str): raise errors.Fail(400, "unknown link kind %r (member, see, change, same-as, in, owned_by, keeps, or a number >= 100)" % (k,))
    names = link_names()
    for num, name in names.items():
        if name == k and str(num).isdecimal() and 100 <= int(num) <= 32767: return int(num)
    same = {int(num) for num, name in names.items() if isinstance(name, str) and name.lower() == k.lower()
            and str(num).isdecimal() and 100 <= int(num) <= 32767}   # a declared name in another case ("About" for about): only when one
    if len(same) == 1: return same.pop()                              # number answers it; a core kind's name stays exact
    raise errors.Fail(400, "unknown link kind %r: member, see, change, same-as, in, owned_by, keeps, a number >= 100, or a declared link name (%s)"
                 % (k, ", ".join(sorted(map(str, names.values()))) or "none named"))
