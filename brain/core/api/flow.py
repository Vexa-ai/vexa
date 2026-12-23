"""brain-api · stream, claim, done (20 Nov 2026). No rule lives here: core_stream filters by core_may_see as the caller
(core/sql/17-stream.sql, window on fact.tx since core/sql/19-fact-tx.sql); core_claim and core_done (core/sql/16-queue.sql) lock, lease and check change rights in the core.

stream  GET /v1/stream?cursor=&nodes=a,b&wait=0..25&lim=1..1000
        Facts (the change record and appended facts) on the nodes given, or on every node, that the caller may see when it reads.
        No cursor: start now. The answer's cursor (sealed) continues with no loss and no repeat; a long poll waits up to `wait`
        seconds for something new, asleep on the change listener (core/api/listen.py) rather than asking the database again. A
        long-running transaction holds the stream back until it ends (the window cannot close).
claim   POST /v1/claim {queue, seconds}  -> {item, lease, until, body} or 204 when nothing is claimable
done    POST /v1/done {item, lease, result: {...}}
        Both run as the claiming caller's own identity. NOT BUILT: the run pass (writes stamped as the work's owner, limited to
        what the owner declared): it waits for identity's seam and a product decision.
"""
import hashlib, json, time

S = None
REREAD_S = 0.25   # the shortest gap between two reads of one waiting stream (the old poll's tick, now a floor, not a rate)


def _seal(d): return S.reads.SEAL.seal("stream", d)


# The cursor is bound to its node list by a digest, never by the list itself (25 Nov): the list sealed
# inside the cursor made it grow ~55 characters a node, so a reader's follow-up ask (the list once in
# `nodes`, again in `cursor`) passed the edge's 16 kB HTTP/2 limit at ~190 nodes and every long poll after the first was reset.
# With the digest the cursor stays ~380 characters, and the URL is the list plus that.
def _nodes_id(nodes): return hashlib.sha256(",".join(str(n) for n in nodes).encode()).hexdigest() if nodes else None


def _events(cn, lo, hi, t, after, nodes, lim):
    """the facts of the window [lo, hi) with id > after, on the nodes given (or all), that cn's caller may see, oldest first"""
    rows = cn.execute("SELECT id, node, body, source, by, at FROM core_stream(%s::numeric, %s::numeric, %s::timestamptz, %s, %s::uuid[], %s)",
                      (lo, hi, t, after, nodes, lim)).fetchall()
    return [{"id": r[0], "node": str(r[1]), "body": r[2], "source": r[3], "by": str(r[4]), "at": r[5].isoformat()} for r in rows]


# Worker identities (28 Nov 2026): the worker reads ONE window of the stream, begun by mark(), once per automation identity
# (window(run_as, ...)), so what fires an automation is what its own identity may see, never what the operator may see. A mark reads
# no fact: it is a window's top (core_stream_mark, the same for every caller). Neither is a route: only the in-process worker calls them.
def mark(caller):
    """-> (h, t): a new window's top, as stream() reads it"""
    with S.tx(caller) as cn: h, t = cn.execute("SELECT h::text, t FROM core_stream_mark()").fetchone()
    return h, t.isoformat()


def window(caller, lo, hi, t, after, nodes, lim):
    """stream()'s read of one window, as caller: the events of [lo, hi) with id > after that caller may see, oldest first, at most lim"""
    with S.tx(caller) as cn: return _events(cn, lo, hi, t, after, [S.U(x, "nodes") for x in nodes] if nodes else None, lim)


def top(caller, lo, lim):
    """-> (h, t, more): the top of a window from lo with about lim facts below it, never past now; more = it stopped before now"""
    with S.tx(caller) as cn: h, t, more = cn.execute("SELECT h::text, t, more FROM core_stream_top(%s::numeric, %s)", (lo, lim)).fetchone()
    return h, t.isoformat(), more


def _stream_cursor(caller, cur, nodes):
    if cur:
        c = S.reads.SEAL.open("stream", cur)
        if not isinstance(c, dict): raise S.Fail(400, "cursor is not valid (expired by a restart, or not ours)")
        if c.get("who") != caller or c.get("nodes") != _nodes_id(nodes): raise S.Fail(400, "cursor belongs to another caller or node list")
        return c
    with S.tx(caller) as cn: lo, t = cn.execute("SELECT h::text, t FROM core_stream_mark()").fetchone()
    return {"who": caller, "nodes": _nodes_id(nodes), "lo": lo, "t": t.isoformat(), "hi": None, "th": None, "after": 0}


