"""One record or several, with their links and facts, read as the caller."""

import copy
import hashlib
import hmac
import json
import sys
import time

from core.api.records import above
from core.api.records import answer_size
from core.api.records import budget
from core.api.records import keys as records_keys
from core.api.records import kinds as records_kinds
from core.api.records import life
from core.api.records import limits
from core.api.records import writers
from core.api.request import context
from core.api.request import errors
from core.api.request import query
from core.api.request import transaction

LIST = "SELECT n.id, left(n.body, 200) FROM node n WHERE n.id IN (SELECT core_list(%(c)s, %(lim)s)) ORDER BY n.id DESC"


def body_text(b):
    if b is None: raise errors.Fail(400, "body is required")
    if isinstance(b, str):                       # the exact text of a JSON object (seeds keep their file's text): stored as given
        try: ok = isinstance(json.loads(b), dict)
        except ValueError: ok = False
        if ok: return b
    if not isinstance(b, dict): raise errors.Fail(400, "a node body is a JSON object")
    return json.dumps(b, separators=(",", ":"))


# ---- reads ---------------------------------------------------------------------------------------------------------------
FACTS_MAX, LINKS_MAX = 200, 1000
NODE_FACTS = """SELECT coalesce(json_agg(f), '[]') FROM (SELECT id, body, source, by, at FROM fact
  WHERE node = %(n)s AND (%(before)s::bigint IS NULL OR id < %(before)s) AND (%(kinds)s::text[] IS NULL OR body->>'kind' = ANY (%(kinds)s))
  ORDER BY id DESC LIMIT %(flim)s) f"""
# The other ends are checked in one call, core_may_see_any (core_may_see's rule on each id, the caller's side worked out once), not
# core_may_see once per link. The call sits in a scalar subquery, so it runs once per read; IN (SELECT unnest(f(...))) would run it for
# every link row.
NODE_LINKS = """WITH a AS MATERIALIZED (
    SELECT l.dst AS id, l.kind, 'out' AS dir FROM link l WHERE l.src = %(n)s AND l.kind >= 100 AND (%(lk)s::int IS NULL OR l.kind = %(lk)s)
    UNION ALL
    SELECT l.src, l.kind, 'in' FROM link l WHERE l.dst = %(n)s AND l.kind >= 100 AND (%(lk)s::int IS NULL OR l.kind = %(lk)s))
  SELECT coalesce(json_agg(x ORDER BY x.dir DESC, x.kind, x.id), '[]') FROM (SELECT * FROM (
    SELECT a.id, a.kind, a.dir FROM a WHERE a.id IN (SELECT s.id FROM unnest((SELECT core_may_see_any(ARRAY(SELECT DISTINCT a.id FROM a)))) AS s(id))) y
  WHERE (%(ek)s::text[] IS NULL OR (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb') THEN e.body::jsonb->>'kind' END
                                    FROM node e WHERE e.id = y.id) = ANY (%(ek)s::text[]))
    AND (%(la)s::text IS NULL OR y.dir < %(la_dir)s::text OR (y.dir = %(la_dir)s::text AND (y.kind, y.id) > (%(la_kind)s::smallint, %(la_id)s::uuid)))
  ORDER BY y.dir DESC, y.kind, y.id LIMIT %(llim)s) x"""
# The same rows in the same order from core_link_list, which reads one window of the node's links from their index and checks only those
# linked nodes, instead of every link through the walls (a node may have thousands of links). NODE_LINKS serves a database without it.
NODE_LINKS_WINDOW = """SELECT coalesce(json_agg(json_strip_nulls(json_build_object('id', x.id, 'kind', x.kind, 'dir', x.dir, 'until', x.until,
  'by', x.by, 'at', x.at, 'readable', x.readable, 'ended', CASE WHEN core_ended_at(x.id) IS NOT NULL THEN true END)) ORDER BY x.o), '[]')
  FROM core_link_list(%(n)s, %(lk)s::int, %(ek)s::text[], %(la_dir)s::text, %(la_kind)s::smallint, %(la_id)s::uuid, %(llim)s, %(lend)s)
       WITH ORDINALITY AS x(id, kind, dir, until, by, at, readable, o)"""
LINKS_WINDOW = False  # the database has core_link_list (looked up per read until true; once true, stays)
# ends=1: each listed link carries its other end's node, read in the same transaction under the same check (core_may_see): an end
# the caller may not see is never listed (as without ends), and one that stops being visible between the two reads comes back
# as node null, never its body. ENDS_MAX bounds one answer's ends and ENDS_BYTES their bodies together:
# past ENDS_BYTES (in id order) an end carries no `node`, only node_too_large: true, and is read on its own.
NODE_ENDS = """SELECT v.id, CASE WHEN sum(octet_length(v.body)) OVER (ORDER BY v.id) <= %(cap)s THEN v.body END, v.rev, v.by, v.at FROM node v
  WHERE v.id = ANY ((SELECT core_may_see_any(%(ids)s::uuid[]))::uuid[])"""
