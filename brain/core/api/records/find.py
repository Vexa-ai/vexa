"""Find: records of a kind, in a declared order, narrowed by words and by a condition on their fields.

No access rule lives here: find and search read core_find, and each step of walk is core_walk_step; both answer only nodes that
core_may_see lets the caller see.

search  GET /v1/search?q=&lim=&cursor=  -> find with q only: the newest nodes (by seq) the caller may see whose body holds every term of q,
        the releases of packages and the records of what is installed left out (find with their kind reads those).
        A result of find or search with a kind carries owned_by: the id of the Type that owns the kind, "core", or null (no owner).
find    GET /v1/find?kind=&q=&where=&in=|held_by=&held=&order=&desc=&lim=&cursor=&max_bytes=&body_bytes=&fields=   (see find)
walk    GET /v1/walk?node=&kind=&dir=out|in&depth=1..5&lim=50&cap=2000&cursor=
        From a node the caller may see, follow links of one kind up to `depth` steps, depth-first in path order (children in id
        order), entering only nodes the caller may see. Each result carries its path. At most `cap` links are examined per call;
        a call ends at `lim` results or at the cap, and then answers `cursor` (the last path, sealed) to continue. A node reached
        by two paths appears once per path. The cursor is sealed (AES-256-GCM, class Seal in records/sealing.py): it may name a node the
        caller cannot see, so it is never readable. Without BRAIN_CURSOR_KEY each start makes a key of its own, and a cursor from
        before a restart is invalid (400).
walk    GET /v1/walk?node=&kind=&dir=out|in&type=&order=&lim=50&cursor=          (ordered: one step)
        With `type` and `order`: one step, only nodes whose body is that Type, newest first by `order`, which must be a field the
        vouched Type (seed key type:<name>) declares in `list_orders` (data, so an index can exist; any other field
        is 400). Those without the field come last; ties by id. lim 1..100; each result whole (body, rev, by, at). Only nodes the
        caller may see; the cursor is sealed and the answer has no total, no position and no `examined`. Values compare as text
        (COLLATE "C"), so they order by time only while every value has one shape (precision, zone suffix). One call passes over
        at most ORDER_SCAN nodes (then: the rows so far + the cursor); above ORDER_CEILING links at the node: 400 order_ceiling.
tally   GET /v1/tally?kind=&where=&time=record.<field>&bucket=hour|day|week|month&within=<hours>&before=<hours>&split=&of=record.<field>&agg=&by=record.<field>&group_by=&count_where=   (see tally)
sum     GET /v1/sum?node=&kind=&field=&group=&dir=out|in&of=
        The sum of one numeric field over the nodes linked to `node` by one kind (dir out: node -> member; in: member -> node),
        counting ONLY members a named group made: the link written by the group or a member of it, the member created by it and its
        current revision written by it, and the member visible to the caller (core_sum). `of` keeps members
        whose body.kind is that. A node someone outside the group writes and links there is never counted (the total is derived,
        never stored). Answers {sum, counted, skipped}; skipped = members that pass but whose field is no number.
"""

import json
import psycopg
import re

from core.api.language import compare
from core.api.language import when
from core.api.records import answer_size
from core.api.records import budget
from core.api.records import sealing
from core.api.records import search
from core.api.request import errors
from core.api.request import query
from core.api.request import transaction

FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
KIND = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
BATCH = 500


FIND_ORDERS = ("seq", "at")          # and record.<field> when the kind's vouched Type lists that field in list_orders


def _find_filters(g):
    kind, words, inside, held = g("kind"), g("q") or None, g("in"), g("held_by")
    if kind is not None and not KIND.match(kind): raise errors.Fail(400, "kind is a Type name")
    where = where_of(g("where"))
    if inside and held: raise errors.Fail(400, "in or held_by, one of them")
    inside, held = transaction.U(inside, "in") if inside else None, transaction.U(held, "held_by") if held else None
    hk = {None: None, "see": 2, "change": 3}.get(g("held"), 0)
    if hk == 0 or (hk and not held): raise errors.Fail(400, "held is see or change, with held_by")
    order, up = g("order", "seq"), g("desc", "1") == "0"
    f = order[len("record."):] if order.startswith("record.") else None
    if order not in FIND_ORDERS and not (kind and f and FIELD.match(f) and f in search.list_orders(kind)):
        raise errors.Fail(400, "order is seq, at, or record.<field> where kind's Type lists the field in list_orders")
    return kind, words, where, inside, held, hk, order, up, f