def stream(caller, q):
    g = lambda k, d=None: (q.get(k) or [d])[0]
    try: wait, lim = float(g("wait", "0")), int(g("lim", "100"))
    except ValueError as exc: raise S.Fail(400, "wait and lim are numbers") from exc
    if not (0 <= wait <= 25 and 1 <= lim <= 1000): raise S.Fail(400, "wait 0..25, lim 1..1000")
    nodes = [S.U(x, "nodes") for x in g("nodes", "").split(",") if x] or None
    c = _stream_cursor(caller, g("cursor"), nodes)
    end = time.monotonic() + wait
    # A wait sleeps on the change listener (core/api/listen.py), not on the database: it reads once when it arrives,
    # again only when the listener (one query per process, 4 times a second) names a change on its nodes, and once more when the wait
    # ends (the safety net: a missed tick costs latency, never an event). The listener only wakes; every read below is the caller's
    # own, as before.
    w = S.listen.ensure(S.listen.dsn()).register([str(n) for n in nodes] if nodes else None) if wait > 0 else None
    if wait > 0: S.long_lived()                      # C3b: it waits on purpose (up to 25 s), so each read keeps its own bound
    try:
        while True:
            if w is not None: w.ev.clear()                                  # before the read: a wake during it is kept for the next
            t_read = time.monotonic()
            with S.tx(caller) as cn:
                if c["hi"] is None:
                    hi, th = cn.execute("SELECT h::text, t FROM core_stream_mark()").fetchone(); c["hi"], c["th"] = hi, th.isoformat()
                ev = _events(cn, c["lo"], c["hi"], c["t"], c["after"], nodes, lim)
            if len(ev) == lim: c["after"] = ev[-1]["id"]                        # the window is bigger than a page: stay in it
            else: c.update(lo=c["hi"], t=c["th"], hi=None, th=None, after=0)    # the window is drained: the next one starts at its top
            left = end - time.monotonic()
            if ev or left <= 0 or S.LEAVING[0]: return {"events": ev, "cursor": _seal(c)}
            # term-exit: a stopping process answers its waits (no events, the cursor) instead of being cut in them: looked at once a second
            while not (w.ev.wait(max(0.0, min(1.0, end - time.monotonic()))) or S.LEAVING[0] or time.monotonic() >= end): pass
            # at most one read per REREAD_S per waiting request, however often it is woken (review A2: a stream on every node is
            # woken by every write, also by writes it may not see); the first wake after a quiet spell reads at once
            time.sleep(max(0.0, min(REREAD_S - (time.monotonic() - t_read), end - time.monotonic())))
    finally:
        if w is not None: S.listen.L.unregister(w)


def claim(caller, a, rid=None, dry=False):
    qn = S.U(a.get("queue"), "queue"); sec = a.get("seconds")
    if isinstance(sec, bool) or not isinstance(sec, int) or not 1 <= sec <= 3600:
        raise S.Fail(400, "seconds is a whole number from 1 to 3600")
    def took(c):
        r = c.execute("SELECT item, lease, until FROM core_claim(%s, %s)", (qn, a.get("seconds"))).fetchone()
        return {"item": str(r[0]), "lease": str(r[1]), "until": r[2].isoformat()} if r else None
    try: r = S.once(caller, took, rid, dry, a)
    except S.psycopg.Error as e: raise S.db_fail(e, caller, [qn]) from e
    if not r: return None
    item = S.get_node(caller, r["item"])
    return dict(r, body=item["body"], rev=item["rev"])


def done(caller, a, rid=None, dry=False):
    item, lease = S.U(a.get("item"), "item"), S.U(a.get("lease"), "lease")
    if a.get("result") is not None and not isinstance(a.get("result"), dict): raise S.Fail(400, "result is a JSON object")
    def fin(c):
        c.execute("SELECT core_done(%s, %s, %s::jsonb)", (item, lease, json.dumps(a.get("result") or {})))
        return {"item": item, "done": True}
    try: return S.once(caller, fin, rid, dry, a)
    except S.psycopg.Error as e: raise S.db_fail(e, caller, [item]) from e


def release(caller, a):
    """release-claims (step 75): give back an item the caller claimed and has not started (core_release, core/sql/74-release.sql): its
    lease runs out now, so any worker claims it on its next call. No route: the worker calls it in its own process when it stops.
    -> {item, released}; released is false when the lease is no longer the caller's live lease on an open item (nothing written)"""
    item, lease = S.U(a.get("item"), "item"), S.U(a.get("lease"), "lease")
    def give(c): return {"item": item, "released": bool(c.execute("SELECT core_release(%s, %s)", (item, lease)).fetchone()[0])}
    try: return S.once(caller, give, None, False, a)
    except S.psycopg.Error as e: raise S.db_fail(e, caller, [item]) from e
