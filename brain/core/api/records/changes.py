"""Following what changed, and taking a piece of work from a queue.

No rule lives here: core_stream filters by core_may_see as the caller; core_claim and core_done lock, lease and check change rights in
the database.

stream  GET /v1/stream?cursor=&nodes=a,b&wait=0..25&lim=1..1000
        Facts (the change record and appended facts) on the nodes given, or on every node, that the caller may see when it reads.
        No cursor: start now. The answer's cursor (sealed) continues with no loss and no repeat; a long poll waits up to `wait`
        seconds for something new, asleep on the change listener (core/api/records/listener.py) rather than asking the database again. A
        long-running transaction holds the stream back until it ends (the window cannot close).
claim   POST /v1/claim {queue, seconds}  -> {item, lease, until, body} or 204 when nothing is claimable
done    POST /v1/done {item, lease, result: {...}}
        Both run as the claiming caller's own identity.
"""

import hashlib
import time

from core.api.records import listener
from core.api.records import sealing
from core.api.request import errors
from core.api.request import time_bound
from core.api.request import transaction

REREAD_S = 0.25  # the shortest gap between two reads of one waiting stream


def _seal(d): return sealing.SEAL.seal("stream", d)


# The cursor is bound to its node list by a digest, never by the list itself. A reader sends the list in `nodes` and the cursor beside it:
# a list sealed inside the cursor would add about 55 characters a node, and the URL would pass an edge's 16 kB limit at about 190 nodes.
# With the digest the cursor stays about 380 characters.
def _nodes_id(nodes): return hashlib.sha256(",".join(str(n) for n in nodes).encode()).hexdigest() if nodes else None


def _events(cn, lo, hi, t, after, nodes, lim):
    """the facts of the window [lo, hi) with id > after, on the nodes given (or all), that cn's caller may see, oldest first"""
    rows = cn.execute("SELECT id, node, body, source, by, at FROM core_stream(%s::numeric, %s::numeric, %s::timestamptz, %s, %s::uuid[], %s)",
                      (lo, hi, t, after, nodes, lim)).fetchall()
    return [{"id": r[0], "node": str(r[1]), "body": r[2], "source": r[3], "by": str(r[4]), "at": r[5].isoformat()} for r in rows]


# The worker reads ONE window of the stream, begun by mark(), once for each automation identity (window(run_as, ...)), so what fires an
# automation is what its own identity may see, never what the operator may see. A mark reads no fact: it is a window's top
# (core_stream_mark, the same for every caller). Neither is a route: only the worker in this process calls them.
def mark(caller):
    """-> (h, t): a new window's top, as stream() reads it"""
    with transaction.tx(caller) as cn: h, t = cn.execute("SELECT h::text, t FROM core_stream_mark()").fetchone()
    return h, t.isoformat()


def window(caller, lo, hi, t, after, nodes, lim):
    """stream()'s read of one window, as caller: the events of [lo, hi) with id > after that caller may see, oldest first, at most lim"""
    with transaction.tx(caller) as cn: return _events(cn, lo, hi, t, after, [transaction.U(x, "nodes") for x in nodes] if nodes else None, lim)


def part(caller, lo, after, upto, nodes, lim):
    """window()'s read of one piece of one transaction, lo: its events with after < id <= upto (upto from cut()) that caller may see,
    oldest first, at most lim"""
    nodes = [transaction.U(x, "nodes") for x in nodes] if nodes else None
    with transaction.tx(caller) as cn:
        rows = cn.execute("SELECT id, node, body, source, by, at FROM core_stream_part(%s::numeric, %s, %s, %s::uuid[], %s)",
                          (lo, after, upto, nodes, lim)).fetchall()
    return [{"id": r[0], "node": str(r[1]), "body": r[2], "source": r[3], "by": str(r[4]), "at": r[5].isoformat()} for r in rows]


def groups_touched(caller, w, after, scopes):
    """for the worker, one read whatever the number of groups -> (whether something that a group's package brought was changed in the window w,
    the ones of scopes that something happened in): core_groups_touched"""
    with transaction.tx(caller) as cn:
        r = cn.execute("SELECT changed, touched::text[] FROM core_groups_touched(%s::numeric, %s::numeric, %s, %s, %s::uuid[])",
                       (w["lo"], w["hi"], after, w.get("upto"), scopes)).fetchone()
    return bool(r[0]), frozenset(r[1] or ())


# One transaction may hold more facts than a statement can read in its bound (an install, an import or an erase of a million records). A
# window [lo, hi) cannot end inside a transaction, so such a window would be read whole on every page. The worker's window may therefore
# begin and end inside one transaction: its place is (transaction, fact id). core_stream_cut finds where a piece ends by the index of
# (tx, id) alone; core_stream_part reads the piece with core_stream's own filter of what the caller may see. Nothing is skipped (a committed
# transaction's facts no longer change) and nothing is read twice (the next piece begins after the last id of this one). The worker does not
# run on a database without these two (NEEDS), or where it may not run them: it says so at its start.
NEEDS = ("core_stream_cut(numeric, bigint, integer)", "core_stream_part(numeric, bigint, bigint, uuid[], integer)",
         "core_group_automations(uuid)", "core_groups_touched(numeric, numeric, bigint, bigint, uuid[])")