# the newest fact of the asked kinds of each end kept whole (never of a node_too_large end), with its size; same transaction
LAST_FACTS = """SELECT v.id, lf.f, octet_length(lf.f::text) FROM unnest(%(ids)s::uuid[]) AS v(id) CROSS JOIN LATERAL
    (SELECT json_build_object('id', f.id, 'body', f.body, 'source', f.source, 'by', f.by, 'at', f.at) AS f
       FROM (SELECT id, body, source, by, at FROM fact WHERE node = v.id ORDER BY id DESC LIMIT %(lfscan)s) f
      WHERE f.body->>'kind' = ANY (%(lfk)s::text[]) ORDER BY f.id DESC LIMIT 1) lf ORDER BY v.id"""
ENDS_MAX, ENDS_DEFAULT, ENDS_BYTES = 500, 200, 8 << 20
# The same rows from core_last_facts, which judges the fact wall once per end (one core_may_change) instead of once per scanned fact.
# LAST_FACTS serves a database without it.
LAST_FACTS_FN = """SELECT x.node, json_build_object('id', x.id, 'body', x.body, 'source', x.source, 'by', x.by, 'at', x.at),
    octet_length(json_build_object('id', x.id, 'body', x.body, 'source', x.source, 'by', x.by, 'at', x.at)::text)
  FROM core_last_facts(%(ids)s::uuid[], %(lfk)s::text[], %(lfscan)s) x ORDER BY x.node"""
LAST_FACTS_ONE = False  # the database has core_last_facts (looked up per read until true; once true, stays)
# last_fact_kinds=A,B (with ends=1): each end also carries `last_fact`, its newest fact whose body.kind is one of them, among its
# LAST_FACT_SCAN newest facts (the facts the caller may see: the fact table's row policy applies, as for `facts`), or null. Its
# bytes count toward the same ENDS_BYTES as the end bodies: past them an end carries last_fact_too_large: true instead. The
# kinds are the caller's words: the core names none (a reader asks for the kinds that mean "moved" to it).
LAST_FACT_SCAN = 200                # = FACTS_MAX: never more facts examined per end than one facts read
NODE_METER = "SELECT coalesce(json_agg(json_build_object('key', key, 'used', used, 'limit', lim) ORDER BY key), '[]') FROM meter WHERE node = %(n)s"
# The head and the fact page in one call (core_node_page: the node's two access answers worked out once, its facts read newest first from
# fact_pkey), and the ends with their last facts in one call (core_node_ends: each end judged once). The same rows as the reads above,
# which serve a database without these functions. PAGE_FNS: looked up once per process.
NODE_PAGE = "SELECT id, body, rev, by, at, can_change, facts FROM core_node_page(%(n)s, %(before)s::bigint, %(kinds)s::text[], %(flim)s)"
NODE_ENDS_FN = """SELECT id, body, rev, by, at, last_fact, last_size FROM core_node_ends(%(ids)s::uuid[], %(cap)s, %(lfk)s::text[], %(lfscan)s)"""
NODE_FILED = "SELECT coalesce(json_agg(json_build_object('dst', f.dst, 'by', f.by) ORDER BY f.at, f.dst), '[]') FROM link f WHERE f.src = %(n)s AND f.kind = 5"
NODE_REST = ("SELECT (SELECT coalesce(json_agg(json_build_object('dst', g.dst, 'holder', g.holder, 'kind', g.kind, 'until', g.until, 'by', g.by,"  # nosec B608: constant SQL text; values go as %(name)s args
             " 'at', g.at, 'readable', g.readable, 'holder_ended', g.holder_ended) ORDER BY g.o), '[]') FROM core_grant_list(%(n)s, %(gvia)s, %(gend)s, %(ga_dst)s::uuid,"
             " %(ga_holder)s::uuid, %(ga_kind)s::smallint, %(glim)s) WITH ORDINALITY AS g(dst, holder, kind, until, by, at, readable, holder_ended, o)),"
             " (" + NODE_METER + "),"  # nosec B608: constant SQL text; values go as %(name)s args
             " (" + NODE_FILED + "),"  # nosec B608: constant SQL text; values go as %(name)s args
             " (SELECT coalesce(json_agg(json_build_object('kind', h.kind, 'holder_kind', h.holder_kind, 'count', h.n) ORDER BY h.kind, h.holder_kind), '[]')"
             " FROM core_grant_hidden(%(n)s, %(gvia)s, %(gend)s) h),"
             " core_ended_at(%(n)s)")                                           # when the node was ended, else NULL (node_end's wall applies)
# The read's first statement is all of these at once, on core_node_page; it needs core_link_list, core_grant_list and core_grant_hidden
# (/readyz answers 503 on a database without them); meter and filed_in are plain reads as core_app.
NODE_ONE = ("SELECT p.id, p.body, p.rev, p.by, p.at, p.can_change, p.facts, (" + NODE_LINKS_WINDOW + "),"  # nosec B608: constant SQL text; values go as %(name)s args
            + NODE_REST[len("SELECT"):] + " FROM core_node_page(%(n)s, %(before)s::bigint, %(kinds)s::text[], %(flim)s) p")