def _find_seq(c, a, pos, up, lim, find_scan):
    # every match: core_find judges at most find_scan index entries a call and then answers a sentinel (no id,
    # the last seq it judged). Read on from each sentinel in the same transaction until lim + 1 match or the index has no more, so
    # only the last answer has fewer than lim, a cursor is given only when one more match exists past it (no empty
    # answer with a cursor), and it is the keyset place (seq) of the last result. Every filter stays in core_find's SQL.
    ids, at, p, want = [], {}, pos, lim + 1
    while len(ids) < want:
        got = c.execute("SELECT id, seq FROM core_find(%s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s)",
                        a + (p, up, want - len(ids), find_scan)).fetchall()
        for i, s in got:
            if i and str(i) not in at: ids.append(str(i)); at[str(i)] = s   # each result's place: a cursor after it
        if not got or got[-1][0] is not None: break                         # no sentinel: the index has no more
        if got[-1][1] == p: break                                          # no progress (not expected): stop, no loop
        p = got[-1][1]
    nxt = at[ids[lim - 1]] if len(ids) > lim else None
    return ids[:lim], at, nxt


def _find_sorted(c, a, f, pos, up, lim, find_sort_nodes):
    ah, ae, av, aseq = pos or (None, None, None, None)
    try: got = c.execute("SELECT id, seq, h, e, v FROM core_find_sorted(%s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s::numeric, %s, %s, %s, %s, %s)",
                         a + (f, ah, ae, av, aseq, up, lim + 1, find_sort_nodes)).fetchall()   # one more: a cursor only when a match lies past it
    except psycopg.errors.ProgramLimitExceeded as exc:
        raise errors.Fail(400, "find: more than %d candidates to sort; name a narrower set" % find_sort_nodes,
                     reason="sort_ceiling", ceiling=find_sort_nodes) from exc
    more, got = len(got) > lim, got[:lim]
    ids = [str(r[0]) for r in got]
    at = {str(r[0]): [r[2], str(r[3]) if r[3] is not None else None, r[4], r[1]] for r in got}
    return ids, at, at[ids[-1]] if more else None


def _find_one(h, owners, body_bytes):
    body, cut = cut_body(h[5], h[6], h[7], body_bytes, h[9])
    return dict({"id": str(h[0]), "kind": h[1], "rev": h[2], "by": str(h[3]), "at": h[4].isoformat(), "body": body},
                **({"owned_by": owners[h[1]]} if h[1] is not None else {}), **({"ended": True} if h[8] else {}),
                **({"left_out": [cut]} if cut else {}))


def _box(c, inside, at):
    """The collection that is read: itself, or the caller's own of one that every place keeps for itself; with none made yet nothing is in it
    (packages/places.sql). at: the place, for a caller who works in several."""
    if not inside: return inside
    if not c.execute(transaction.SEE, (inside,)).fetchone()[0]: raise errors.Fail(404, "not found", id=inside)
    transaction.work_at(c, at)
    return str(c.execute("SELECT coalesce(core_box_read(%s), %s)", (inside, inside)).fetchone()[0])