def has_needs(cn):
    """False when the database lacks a function of NEEDS or this login may not run it; asked once, at the worker's start"""
    return cn.execute("SELECT coalesce(has_function_privilege(to_regprocedure('core_stream_cut(numeric, bigint, integer)'), 'EXECUTE'), false)"
                      " AND coalesce(has_function_privilege(to_regprocedure('core_stream_part(numeric, bigint, bigint, uuid[], integer)'),"
                      " 'EXECUTE'), false)").fetchone()[0]


def cut(caller, tx, after, lim):
    """the id of the lim-th fact of transaction tx after the fact id `after`, or None when fewer are left: where a piece of it ends"""
    with transaction.tx(caller) as cn: return cn.execute("SELECT core_stream_cut(%s::numeric, %s, %s)", (tx, after, lim)).fetchone()[0]


def top(caller, lo, lim):
    """-> (h, t, more): the top of a window from lo with about lim facts below it, never past now; more = it stopped before now"""
    with transaction.tx(caller) as cn: h, t, more = cn.execute("SELECT h::text, t, more FROM core_stream_top(%s::numeric, %s)", (lo, lim)).fetchone()
    return h, t.isoformat(), more


def _stream_cursor(caller, cur, nodes):
    if cur:
        c = sealing.SEAL.open("stream", cur)
        if not isinstance(c, dict): raise errors.Fail(400, "cursor is not valid (expired by a restart, or not ours)")
        if c.get("who") != caller or c.get("nodes") != _nodes_id(nodes): raise errors.Fail(400, "cursor belongs to another caller or node list")
        return c
    with transaction.tx(caller) as cn: lo, t = cn.execute("SELECT h::text, t FROM core_stream_mark()").fetchone()
    return {"who": caller, "nodes": _nodes_id(nodes), "lo": lo, "t": t.isoformat(), "hi": None, "th": None, "after": 0}


class Reading:
    """one reader of the stream: what it asked, where it is, and one look at a time. It holds nothing between two looks"""
    def __init__(s, caller, q):
        g = lambda k, d=None: (q.get(k) or [d])[0]
        try: s.wait, s.lim = float(g("wait", "0")), int(g("lim", "100"))
        except ValueError as exc: raise errors.Fail(400, "wait and lim are numbers") from exc
        if not (0 <= s.wait <= 25 and 1 <= s.lim <= 1000): raise errors.Fail(400, "wait 0..25, lim 1..1000")
        s.caller, s.nodes = caller, [transaction.U(x, "nodes") for x in g("nodes", "").split(",") if x] or None
        s.at = _stream_cursor(caller, g("cursor"), s.nodes)
        s.end, s.read_at = time.monotonic() + s.wait, 0.0

    def look(s):
        """reads the stream once, as the caller -> the events that came, at most a page of them"""
        c, s.read_at = s.at, time.monotonic()
        with transaction.tx(s.caller) as cn:
            if c["hi"] is None:
                hi, th = cn.execute("SELECT h::text, t FROM core_stream_mark()").fetchone(); c["hi"], c["th"] = hi, th.isoformat()
            ev = _events(cn, c["lo"], c["hi"], c["t"], c["after"], s.nodes, s.lim)
        if len(ev) == s.lim: c["after"] = ev[-1]["id"]                      # the window is bigger than a page: stay in it
        else: c.update(lo=c["hi"], t=c["th"], hi=None, th=None, after=0)    # the window is read to its end: the next one starts there
        return ev

    def over(s): return time.monotonic() >= s.end or time_bound.LEAVING[0]

    def answer(s, ev): return {"events": ev, "cursor": _seal(s.at)}

    def listen(s):
        """registers with the change listener, which names the changes of these nodes, 4 times a second, for the whole process"""
        return listener.ensure(listener.dsn()).register([str(n) for n in s.nodes] if s.nodes else None)


def stream(caller, q):
    """The stream, on the thread that asks. A wait sleeps on the change listener and not on the database: it reads when it arrives, when
    the listener names a change on its nodes, and once more when the wait ends, so a missed tick costs time and never an event.
    A reader over HTTP waits without a thread (core/api/server/waiting.py)."""
    r = Reading(caller, q)
    w = r.listen() if r.wait > 0 else None
    if w is not None: time_bound.long_lived()                               # it waits on purpose, so each look has a bound of its own
    try:
        while True:
            if w is not None: w.ev.clear()                                  # before the read: a wake during it is kept for the next
            ev = r.look()
            if ev or r.over(): return r.answer(ev)
            # a process that stops answers its waits, with no events, instead of cutting them: looked at once a second
            while not (w.ev.wait(max(0.0, min(1.0, r.end - time.monotonic()))) or r.over()): pass
            # at most one look per REREAD_S, however often it is woken: a stream on every node is woken by every write
            time.sleep(max(0.0, min(REREAD_S - (time.monotonic() - r.read_at), r.end - time.monotonic())))
    finally:
        if w is not None: listener.L.unregister(w)