# get_nodes reads all its nodes in ONE statement. core_nodes_read answers NODE_ONE's columns for every id the caller may see, the caller's
# side worked out once and all ids judged in one core_access call; meter and filed_in are plain reads as core_app, as in NODE_ONE.
# core_nodes_far: the far nodes (the query's =1) of all those nodes in one call.
NODES_READ = ("SELECT p.id, p.body, p.rev, p.by, p.at, p.can_change, p.facts, p.links, p.grants, (" + NODE_METER.replace("%(n)s", "p.id") + "), ("  # nosec B608: constant SQL text; values go as %(name)s args
              + NODE_FILED.replace("%(n)s", "p.id") + "), p.grants_hidden, p.ended"
              " FROM core_nodes_read(%(ids)s::uuid[], %(before)s::bigint, %(kinds)s::text[], %(flim)s::int, %(lk)s::int, %(ek)s::text[], %(la_dir)s::text,"
              " %(la_kind)s::smallint, %(la_id)s::uuid, %(llim)s::int, %(lend)s::boolean, %(gvia)s::boolean, %(gend)s::boolean, %(ga_dst)s::uuid,"
              " %(ga_holder)s::uuid, %(ga_kind)s::smallint, %(glim)s::int) p")
NODES_FAR = """SELECT node, id, body, rev, by, at, last_fact, last_size FROM core_nodes_far(%(nodes)s::uuid[], %(far)s::uuid[], %(cap)s::bigint, %(lfk)s::text[], %(lfscan)s::int)"""
NODES_FN = None  # the database has core_nodes_read and core_nodes_far (looked up once per process; without them: one NODE_ONE per id)
PAGE_FNS = None


def node_bounds(nid, caller=None):
    """(get_bytes, grants_read) for a node read. While the operator's Limits record is unreadable every read refuses (503), except the
    operator's read of that record itself: it is how the record is repaired, so it is answered without the record's bounds (no byte cap
    from it, no grants piece). (None, None) then."""
    try: return budget.limit("get_bytes"), budget.limit("grants_read")
    except errors.Fail as e:
        if e.status != 503 or e.extra.get("reason") or str(nid) != records_keys.sid(limits.KEY) or str(caller) != records_keys.OPERATOR: raise   # the operator only
        return None, None


HEAD = ("id", "rev", "by", "at", "can_change", "vouched", "ended", "now")   # always answered: which node, at which rev, its end and present


def get_node(caller, nid, q=None):
    """get node (GET /v1/node/<id>, shared/contracts/api.v1):
    meter    every meter on the node (key, used, limit), read under the node's own check (the gate's wall);
    paging   facts newest first: facts_limit (1..200, default 50), facts_before=<fact id>, fact_kinds=a,b (body.kind);
             links ordered out before in, then kind, then id: links_limit (1..1000, default 1000), link_kind=<n>,
             links_after=<the links_next of the previous page>. facts_next / links_next: the cursor of the next page, or null.
    ends     ends=1: each link also carries `node`, its other end ({id, body, rev, by, at, vouched}), checked like GET /v1/node/<end>;
             links_limit is then 1..500 (default 200); past 8 MiB of end bodies in one answer an end carries node_too_large: true
             instead of `node`. ends_kinds=A,B lists only links whose other end's body.kind is one of them.
             last_fact_kinds=A,B (only with ends=1, up to 20): each end's `node` also carries `last_fact`, its newest fact
             ({id, body, source, by, at}) of one of those body.kinds among its newest LAST_FACT_SCAN the caller may see, or null;
             past ENDS_BYTES (end bodies and these facts together) last_fact_too_large: true instead.
    pieces   include=a,b of PIECES (default all); the head (HEAD) always comes. fields=a,b: only those top-level fields of a JSON object
             body, each whole. body_from=<n> (with one field in fields): that field's text from character n, with body_next.
    bytes    max_bytes (1..get_bytes, default get_bytes; the tool door: tool_get_bytes) counts the head and every piece (fit); left_out
             names each cut, with the cursor to read on, and comes on top."""
    n = _node_q(caller, nid, q)
    with transaction.tx(caller) as c:
        d = _node_read(c, n)
        if d is not None: d["now"] = life.now_of(c, [nid]).get(str(nid))
    if d is None: raise errors.Fail(404, "not found", id=nid)
    return _node_done(n, d)