def find(caller, q):
    """GET /v1/find: one set of nodes, newest first.
    kind (exact), q (every word), where (predicate.v1 over record.*, JSON; record.facts.<kind>.<field> reads the newest fact of that kind
    the caller may read, `at` its write time), in (a collection: all in it, any depth; at: whose, when the caller works in several places that each keep their own of it) or held_by (the caller or a group it is in; held:
    see | change), order seq (default: creation) | at (last write) | record.<field> (a field the kind's vouched Type lists in
    list_orders; times order as times), desc=0 for oldest first, lim 1..list_nodes (default 50), cursor (sealed, bound to the caller and
    the query).
    Each result: id, kind, rev, by, at, the first body_bytes bytes of the body (no body_bytes: its first FIND_BODY characters; at most
    get_bytes; fields: only those top-level fields of a JSON object body, as get_node's) and, when it has a kind, owned_by (search.py
    owned_by). A body cut there, or one fields cannot pick from, carries left_out [{name: body, bytes}] on its result, bytes its stored
    size (get_node reads the rest).
    One call passes over at most find_scan index entries a key (seq), or sorts at most find_sort_nodes candidates (the other orders;
    above it 400 sort_ceiling); seq reads on past each scan bound in the same call until lim match or the set is read, so only the last
    answer has fewer than lim and a cursor is answered only when a match lies past it (no empty answer with a cursor). No total, no
    position. max_bytes (1..get_bytes, default get_bytes; the tool door: tool_get_bytes) counts the answer: results stop before the
    first that would pass it, the cursor reads on from the last one answered, and left_out names the cut (answer_size.fit_items)."""
    g = lambda k, d=None: (q.get(k) or [d])[0]
    kind, words, where, inside, held, hk, order, up, f = _find_filters(g)
    top, find_scan, find_sort_nodes = budget.limit("list_nodes"), budget.limit("find_scan"), budget.limit("find_sort_nodes")   # all three before the transaction
    try: lim = int(g("lim", "50"))
    except ValueError as exc: raise errors.Fail(400, "lim is a number") from exc
    if not 1 <= lim <= top: raise errors.Fail(400, "lim 1..%d" % top)
    most = budget.limit("get_bytes"); room = query.number(q, "max_bytes", 1, most, most)
    body_bytes = query.number(q, "body_bytes", 1, most, None)               # None: the default cut, FIND_BODY characters
    fields = query.names(q, "fields") if q.get("fields") else None
    at = transaction.U(g("at"), "at") if g("at") else None
    qk = [caller, kind, words, where, inside, held, hk, order, up] + [at] * bool(at)
    pos = sealing.unseal(g("cursor"), qk, "find")["p"] if g("cursor") else None
    gone = query.flag(q, "ended")                                         # ended=1: ended nodes too, each marked
    try:
        with transaction.tx(caller) as c:
            inside = _box(c, inside, at)
            a = (kind, words, json.dumps(where) if where else None, inside, held, hk, gone)
            if order == "seq": ids, where_at, nxt = _find_seq(c, a, pos, up, lim, find_scan)
            else: ids, where_at, nxt = _find_sorted(c, a, f, pos, up, lim, find_sort_nodes)
            heads = {str(r[0]): r for r in c.execute(FIND_HEADS, {"room": (body_bytes or FIND_BODY) + 1, "fields": fields, "ids": ids}).fetchall()}
            kinds = {h[1] for h in heads.values() if h[1] is not None}; types = search.type_heads(c, kinds)
    except psycopg.Error as e: raise errors.db_fail(e, caller) from e                      # after the transaction: an answer may open its own
    owners = search.owned_by(kinds, types)                                                # after the transaction: vouches may open its own
    res = [_find_one(heads[i], owners, body_bytes) for i in ids if i in heads]
    seal = lambda p: sealing.SEAL.seal("find", {"q": qk, "p": p})
    kept, cur, _, cut = answer_size.fit_items("results", res, seal(nxt) if nxt is not None else None, room, lambda x: seal(where_at[x["id"]]), "cursor")
    ans = {"results": by_name(kept, words) if kept is not None else []}
    if cur is not None: ans["cursor"] = cur
    if cut: ans["left_out"] = [cut]
    return ans


NAME_IN_TEXT = re.compile(r'"(?:name|title)"\s*:\s*"((?:[^"\\]|\\.)*)("?)')


def result_name(r):
    """a find result's name (body.name, else body.title) from its body as answered (an object, or text that may be cut), and
    whether it is whole (False when the cut fell inside it); ("", True) when it has none"""
    b = r.get("body")
    if isinstance(b, str):
        try: b = json.loads(b)
        except ValueError:
            m = NAME_IN_TEXT.search(b)
            if not m: return "", True
            try: n = json.loads('"%s"' % m.group(1))
            except ValueError: n = m.group(1)
            return n, m.group(2) == '"'
    if not isinstance(b, dict): return "", True
    n = b.get("name") if isinstance(b.get("name"), str) else b.get("title")
    return (n, True) if isinstance(n, str) else ("", True)


