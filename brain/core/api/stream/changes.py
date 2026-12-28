"""Following what changed: the change stream, read by position (core/sql/reading/stream-read.sql).

stream  GET /v1/stream?cursor=&nodes=a,b&wait=0..25&lim=1..1000
        Facts (the change record and appended facts) on the nodes given, or on every node, that the caller may see when it reads.
        No cursor: start now. The answer's cursor (sealed) holds the last position read and continues with no loss and no repeat; a long
        poll waits up to `wait` seconds for something new, asleep on the waking of this process (stream/wake.py) rather than asking the
        database again.

The worker reads the same stream a window at a time (runs/triggers.py), once for each automation identity, so what fires an automation is
what its own identity may see. No rule lives here: core_change_read filters by what the caller may see.
"""

import hashlib
import time

from core.api.stream import listener
from core.api.records import sealing
from core.api.request import errors
from core.api.request import time_bound
from core.api.request import transaction

REREAD_S = 0.25  # the shortest gap between two reads of one waiting stream


def _event(r):
    return {"id": r[1], "node": str(r[2]), "body": r[3], "source": r[4], "by": str(r[5]), "at": r[6].isoformat(), "pos": r[0]}


def read(cn, after, hi, nodes, lim):
    """-> (the events at the next lim positions in (after, hi] that cn's caller may see, each with its pos; the last position read, or
    None; how many positions were read; whether positions after `after` went past the stream's term before they were read)"""
    rows = cn.execute("SELECT pos, id, node, body, source, by, at, upto FROM core_change_read(%s, %s, %s::uuid[], %s)",
                      (after, hi, nodes, lim)).fetchall()
    last = rows[-1] if rows else (0, None, None, None, None, None, None, None)
    return [_event(r) for r in rows if r[1] is not None], last[7], last[0], bool((last[3] or {}).get("dropped"))


# ---- The worker's window: (after, hi], at most lim positions

def mark(caller):
    """the newest position: a reader that starts now reads after it"""
    with transaction.tx(caller) as cn: return cn.execute("SELECT core_change_mark()").fetchone()[0]


def top(caller, after, lim):
    """-> (hi, more): the top of a window from after with at most lim positions; more = it stopped before the newest position"""
    with transaction.tx(caller) as cn: hi, more = cn.execute("SELECT hi, more FROM core_change_top(%s, %s)", (after, lim)).fetchone()
    return hi, bool(more)


def page(caller, after, hi, nodes, lim):
    """one page of a window (after, hi] as caller -> as read() answers"""
    nodes = [transaction.U(x, "nodes") for x in nodes] if nodes else None
    with transaction.tx(caller) as cn: return read(cn, after, hi, nodes, lim)


def groups_touched(worker, after, upto, scopes):
    """-> (whether something a group's package brought was changed in (after, upto], the ones of scopes something happened in)"""
    with transaction.tx(worker) as cn:
        r = cn.execute("SELECT changed, touched::text[] FROM core_groups_touched(%s, %s, %s::uuid[])", (after, upto, scopes)).fetchone()
    return bool(r[0]), frozenset(r[1] or ())


# ---- The stream over HTTP

# The cursor is bound to its node list by a digest, never by the list itself: a list sealed inside the cursor would add about 55
# characters a node, and the URL would pass an edge's 16 kB limit at about 190 nodes.
def _nodes_id(nodes): return hashlib.sha256(",".join(str(n) for n in nodes).encode()).hexdigest() if nodes else None


def _cursor(caller, cur, nodes):
    if not cur: return {"who": caller, "nodes": _nodes_id(nodes), "pos": mark(caller)}
    c = sealing.SEAL.open("stream", cur)
    if not isinstance(c, dict): raise errors.Fail(400, "cursor is not valid (expired by a restart, or not ours)")
    if c.get("who") != caller or c.get("nodes") != _nodes_id(nodes): raise errors.Fail(400, "cursor belongs to another caller or node list")
    if not isinstance(c.get("pos"), int): raise errors.Fail(400, "this cursor is of an older form: read the present state once, then go on from now, with no cursor")
    return c


class Reading:
    """one reader of the stream: what it asked, where it is, and one look at a time. It holds nothing between two looks"""
    def __init__(s, caller, q):
        g = lambda k, d=None: (q.get(k) or [d])[0]
        try: s.wait, s.lim = float(g("wait", "0")), int(g("lim", "100"))
        except ValueError as exc: raise errors.Fail(400, "wait and lim are numbers") from exc
        if not (0 <= s.wait <= 25 and 1 <= s.lim <= 1000): raise errors.Fail(400, "wait 0..25, lim 1..1000")
        s.caller, s.nodes = caller, [transaction.U(x, "nodes") for x in g("nodes", "").split(",") if x] or None
        s.at = _cursor(caller, g("cursor"), s.nodes)
        s.end, s.read_at, s.dropped, s.full = time.monotonic() + s.wait, 0.0, False, False

    def look(s):
        """reads the stream once, as the caller -> the events that came, at most a page of them; the cursor moves to the last position read"""
        s.read_at = time.monotonic()
        with transaction.tx(s.caller) as cn: ev, upto, n, dropped = read(cn, s.at["pos"], None, s.nodes, s.lim)
        s.full = n >= s.lim                                                 # more positions wait: the next look is due at once
        if upto is not None: s.at["pos"] = upto
        s.dropped = s.dropped or dropped
        return [{k: v for k, v in e.items() if k != "pos"} for e in ev]   # the cursor holds the place

    def over(s): return time.monotonic() >= s.end or time_bound.LEAVING[0]

    def answer(s, ev):
        a = {"events": ev, "cursor": sealing.SEAL.seal("stream", s.at)}
        if s.dropped: a["dropped"] = "changes older than the stream's term went before this cursor read them: read the present state once, then go on"
        return a

    def listen(s):
        """registers to be woken when these nodes change, 4 times a second at most, for the whole process"""
        return listener.ensure(listener.dsn()).register([str(n) for n in s.nodes] if s.nodes else None)


def stream(caller, q):
    """The stream, on the thread that asks. A wait sleeps until it is woken and not on the database: it reads when it arrives, when its
    nodes change, and once more when the wait ends, so a missed wake costs time and never an event. A reader over HTTP waits without a
    thread (core/api/server/waiting.py)."""
    r = Reading(caller, q)
    w = r.listen() if r.wait > 0 else None
    if w is not None: time_bound.long_lived()                               # it waits on purpose, so each look has a bound of its own
    try:
        while True:
            if w is not None: w.ev.clear()                                  # before the read: a wake during it is kept for the next
            ev = r.look()
            if ev or r.over(): return r.answer(ev)
            if r.full: continue                                             # a page of positions it may not see: read on
            # a process that stops answers its waits, with no events, instead of cutting them: looked at once a second
            while not (w.ev.wait(max(0.0, min(1.0, r.end - time.monotonic()))) or r.over()): pass
            # at most one look per REREAD_S, however often it is woken: a stream on every node is woken by every write
            time.sleep(max(0.0, min(REREAD_S - (time.monotonic() - r.read_at), r.end - time.monotonic())))
    finally:
        if w is not None: listener.L.unregister(w)