def _node_q(caller, nid, q):
    """get_node's query, checked and read into what _node_read and _node_done need (no database: a bad query is refused before any read)"""
    q = dict(q or {})
    inc = set(query.names(q, "include", answer_size.PIECES) or answer_size.PIECES); fields = query.names(q, "fields"); body_from = query.number(q, "body_from", 0, 1 << 31, 0)
    if fields or body_from: inc.add("body")                             # fields and body_from read the body: it comes with them
    for k, piece in (("facts_limit", "facts"), ("links_limit", "links")):
        if str(q.get(k, [None])[0]).strip() == "0": inc.discard(piece); q.pop(k)   # 0: none of that piece, not an error
    if body_from and len(fields) != 1: raise errors.Fail(400, "body_from reads the one field named in fields")
    most, top = node_bounds(nid, caller)
    if most is None: inc.discard("grants"); most = sys.maxsize  # the unreadable Limits record itself, read to repair it
    room = query.number(q, "max_bytes", 1, most, most)
    ends = q.get("ends", [None])[0]
    if ends not in (None, "", "0", "1"): raise errors.Fail(400, "ends is 1 or 0")
    ends = ends == "1"
    flim = query.number(q, "facts_limit", 1, FACTS_MAX, 50) if "facts" in inc else 1  # core_node_page answers no node at 0: one fact is read, and fit drops it
    llim = query.number(q, "links_limit", 1, ENDS_MAX, ENDS_DEFAULT) if ends else query.number(q, "links_limit", 1, LINKS_MAX, LINKS_MAX)
    ek = [k for k in (q.get("ends_kinds", [""])[0] or "").split(",") if k] or None
    if ek and (len(ek) > 20 or any(len(k) > 100 for k in ek)): raise errors.Fail(400, "ends_kinds: at most 20 kinds of at most 100 characters")
    lfk = [k for k in (q.get("last_fact_kinds", [""])[0] or "").split(",") if k] or None
    if lfk and (len(lfk) > 20 or any(len(k) > 100 for k in lfk)): raise errors.Fail(400, "last_fact_kinds: at most 20 kinds of at most 100 characters")
    if lfk and not ends: raise errors.Fail(400, "last_fact_kinds needs ends=1")
    if "links" not in inc: llim = 0  # the window reads nothing at 0 (core_link_list)
    before = query.number(q, "facts_before", 1, 2**62, None); lk = q.get("link_kind", [None])[0]
    lk = records_kinds.kind_of(lk) if lk not in (None, "") else None
    lend, gvia, gend, gone = query.flag(q, "links_ended"), query.flag(q, "grants_via"), query.flag(q, "grants_ended"), query.flag(q, "ended")
    glim = query.number(q, "grants_limit", 1, top, top) if "grants" in inc else 0   # core_grant_list reads none at 0
    ga = q.get("grants_after", [None])[0] or None; ga_dst = ga_holder = ga_kind = None
    if ga:
        try: ga_dst, ga_holder, ga_kind = ga.split(":"); ga_dst, ga_holder, ga_kind = transaction.U(ga_dst), transaction.U(ga_holder), int(ga_kind); assert ga_kind in (2, 3)
        except Exception as exc: raise errors.Fail(400, "grants_after is the grants_next of a previous answer") from exc
    kinds = [k for k in (q.get("fact_kinds", [""])[0] or "").split(",") if k] or None
    la = q.get("links_after", [None])[0] or None; la_dir = la_kind = la_id = None
    if la:
        try: la_dir, la_kind, la_id = la.split(":"); la_kind = int(la_kind); la_id = transaction.U(la_id); assert la_dir in ("in", "out")
        except Exception as exc: raise errors.Fail(400, "links_after is the links_next of a previous answer") from exc
    a = {"n": nid, "before": before, "kinds": kinds, "flim": flim, "lk": lk, "la": la, "la_dir": la_dir, "la_kind": la_kind,
         "la_id": la_id, "llim": llim, "ek": ek, "lend": lend, "gvia": gvia, "gend": gend, "ga_dst": ga_dst, "ga_holder": ga_holder,
         "ga_kind": ga_kind, "glim": glim}
    return {"inc": inc, "fields": fields, "body_from": body_from, "room": room, "far": ends, "flim": flim, "llim": llim, "lfk": lfk, "gone": gone, "glim": glim, "a": a}


def _node_head(r):
    """NODE_ONE's (or NODES_READ's) answer for one node -> its dict before the far nodes and _node_done"""
    d = dict(zip(["id", "body", "rev", "by", "at", "can_change", "facts", "links", "grants", "meter"], r[:10], strict=False))
    d["filed_in"] = [{"dst": str(x["dst"]), "by": str(x["by"])} for x in r[10]]; d["grants_hidden"] = r[11]
    if r[12]: d["ended"] = {"at": r[12].isoformat()}          # the end time (core_ended_at), on an ended node only
    return d


def _nodes_read(c, qs, ids):
    """get_nodes's read of all its ids inside the caller's transaction c: {id: what _node_read answers of it}, in two statements
    whatever the number of ids (NODES_READ, and NODES_FAR for the far nodes), or None when this database lacks their functions or the
    ids' queries differ in more than the id (they never do from get_nodes: one query for all), so the caller reads one by one"""
    global NODES_FN
    if NODES_FN is None:
        NODES_FN = c.execute("SELECT to_regprocedure('core_nodes_read(uuid[],bigint,text[],int,int,text[],text,smallint,uuid,int,boolean,boolean,boolean,uuid,uuid,smallint,int)') IS NOT NULL"
                             " AND to_regprocedure('core_nodes_far(uuid[],uuid[],bigint,text[],int)') IS NOT NULL").fetchone()[0]
    if not NODES_FN or not ids: return None
    a0, lfk, far = qs[ids[0]]["a"], qs[ids[0]]["lfk"], qs[ids[0]]["far"]
    if any({k: v for k, v in qs[i]["a"].items() if k != "n"} != {k: v for k, v in a0.items() if k != "n"} or qs[i]["lfk"] != lfk or qs[i]["far"] != far
           for i in ids): return None
    got = {i: None for i in ids}
    by = {}
    for r in c.execute(NODES_READ, dict(a0, ids=[str(i) for i in ids])).fetchall(): by[str(r[0])] = _node_head(r)
    for i in ids: got[i] = by.get(str(i))
    if far:
        pairs = [(str(i), e) for i in ids if got[i] and got[i]["links"] for e in {x["id"]: 1 for x in got[i]["links"]}]
        fr = {}
        if pairs:
            for r in c.execute(NODES_FAR, {"nodes": [p[0] for p in pairs], "far": [p[1] for p in pairs], "cap": ENDS_BYTES, "lfk": lfk,
                                            "lfscan": LAST_FACT_SCAN}).fetchall():
                fr.setdefault(str(r[0]), []).append(r[1:])
        for i in ids:
            if got[i]: _node_far(c, got[i], lfk, fr.get(str(i), []))
    return got