def by_name(results, words):
    """with q: within the one answer, a name equal to q first, then a name that starts with it, then the rest, each in the order read. A
    stable sort of this answer only: which nodes an answer has, and its cursor, do not depend on it, so reading on is safe"""
    if not words: return results
    w = words.strip().casefold()
    def rank(r):
        n, whole = result_name(r)
        n = n.strip().casefold()
        return 0 if whole and n == w else 1 if n.startswith(w) else 2
    return sorted(results, key=rank)


def json_of(raw, what):
    """a JSON value as find reads its where: no NaN or Infinity, every number one a double keeps unchanged; else 400 `what`"""
    def no_constant(c): raise ValueError(c)                   # NaN, Infinity, -Infinity are not JSON numbers
    try: return json.loads(raw, parse_constant=no_constant, parse_float=compare.exact_number, parse_int=compare.exact_number)
    except ValueError as exc: raise errors.Fail(400, what, reason="invalid") from exc


def where_of(raw, name="where"):
    """find's where (predicate.v1 over record.*, checked by language/when.py check_where), or None when raw is empty; else 400"""
    if not raw: return None
    where = json_of(raw, "%s is a JSON predicate.v1 condition" % name)
    why = when.check_where(where)
    if why: raise errors.Fail(400, "%s: %s" % (name, why), reason="invalid")
    return where


# a result's body: b is the whole body, or with fields (a text[]) only those top-level fields of a JSON object body (NULL when it is
# not one); read only as far as the room plus one character, with the bytes of b and of the stored body to say what was cut
FIND_BODY = 200  # a result's body characters when the caller names no body_bytes
# kind and the body's bytes come from the node's head (core_node_heads, under the caller's sight), so with no fields only the first
# room + 1 characters of the body are read; a node with no head has its body read whole. chars is the length of what was read: cut_body
# only compares it with FIND_BODY, and room + 1 > FIND_BODY there, so the answer is the same
FIND_HEADS = ("SELECT n.id, CASE WHEN h.has THEN h.kind"
              " WHEN left(ltrim(n.body), 1) = '{' AND pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb ->> 'kind' END,"
              " n.rev, n.by, n.at, left(s.b, %(room)s), CASE WHEN %(fields)s::text[] IS NULL AND h.has THEN h.bytes"
              " ELSE octet_length(s.b) END, coalesce(h.bytes, octet_length(n.body)), core_ended_at(n.id) IS NOT NULL,"
              " char_length(left(s.b, %(room)s)) FROM node n, LATERAL (SELECT count(*) > 0 AS has, max(x.kind) AS kind, max(x.bytes) AS bytes FROM core_node_heads(ARRAY[n.id]) x) h"
              ", LATERAL (SELECT CASE WHEN %(fields)s::text[] IS NULL THEN n.body"
              " WHEN CASE WHEN left(ltrim(n.body), 1) = '{' AND pg_input_is_valid(n.body, 'jsonb') THEN jsonb_typeof(n.body::jsonb) = 'object' END"
              " THEN (SELECT coalesce(jsonb_object_agg(key, value), '{}'::jsonb)::text FROM jsonb_each(n.body::jsonb) WHERE key = ANY(%(fields)s::text[]))"
              " END AS b) s WHERE n.id = ANY(%(ids)s::uuid[]) AND core_may_see(n.id)")


def cut_body(head, size, stored, room, chars):
    """-> (body, left_out entry or None): head (the body read to its room + 1 characters, size its bytes, chars its characters; None
    when fields cannot pick from the body). room None: whole when it has at most FIND_BODY characters, else its first FIND_BODY
    characters; room a number: whole when size fits room bytes, else cut to room bytes on a character edge. A cut is named with size"""
    if head is None: return None, {"name": "body", "bytes": stored}
    if room is None:
        if chars <= FIND_BODY: return head, None
        return head[:FIND_BODY], {"name": "body", "bytes": size}
    if size <= room: return head, None
    return head.encode()[:room].decode(errors="ignore"), {"name": "body", "bytes": size}