def audience_allows(c, sources, targets, personal):
    """Only the database has the full grant graph. Require a positive answer."""
    return c.execute("SELECT core_audience_allows(%s::uuid[], %s::uuid[], %s)",
                     (sorted(sources), sorted(targets), personal)).fetchone()[0] is True


def _node_read(c, n):
    """one node's read inside the caller's transaction c, as _node_q set it up: its answer before _node_done, or None when the caller
    may not see it (a miss raises nothing inside c, so the transaction closes the normal way and keeps its prepared statements)"""
    global LINKS_WINDOW, PAGE_FNS
    a, lfk, far = n["a"], n["lfk"], n["far"]   # far: each link's other node read too (the query's =1)
    r = None
    if PAGE_FNS is None:  # core_node_page and core_node_ends (looked up once per process; a database without them is read by the statements above)
        PAGE_FNS = c.execute("SELECT to_regprocedure('core_node_page(uuid,bigint,text[],int)') IS NOT NULL").fetchone()[0]
    if PAGE_FNS:   # the head, the fact page, the links window, grants, meter and filed_in in ONE statement (one round trip, one snapshot)
        r = c.execute(NODE_ONE, a).fetchone()
        if r: d = _node_head(r)
    else:
        r = c.execute("SELECT v.id, v.body, v.rev, v.by, v.at, core_may_change(v.id) FROM node v WHERE v.id = %(n)s AND core_may_see(v.id)", a).fetchone()
        if r:
            d = dict(zip(["id", "body", "rev", "by", "at", "can_change"], r, strict=False))
            d["facts"] = c.execute(NODE_FACTS, a).fetchone()[0]
    # A miss leaves the transaction the normal way (nothing was written). A Fail raised inside it would roll it back, and psycopg answers
    # every rollback with DEALLOCATE ALL: each 404 would drop the connection's prepared statements, and the next reads on it would
    # prepare the walls' statements from scratch. Many node reads are 404s.
    if r and not PAGE_FNS:
        if not LINKS_WINDOW:
            LINKS_WINDOW = c.execute("SELECT to_regprocedure('core_link_list(uuid,int,text[],text,smallint,uuid,int,boolean)') IS NOT NULL").fetchone()[0]
        d["links"] = c.execute(NODE_LINKS_WINDOW if LINKS_WINDOW else NODE_LINKS, a).fetchone()[0]
        # grants, meter and the `in` links out (those the caller may see; its creator sees every one, whoever wrote it) in one
        # statement, read as core_app under the walls: one round trip, one snapshot
        d["grants"], d["meter"], fi, d["grants_hidden"], e = c.execute(NODE_REST, a).fetchone()
        if e: d["ended"] = {"at": e.isoformat()}                      # as above
        d["filed_in"] = [{"dst": str(x["dst"]), "by": str(x["by"])} for x in fi]
    if r and far: _node_far(c, d, lfk)
    return d if r else None


def _node_far(c, d, lfk, fr=None):
    """far (the query's =1): each listed link carries its other node (and with lfk its last fact) in d["links"]. fr: those far nodes as
    core_nodes_far answers them for this node (get_nodes's one call for all its nodes); None: read here"""
    global LAST_FACTS_ONE
    if not d["links"]: return
    got = {}
    big = set()
    used = 0
    if fr is not None or PAGE_FNS:  # the ends and their last facts in one call, each end judged once (core_access)
        lfs = {}
        if fr is None:
            fr = c.execute(NODE_ENDS_FN, {"ids": list({x["id"] for x in d["links"]}), "cap": ENDS_BYTES, "lfk": lfk, "lfscan": LAST_FACT_SCAN}).fetchall()
        for i, b, rv, by, at, lf, n in fr:
            if b is None: big.add(str(i)); continue
            got[str(i)] = {"id": str(i), "body": b, "rev": rv, "by": str(by), "at": at.isoformat()}; used += len(b.encode())
            if lf is not None: lfs[str(i)] = (lf, n)
        lrows = [(i, lfs[i][0], lfs[i][1]) for i in sorted(lfs)] if lfk and got else []
    else:
        for i, b, rv, by, at in c.execute(NODE_ENDS, {"ids": list({x["id"] for x in d["links"]}), "cap": ENDS_BYTES}).fetchall():
            if b is None: big.add(str(i)); continue
            got[str(i)] = {"id": str(i), "body": b, "rev": rv, "by": str(by), "at": at.isoformat()}; used += len(b.encode())
        lrows = []
        if lfk and got:
            if not LAST_FACTS_ONE:
                LAST_FACTS_ONE = c.execute("SELECT to_regprocedure('core_last_facts(uuid[],text[],int)') IS NOT NULL").fetchone()[0]
            lrows = c.execute(LAST_FACTS_FN if LAST_FACTS_ONE else LAST_FACTS, {"ids": sorted(got), "lfk": lfk, "lfscan": LAST_FACT_SCAN}).fetchall()
    if lfk and got:
        for e in got.values(): e["last_fact"] = None
        for i, lf, n in lrows:
            e = got[str(i)]
            if used + n <= ENDS_BYTES: e["last_fact"] = lf; used += n
            else: del e["last_fact"]; e["last_fact_too_large"] = True
    for x in d["links"]:
        if str(x["id"]) in big: x["node_too_large"] = True
        else: x["node"] = got.get(str(x["id"]))


def _node_done(n, d):
    """a read node's answer, after its transaction gave the connection back (vouches may open its own on a cache miss)"""
    inc, fields, body_from, room, flim, llim, gone, glim = (n[k] for k in ("inc", "fields", "body_from", "room", "flim", "llim", "gone", "glim"))
    # op_writer opens its own transaction on a cache miss, so it runs only after this one has given its connection back: a request never
    # holds one pooled connection while it waits for a second (else a small pool is held whole by requests that all wait)
    d["vouched"] = writers.vouches(d["by"])  # content the operator stands behind at its current revision
    for x in d["links"]:
        if x.get("node"): x["node"]["vouched"] = writers.vouches(x["node"]["by"])
    d["facts_next"] = d["facts"][-1]["id"] if len(d["facts"]) == flim else None
    d["links_next"] = ("%s:%s:%s" % (d["links"][-1]["dir"], d["links"][-1]["kind"], d["links"][-1]["id"])) if llim and len(d["links"]) == llim else None
    if not gone: d["links"] = [x for x in d["links"] if not x.get("ended")]   # links to ended nodes only with ended=1; the cursor above came first
    d["grants_next"] = ("%s:%s:%s" % (d["grants"][-1]["dst"], d["grants"][-1]["holder"], d["grants"][-1]["kind"])) if glim and len(d["grants"]) == glim else None
    for x in d["links"] + d["grants"] + d["grants_hidden"]: x["kind"] = records_kinds.KIND_NAMES.get(x["kind"], x["kind"])   # after the cursors: they parse numbers
    d["id"], d["by"], d["at"] = str(d["id"]), str(d["by"]), d["at"].isoformat()
    d = answer_size.fit(d, inc, fields, body_from, room)
    return d


def get_revision(caller, nid, rev, q=None):
    """the node's body as it was at revision rev: core_body_at rebuilds it from the node's edit records, newest first, each
    undo checked by its record's hash. Change holders only, as for the records themselves; anyone else gets 404, as missing.
    410 not_kept: the records keep no text for that revision; sha256 still names it when a record carries its hash.
    q, the tool door's: fields, body_from and max_bytes as get_node reads them; the body is cut to that room by fit_body,
    and left_out names the cut. No q (the REST door, the worker): the whole body."""
    r = query.number({"rev": [str(rev)]}, "rev", 1, 2**31 - 1, None)
    if q is not None:
        fields = query.names(q, "fields"); body_from = query.number(q, "body_from", 0, 1 << 31, 0); most = budget.limit("get_bytes")
        if body_from and len(fields) != 1: raise errors.Fail(400, "body_from reads the one field named in fields")
        room = query.number(q, "max_bytes", 1, most, most)
    with transaction.tx(caller) as c:
        got = c.execute("SELECT b, h FROM core_body_at(%s, %s)", (nid, r)).fetchone()
    if got is None: raise errors.Fail(404, "not found", id=nid, reason="not_found")
    if got[0] is None: raise errors.Fail(410, "revision %d is not kept" % r, id=nid, rev=r, sha256=got[1], reason="not_kept")
    if q is None: return {"id": nid, "rev": r, "body": got[0], "sha256": got[1]}
    d = {"id": nid, "rev": r, "sha256": got[1]}
    b, e = answer_size.fit_body(got[0], fields, body_from, room - answer_size.answer_bytes(d))
    d.update(b)
    if e: d["left_out"] = [e]
    return d


NODES_MAX, NODES_ENDS_MAX, NODES_SECONDS = 50, 20, 20


def id_list(text):
    """get_nodes' ids: comma-separated text, or a JSON array of ids (as text); spaces around each id dropped"""
    text = text or ""
    if isinstance(text, str) and text.strip().startswith("["):
        try: v = json.loads(text)
        except ValueError as exc: raise errors.Fail(400, "ids: comma-separated ids, or a JSON array of ids") from exc
        if not (isinstance(v, list) and all(isinstance(x, str) for x in v)): raise errors.Fail(400, "ids: a JSON array of ids as text")
        return [x.strip() for x in v if x.strip()]
    return [k.strip() for k in str(text).split(",") if k.strip()]


def get_nodes(caller, q=None):
    """get nodes: GET /v1/nodes?ids=a,b,... answers {nodes, missing}: for each id, in the order asked, exactly what
    GET /v1/node/<id> answers that caller with the same query (each under its own check, all in one transaction: one snapshot, one
    pooled connection, so a first load is one request and one transaction, not one per record). An id the caller may not see is in
    `missing`, exactly like one that does not exist (as the 404 of the one-node read: nothing tells the two apart). At most NODES_MAX
    ids, NODES_ENDS_MAX
    with ends=1 (each end read carries up to 8 MiB); a repeated id is read once. Each node is read with the room max_bytes still has
    (fit); once a node comes back cut, the room is used, or NODES_SECONDS pass, the remaining ids are not read and come back in
    `unread`, in the order asked, to ask again. key=<key> (repeated) instead of ids: the nodes those keys name (key_ids, with `of` or
    `space`); `missing` and `unread` then list keys, and each node carries its `key`; two keys that name one record (an alias and
    the record's own key) each get their own entry, the record read once. Missing ids count toward max_bytes; unread, like
    left_out, comes on top."""
    q = q or {}
    raw, keys = id_list(q.get("ids", [""])[0]), [str(k) for k in q.get("key", []) if k]
    if bool(raw) == bool(keys): raise errors.Fail(400, "ids (comma-separated) or key (repeated), one of them")
    if keys:                                                           # (id, key) for each key asked, a repeated key once
        keys = list(dict.fromkeys(keys))
        order = list(zip(records_keys.key_ids(caller, keys, q.get("of", [None])[0], q.get("space", [None])[0]), keys, strict=False))
    else: order = [(i, None) for i in dict.fromkeys(transaction.U(k, "ids") for k in raw)]
    ids = list(dict.fromkeys(i for i, _ in order))                     # each record read once, whatever keys name it
    cap = NODES_ENDS_MAX if q.get("ends", [None])[0] == "1" else NODES_MAX
    if len(order) > cap: raise errors.Fail(400, "ids: at most %d (%s)" % (cap, "with ends=1" if cap == NODES_ENDS_MAX else "per request"))
    most = budget.limit("get_bytes"); room = query.number(q, "max_bytes", 1, most, most) - answer_size.answer_bytes({"nodes": [], "missing": []})
    one = {k: v for k, v in q.items() if k not in ("ids", "key", "of", "space", "max_bytes")}
    nodes, missing, cut, t0 = [], [], False, time.monotonic()
    def rest(k): return {"nodes": nodes, "missing": missing, "unread": [ky if keys else str(i) for i, ky in order[k:]]}
    # Every id is read in ONE transaction (one pooled connection, one caller set, one snapshot), not in one each: a transaction costs a
    # checkout, BEGIN, set_config and COMMIT around each read. The query is checked for every id before any read; the answers are then
    # fitted in order, so the room for the whole answer cuts the same places however they were read.
    qs = {i: _node_q(caller, i, dict(one)) for i in ids}
    got = {}
    with transaction.tx(caller) as c:
        # every id in one statement (the caller's side once, all ids judged together), the far nodes of all of them in one more
        many = _nodes_read(c, qs, ids)
        if many is not None: got = many
        else:
            for k, i in enumerate(ids):
                if k and time.monotonic() - t0 > NODES_SECONDS: break      # past NODES_SECONDS: the rest is not read
                got[i] = _node_read(c, qs[i])
        # the present of all of them in one statement: a row by key for each, not a read of each one's history
        now = life.now_of(c, [i for i in got if got[i]])
        for i in got:
            if got[i]: got[i]["now"] = now.get(str(i))
    twice = {i for i in ids if sum(1 for j, _ in order if j == i) > 1}    # read once, answered under each of its keys
    for k, (i, ky) in enumerate(order):
        kb = answer_size.entry_bytes("key", ky) if keys else 0                      # the node's key, counted in its room
        if (k and room - kb <= 0) or cut or i not in got or time.monotonic() - t0 > NODES_SECONDS: return rest(k)   # a budget for the whole answer: the rest is not read
        if got[i] is None:                                             # missing, or not the caller's to see: the one-node read's 404
            if k and answer_size.answer_bytes(ky if keys else str(i)) + 2 > room: return rest(k)
            missing.append(ky if keys else str(i)); room -= answer_size.answer_bytes(missing[-1]) + 2; continue
        qs[i]["room"] = max(1, room - kb)  # the first id is always answered, its head at least
        n = _node_done(qs[i], copy.deepcopy(got[i]) if i in twice else got[i])   # _node_done changes what it is given
        if keys: n["key"] = ky
        b = answer_size.answer_bytes({x: v for x, v in n.items() if x != "left_out"})
        if k and b > room: return rest(k)                              # past the room even cut (its head): not answered, as the rest
        nodes.append(n); room -= b + 2; cut = "left_out" in n
    return {"nodes": nodes, "missing": missing}


# whoami's own space: the nodes the caller or its groups were granted see or change on that the caller may see, those granted to the caller
# directly first, then by id descending, 100 of them, each body cut to 200 characters. The ids come first, the bodies of the 100 after.
# A live grant from the caller or one of its groups already means "may see" (core_may_see's own condition, and node_see's), so only a node
# whose every such grant has ended is checked, and only as far as the ordered list is read: a caller may hold thousands of grants, and
# running core_may_see on each, or grouping whole bodies before LIMIT, takes seconds.
SPACE = """WITH c AS MATERIALIZED (
    SELECT l.dst AS id, min(CASE WHEN l.src = %(me)s::uuid THEN 0 ELSE 1 END) AS mine, bool_or(l.until IS NULL OR l.until > now()) AS live,
           max(l.seq) AS seq FROM link l WHERE l.kind IN (2, 3) AND l.src = ANY (%(h)s::uuid[]) GROUP BY l.dst),
  k AS MATERIALIZED (
    SELECT s.id, s.mine, s.seq FROM (SELECT c.id, c.mine, c.live, c.seq FROM c ORDER BY c.mine, c.seq DESC OFFSET 0) s
     WHERE (s.live OR (core_may_see(s.id) AND EXISTS (SELECT 1 FROM node e WHERE e.id = s.id)))
       AND (%(gone)s OR core_ended_at(s.id) IS NULL) LIMIT 100)
  SELECT n.id, left(n.body, 200), k.mine, core_ended_at(n.id) IS NOT NULL FROM k JOIN node n ON n.id = k.id ORDER BY k.mine, k.seq DESC"""


def session_submission(me, name, args, at):
    """Authenticate browser-only submissions across replicas. Bind every input and the caller."""
    raw = json.dumps([me, name, args, at], sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(above.calls.CFG["k_token"], b"session-submission-v1\0" + raw, hashlib.sha256).hexdigest()


def whoami(caller, q=None):
    gone = query.flag(q or {}, "ended")                                     # ended=1: ended nodes in the space too, each marked
    want = (q or {}).get("space", [None])[0] in (None, "") or query.flag(q, "space")  # space=0: no own space (the SPACE statement is most of the call's cost)
    with transaction.tx(caller) as c:
        groups = [str(r[0]) for r in c.execute("SELECT unnest(core_groups())").fetchall()]
        groups = [g for g in groups if g not in (caller, transaction.ALL)]
        # the groups' bodies in one statement, answered in the groups' own order (None where the caller may not see one)
        vis = {str(i): b for i, b in c.execute("SELECT id, body FROM node WHERE id = ANY (%s::uuid[]) AND core_may_see(id)",
                                                (groups,)).fetchall()} if groups else {}
        named = [{"id": g, "body": vis.get(g)} for g in groups]
        me = c.execute("SELECT body, rev FROM node WHERE id = %s AND core_may_see(id)", (caller,)).fetchone()
        # own space: what the caller holds directly (a see or change grant) first, then what its own groups hold, 100 in all;
        # a node visible only through "all" (public files, the panel shell's) is not "own" and is left out
        space = []
        if want:
            c.execute("SET LOCAL jit = off")  # the walls push the cost Postgres expects past jit_above_cost, and compiling would then take most of the call
            space = [dict({"id": str(i), "body": b}, **({"ended": True} if e else {}))
                     for i, b, _, e in c.execute(SPACE, {"me": caller, "h": [caller] + groups, "gone": gone}).fetchall()]
    # elevated: this request's own step-up (request/context.py elevated_for), a read-only sign that a step-up took, with no write to try it
    return {"caller": caller, "node": {"body": me[0], "rev": me[1]} if me else None, "groups": named, "space": space,
            "elevated": context.elevated_for(caller)}


def count(caller, q):
    n = transaction.U(q.get("node", [None])[0], "node"); k = records_kinds.kind_of(q.get("kind", [None])[0]); d = q.get("dir", ["in"])[0]
    if d not in ("in", "out"): raise errors.Fail(400, "dir is in or out")
    gone = query.flag(q, "ended")                                           # ended=1: links to ended nodes counted too
    with transaction.tx(caller) as c:
        if not c.execute(transaction.SEE, (n,)).fetchone()[0]: raise errors.Fail(404, "not found", id=n)
        # the other sides are checked in one core_may_see_any call (core_may_see's condition on each id, the caller side worked out once),
        # not in core_may_see once per link; JIT off as in whoami
        c.execute("SET LOCAL jit = off")
        return {"node": n, "kind": records_kinds.KIND_NAMES.get(k, k), "dir": d, "count": c.execute(count_sql(d), {"n": n, "k": k, "gone": gone}).fetchone()[0]}


# /v1/count's statement. dir=out of a see/change grant held by the caller's own side (the caller, a group it is in, "all"): a live such
# link IS core_may_see's witness for its other end, so it counts with no further check, straight from link_pkey; only the other links
# (ended ones, other kinds, dir=in, where the other end is a holder) get core_may_see_any, once for all of them. The count is the same as
# checking every link.
COUNT_SQL = ("SELECT count(*) FROM link l WHERE l.{b} = %(n)s AND l.kind = %(k)s AND (%(gone)s OR core_ended_at(l.{a}) IS NULL)"
             " AND ({fast} OR l.{a} = ANY ((SELECT core_may_see_any(ARRAY("
             "SELECT x.{a} FROM link x WHERE x.{b} = %(n)s AND x.kind = %(k)s AND NOT {fastx})))::uuid[]))")
COUNT_FAST = "({t}.kind BETWEEN 2 AND 3 AND ({t}.until IS NULL OR {t}.until > now()) AND {t}.src = ANY ((SELECT core_groups())::uuid[]))"


def count_sql(d):
    if d == "in": return COUNT_SQL.format(a="src", b="dst", fast="false", fastx="false")
    return COUNT_SQL.format(a="dst", b="src", fast=COUNT_FAST.format(t="l"), fastx=COUNT_FAST.format(t="x"))


def body_of(n):
    try: b = json.loads(n["body"]) if isinstance(n.get("body"), str) else n.get("body")
    except (ValueError, TypeError): return {}
    return b if isinstance(b, dict) else {}


def text_of(n):
    return n["body"] if isinstance(n.get("body"), str) else json.dumps(n.get("body"), separators=(",", ":"))


def node_or_none(caller, nid, kinds=None):
    """a node as caller (None when it may not see it); kinds: only facts whose body.kind is one of them, newest 200. A read refused for now
    (errors.for_now) raises: it does not say that the node is not there."""
    q = {"facts_limit": ["200"], "fact_kinds": [",".join(kinds)]} if kinds else None
    try: return get_node(caller, str(nid), q)
    except errors.Fail as f:
        errors.raise_busy(f)
        return None
