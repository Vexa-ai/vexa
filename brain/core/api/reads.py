"""brain-api · search and walk (20 Nov 2026). No access rule lives here: search is core_search (core/sql/12-search.sql), and each
step of walk is core_walk_step (core/sql/15-walk.sql), which checks every node it returns with core_may_see.

search  GET /v1/search?q=&lim=&cursor=  -> find with q only: the newest nodes (by seq) the caller may see whose body holds every term of q.
        A result of find or search with a kind carries owned_by: the id of the Type that owns the kind, "core", or null (no owner).
find    GET /v1/find?kind=&q=&where=&in=|held_by=&held=&order=&desc=&lim=&cursor=&max_bytes=&body_bytes=&fields=   (see find)
walk    GET /v1/walk?node=&kind=&dir=out|in&depth=1..5&lim=50&cap=2000&cursor=
        From a node the caller may see, follow links of one kind up to `depth` steps, depth-first in path order (children in id
        order), entering only nodes the caller may see. Each result carries its path. At most `cap` links are examined per call;
        a call ends at `lim` results or at the cap, and then answers `cursor` (the last path, sealed) to continue. A node reached
        by two paths appears once per path. The cursor is sealed (AES-256-GCM, class Seal): it may name a node the caller cannot
        see, so it is never readable; a restart makes old cursors invalid (400).
walk    GET /v1/walk?node=&kind=&dir=out|in&type=&order=&lim=50&cursor=          (ordered: one step, 29 Nov 2026)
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
        current revision written by it, and the member visible to the caller (core_sum, core/sql/36-sum.sql). `of` keeps members
        whose body.kind is that. A node someone outside the group writes and links there is never counted (the total is derived,
        never stored). Answers {sum, counted, skipped}; skipped = members that pass but whose field is no number.
"""
import base64, json, os, re, sys, psycopg
from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

S = None
FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
KIND = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")


class Seal:
    """cursors: AES-256-GCM under a key derived from BRAIN_CURSOR_KEY (HKDF-SHA256), "c2." + base64(nonce, ciphertext, tag), the
    read's kind (find, walk, order, stream) as associated data. BRAIN_CURSOR_KEY_PREV opens only (a rotation keeps cursors out there).
    A Fernet cursor of the build before still opens for FERNET_TTL seconds after it was made, until the next build drops that path.
    A BRAIN_CURSOR_KEY_PREV that is no Fernet key (a typo in a rotation) is left out with a line on stderr; the API still starts."""
    AD = b"brain/cursor/v2\0"
    FERNET_TTL = 86400
    def __init__(s, key, prev=None):
        if prev:
            try: Fernet(prev.encode())
            except (ValueError, TypeError):
                print("brain-api: BRAIN_CURSOR_KEY_PREV is not a Fernet key; it is left out, cursors under it do not open", file=sys.stderr)
                prev = None
        ks = [k.encode() for k in (key, prev) if k]
        s.gcm = [AESGCM(HKDF(hashes.SHA256(), 32, None, b"brain cursor aes-256-gcm v2").derive(k)) for k in ks]
        s.old = [Fernet(k) for k in ks]
    def seal(s, kind, d):
        n = os.urandom(12)
        return "c2." + base64.urlsafe_b64encode(n + s.gcm[0].encrypt(n, json.dumps(d).encode(), s.AD + kind.encode())).rstrip(b"=").decode()
    def open(s, kind, raw):
        """the cursor's content when it was sealed here for this kind of read, else None"""
        try:
            if raw.startswith("c2."):
                b = base64.urlsafe_b64decode(raw[3:] + "=" * (-len(raw[3:]) % 4))
                for g in s.gcm:
                    try: return json.loads(g.decrypt(b[:12], b[12:], s.AD + kind.encode()))
                    except InvalidTag: pass
                return None
            for f in s.old:
                try: return json.loads(f.decrypt(raw.encode(), ttl=s.FERNET_TTL))
                except InvalidToken: pass
        except (ValueError, TypeError): pass
        return None


SEAL = Seal(os.environ.get("BRAIN_CURSOR_KEY") or Fernet.generate_key().decode(), os.environ.get("BRAIN_CURSOR_KEY_PREV"))
BATCH = 500


FIND_ORDERS = ("seq", "at")          # and record.<field> when the kind's vouched Type lists that field in list_orders




def _find_filters(g):
    kind, words, inside, held = g("kind"), g("q") or None, g("in"), g("held_by")
    if kind is not None and not KIND.match(kind): raise S.Fail(400, "kind is a Type name")
    where = where_of(g("where"))
    if inside and held: raise S.Fail(400, "in or held_by, one of them")
    inside, held = S.U(inside, "in") if inside else None, S.U(held, "held_by") if held else None
    hk = {None: None, "see": 2, "change": 3}.get(g("held"), 0)
    if hk == 0 or (hk and not held): raise S.Fail(400, "held is see or change, with held_by")
    order, up = g("order", "seq"), g("desc", "1") == "0"
    f = order[len("record."):] if order.startswith("record.") else None
    if order not in FIND_ORDERS and not (kind and f and FIELD.match(f) and f in list_orders(kind)):
        raise S.Fail(400, "order is seq, at, or record.<field> where kind's Type lists the field in list_orders")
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
        raise S.Fail(400, "find: more than %d candidates to sort; name a narrower set" % find_sort_nodes,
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


def find(caller, q):
    """GET /v1/find: one set of nodes, newest first. kind (exact), q (every word), where (predicate.v1 over record.*, JSON; record.facts.
    <kind>.<field> reads the newest fact of that kind the caller may read, `at` its write time: core/sql/69-find-facts.sql), in (a
    collection: all in it, any depth) or held_by (the caller or a group it is in; held: see | change), order seq (default: creation)
    | at (last write) | record.<field> (a field kind's vouched Type lists in list_orders; times order as times), desc=0 for oldest
    first, lim 1..list_nodes (default 50), cursor (sealed, bound to the caller and the query). Each result: id, kind, rev, by, at,
    the first body_bytes bytes of the body (no body_bytes: its first FIND_BODY characters; at most get_bytes; fields: only those top-level fields of a JSON object
    body, as get_node's) and, when it has a kind, owned_by (see owned_by below). A body cut there, or one fields cannot pick from, carries
    left_out [{name: body, bytes}] on its result, bytes its stored size (get_node reads the rest). One call passes over at most find_scan index entries a key (seq), or sorts at most
    find_sort_nodes candidates (the other orders; above it 400 sort_ceiling); seq reads on past each scan bound in the same call
    until lim match or the set is read, so only the last answer has fewer than lim and a cursor is answered only when a match lies
    past it (no empty answer with a cursor). No total, no position. max_bytes (1..get_bytes, default get_bytes; the tool door: tool_get_bytes) counts
    the answer: results stop before the first that would pass it, the cursor reads on from the last one answered, and left_out
    names the cut (server.fit_items, as get's lists)."""
    g = lambda k, d=None: (q.get(k) or [d])[0]
    kind, words, where, inside, held, hk, order, up, f = _find_filters(g)
    top, find_scan, find_sort_nodes = S.limit("list_nodes"), S.limit("find_scan"), S.limit("find_sort_nodes")   # all three before the transaction
    try: lim = int(g("lim", "50"))
    except ValueError as exc: raise S.Fail(400, "lim is a number") from exc
    if not 1 <= lim <= top: raise S.Fail(400, "lim 1..%d" % top)
    most = S.limit("get_bytes"); room = S._int(q, "max_bytes", 1, most, most)
    body_bytes = S._int(q, "body_bytes", 1, most, None)               # None: the default cut, FIND_BODY characters
    fields = S._list(q, "fields") if q.get("fields") else None
    qk = [caller, kind, words, where, inside, held, hk, order, up]
    pos = unseal(g("cursor"), qk, "find")["p"] if g("cursor") else None
    gone = S._flag(q, "ended")                                         # ended=1: ended nodes too, each marked
    a = (kind, words, json.dumps(where) if where else None, inside, held, hk, gone)
    with S.tx(caller) as c:
        if inside and not c.execute(S.SEE, (inside,)).fetchone()[0]: raise S.Fail(404, "not found", id=inside)
        if order == "seq": ids, at, nxt = _find_seq(c, a, pos, up, lim, find_scan)
        else: ids, at, nxt = _find_sorted(c, a, f, pos, up, lim, find_sort_nodes)
        heads = {str(r[0]): r for r in c.execute(FIND_HEADS, {"room": (body_bytes or FIND_BODY) + 1, "fields": fields, "ids": ids}).fetchall()}
        kinds = {h[1] for h in heads.values() if h[1] is not None}; types = type_heads(c, kinds)
    owners = owned_by(kinds, types)                                                # after the transaction: vouches may open its own
    res = [_find_one(heads[i], owners, body_bytes) for i in ids if i in heads]
    seal = lambda p: SEAL.seal("find", {"q": qk, "p": p})
    kept, cur, _, cut = S.fit_items("results", res, seal(nxt) if nxt is not None else None, room, lambda x: seal(at[x["id"]]), "cursor")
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
    """with q: within the one answer, a name equal to q first, then a name that starts with it, then the rest, each in the order
    read (a stable sort of this answer only: which nodes an answer has and its cursor do not change, so reading on stays as it was;
    ranking the whole set would need find's SQL to order by name, which it does not)"""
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
    try: return json.loads(raw, parse_constant=no_constant, parse_float=S.automations.exact_number, parse_int=S.automations.exact_number)
    except ValueError as exc: raise S.Fail(400, what, reason="invalid") from exc


def where_of(raw, name="where"):
    """find's where (predicate.v1 over record.*, checked by automations.check_where), or None when raw is empty; else 400"""
    if not raw: return None
    where = json_of(raw, "%s is a JSON predicate.v1 condition" % name)
    why = S.automations.check_where(where)
    if why: raise S.Fail(400, "%s: %s" % (name, why), reason="invalid")
    return where


TALLY_BUCKETS, TALLY_SPLIT, TALLY_HOURS = 400, 8, 8784   # buckets one tally answers; conditions in its split; hours its window spans (past_within's most)
TALLY_UNITS = ("hour", "day", "week", "month")
TALLY_AGGS = ("count", "sum", "least", "most", "latest")   # agg's values (of names the field)
TALLY_GROUPS, TALLY_CELLS = 50, 2000                     # groups answered in a bucket (the rest in other); cells (each bucket's groups + other, at least 1) in all
TALLY_GROUP_BY, TALLY_GROUP_FIELDS = 200, 2              # group_by: groups in one answer (more: 400 group_ceiling, nothing folded); fields it names


def tally_path(raw, name):
    """record.<field> (1 to 6 names) as tally reads time, of and by: the names after record; else 400"""
    path = raw.split(".")
    if path[0] != "record" or not 2 <= len(path) <= 7 or not all(FIELD.match(x) for x in path[1:]):
        raise S.Fail(400, "%s is record.<field> (1 to 6 names)" % name)
    return path[1:]


def tally_number(v):
    """a numeric v as core_tally answers it (exact, as text): a whole one is an int, any other stays exact as text (as /v1/sum answers)"""
    if not isinstance(v, str): return v
    t = v.rstrip("0").rstrip(".") if "." in v and "e" not in v.lower() else v
    return int(t) if re.fullmatch(r"-?\d+", t) else t


def _tally_split(raw):
    split = json_of(raw, "split is a JSON list of predicate.v1 conditions")
    if not isinstance(split, list) or not 1 <= len(split) <= TALLY_SPLIT:
        raise S.Fail(400, "split is a list of 1..%d predicate.v1 conditions" % TALLY_SPLIT, reason="invalid")
    for i, c in enumerate(split):
        why = S.automations.check_where(c)
        if why: raise S.Fail(400, "split[%d]: %s" % (i, why), reason="invalid")
    return split


def _tally_time(g):
    path = unit = within = before = None
    if g("time") is None:
        if any(g(k) is not None for k in ("bucket", "within", "before")): raise S.Fail(400, "bucket, within and before go with time")
    else:
        path, unit = tally_path(g("time"), "time"), g("bucket")
        if unit not in TALLY_UNITS: raise S.Fail(400, "bucket is hour, day, week or month")
        try: within, before = int(g("within", "")), int(g("before", "0"))
        except ValueError as exc: raise S.Fail(400, "within and before are whole hours") from exc
        if within < 1 or before < 0 or within + before > TALLY_HOURS: raise S.Fail(400, "within 1.. and before 0.. hours, within + before at most %d" % TALLY_HOURS)
    return path, unit, within, before


def _tally_agg(g):
    agg = g("agg")
    if agg is not None and agg not in TALLY_AGGS: raise S.Fail(400, "agg is one of %s, %s, %s, %s or %s" % TALLY_AGGS)
    of = tally_path(g("of"), "of") if g("of") is not None else None
    if of is None and agg not in (None, "count"): raise S.Fail(400, "agg %s goes with of=record.<field>" % agg)
    agg = (agg or "count") if of is not None else None
    by = tally_path(g("by"), "by") if g("by") is not None else None
    return agg, of, by


def _tally_numbers(ans):
    for b in ans["buckets"]:
        for o in [b] + b.get("groups", []) + ([b["other"]] if "other" in b else []):
            if "v" in o: o["v"] = tally_number(o["v"])
            if "split_v" in o: o["split_v"] = [tally_number(x) for x in o["split_v"]]


def _tally_group_by(c, g, kind, q_all):
    """group_by (1..TALLY_GROUP_FIELDS record.<field>, one name each, comma-separated or repeated) -> the field names; each must be a
    field the kind declares (a Kind landed on "all" or on a scope the caller may see: landed_kind, read behind its own walls), else 400"""
    given = [y.strip() for x in q_all for y in str(x).split(",")]
    names = [x[len("record."):] for x in given]
    if not all(x.startswith("record.") for x in given) or not all(FIELD.match(f) for f in names) \
       or not 1 <= len(names) <= TALLY_GROUP_FIELDS or len(set(names)) != len(names):
        raise S.Fail(400, "group_by is 1 to %d different record.<field>" % TALLY_GROUP_FIELDS, reason="invalid")
    if kind is None: raise S.Fail(400, "group_by goes with kind (its fields are the kind's)")
    for k in ("time", "bucket", "within", "before", "split", "of", "agg", "by"):
        if g(k) is not None: raise S.Fail(400, "group_by goes with kind, where and count_where only, not %s" % k)
    known = {r[0] for r in c.execute("SELECT DISTINCT unnest(fields) FROM landed_kind WHERE kname = %s AND NOT frozen", (kind,)).fetchall()}
    for f in names:
        if f not in known: raise S.Fail(400, "group_by: %s is not a field Kind %s declares" % (f, kind), reason="unknown_field", field=f)
    return names


def _tally_grouped(ans, names, hits):
    """core_tally's one bucket, grouped by byp (and byp2), as group_by answers it; any group past TALLY_GROUP_BY (other): 400"""
    b = ans["buckets"][0]
    if "other" in b:
        raise S.Fail(400, "tally: more than %d groups; name a narrower where or fewer group_by fields" % TALLY_GROUP_BY,
                     reason="group_ceiling", ceiling=TALLY_GROUP_BY)
    def one(head, x):
        o = dict(head, n=x["n"])
        if hits: o["hits"] = x["split"][0]
        return o
    out = dict(one({"at": None}, b), groups=[one({"values": [x["value"]] + ([x["value2"]] if len(names) > 1 else [])}, x) for x in b["groups"]])
    return {"buckets": [out], "scanned": ans["scanned"], "partial": ans["partial"]}


def _tally_fields(caller, q, g, kind, where):
    """tally's group_by and count_where: core_tally grouped by byp (and byp2), count_where its one split condition"""
    hits = where_of(g("count_where"), "count_where")
    if g("group_by") is None: raise S.Fail(400, "count_where goes with group_by (split counts without it)")
    step, most_read = S.limit("find_scan"), S.limit("find_sort_nodes")                 # find's own bounds, before the transaction
    with S.tx(caller) as c:
        names = _tally_group_by(c, g, kind, q.get("group_by"))
        ans = c.execute("SELECT core_tally(%s, %s::jsonb, NULL, NULL, NULL, NULL, %s::jsonb, %s, %s, %s, NULL, NULL, %s::text[], %s, %s, %s::text[])",
                        (kind, json.dumps(where) if where is not None else None, json.dumps([hits]) if hits is not None else None,
                         step, most_read, TALLY_BUCKETS, names[:1], TALLY_GROUP_BY, TALLY_CELLS, names[1:] or None)).fetchone()[0]
    if ans is None: raise S.Fail(400, "tally: refused")
    return _tally_grouped(ans, names, hits is not None)


def tally(caller, q):
    """GET /v1/tally: how many nodes find answers for kind and where, grouped by a time bucket, in one call (core_tally, core/sql/72-tally.sql).
    kind and where are find's (the same parser, check_where, ops and record.<field> paths); the nodes are core_find's own, so a node find
    would hide is not counted. time=record.<field> (1 to 6 names), bucket=hour|day|week|month (UTC; a week starts Monday), within=<hours>
    and before=<hours> (default 0): the window [now - before - within, now - before], within + before at most TALLY_HOURS. Every bucket
    of the window is answered, empty ones with n 0; more than TALLY_BUCKETS: 400 bucket_ceiling. No time: one bucket (at null).
    split: a JSON list of 1..TALLY_SPLIT predicate.v1 conditions; each bucket counts, for each, the nodes that pass it, each on its own.
    The nodes are read find_scan index entries at a time, at most find_sort_nodes in all; past that the answer says partial: true.
    Answers {buckets: [{at, n, split}], scanned (the nodes find answered), partial}.
    of=record.<field> with agg (one of TALLY_AGGS, count when absent; any other needs of): each bucket gets v beside n and split_v (a v
    for each split condition) beside split, and the answer skipped (the counted nodes whose value does not serve agg: missing, JSON null,
    or for sum, least and most not a JSON number). sum, least and most are exact: a whole one an int, any other a string; latest is
    the value on the counted node of the newest time (ties: the greater id), with no time the newest in find's order.
    by=record.<field>: in each bucket, groups [{value (the field as text, null when missing), n, v?, split?, split_v?}] of the
    TALLY_GROUPS greatest n (ties by value), the rest folded into other {groups, n, v?, split?, split_v?}; more than TALLY_CELLS cells
    (each bucket's groups and other, at least 1): 400 cell_ceiling. With none of of, agg and by the answer is as before, unchanged.
    group_by=record.<a>[,record.<b>] (14 Dec 2026), with kind: 1 or 2 fields the kind declares (else 400 unknown_field), and
    count_where (one predicate.v1 condition, the grammar and evaluator of where and split). One bucket (at null) with n, hits and
    groups [{values: [a, b?] (each as text, null when missing), n, hits?}], greatest n first (ties by value, null last); hits: the
    nodes of the group that pass count_where, only with count_where. where filters before grouping, as ever. More than
    TALLY_GROUP_BY groups: 400 group_ceiling, nothing folded. Not with time, split, of, agg or by."""
    g = lambda k, d=None: (q.get(k) or [d])[0]
    kind = g("kind")
    if kind is not None and not KIND.match(kind): raise S.Fail(400, "kind is a Type name")
    where, split = where_of(g("where")), None
    if g("split"): split = _tally_split(g("split"))
    path, unit, within, before = _tally_time(g)
    agg, of, by = _tally_agg(g)
    if g("group_by") is not None or g("count_where") is not None: return _tally_fields(caller, q, g, kind, where)
    step, most_read = S.limit("find_scan"), S.limit("find_sort_nodes")                 # find's own bounds, before the transaction
    with S.tx(caller) as c:
        try:
            if of is None and by is None:                                              # the call as before the step-70 arguments
                ans = c.execute("SELECT core_tally(%s, %s::jsonb, %s::text[], %s, %s, %s, %s::jsonb, %s, %s, %s)",
                                (kind, json.dumps(where) if where is not None else None, path, unit, within, before,
                                 json.dumps(split) if split is not None else None, step, most_read, TALLY_BUCKETS)).fetchone()[0]
            else:
                ans = c.execute("SELECT core_tally(%s, %s::jsonb, %s::text[], %s, %s, %s, %s::jsonb, %s, %s, %s, %s::text[], %s, %s::text[], %s, %s)",
                                (kind, json.dumps(where) if where is not None else None, path, unit, within, before,
                                 json.dumps(split) if split is not None else None, step, most_read, TALLY_BUCKETS,
                                 of, agg, by, TALLY_GROUPS, TALLY_CELLS)).fetchone()[0]
        except psycopg.errors.ProgramLimitExceeded as exc:
            if "cells" in str(exc):
                raise S.Fail(400, "tally: more than %d cells (each bucket's groups and other); name a narrower where, a shorter within or a longer bucket" % TALLY_CELLS,
                             reason="cell_ceiling", ceiling=TALLY_CELLS) from exc
            raise S.Fail(400, "tally: more than %d buckets; name a shorter within or a longer bucket" % TALLY_BUCKETS,
                         reason="bucket_ceiling", ceiling=TALLY_BUCKETS) from exc
    if ans is None: raise S.Fail(400, "tally: refused")
    if agg not in (None, "count", "latest"): _tally_numbers(ans)                      # exact numbers: int when whole, else the text
    return ans


def unseal(raw, qk, what, kind=None):
    """a sealed cursor's content, when it was sealed for this query and caller; else 400. walk and ordered read theirs through it too"""
    cur = SEAL.open(kind or what, raw)
    if not isinstance(cur, dict): raise S.Fail(400, "cursor is not valid (expired by a restart, or not ours)")
    if cur.get("q") != qk: raise S.Fail(400, "cursor belongs to another %s or caller" % what)
    return cur


# a result's body: b is the whole body, or with fields (a text[]) only those top-level fields of a JSON object body (NULL when it is
# not one); read only as far as the room plus one character, with the bytes of b and of the stored body to say what was cut
FIND_BODY = 200               # a result's body characters when the caller names no body_bytes (the cut find always had)
# step 103: kind and the body's bytes come from the node's head (core_node_heads: node_head, under the caller's sight), so with no fields
# only the first room + 1 characters of the body are read; a node with no head yet reads the body as before. chars is the length of
# what was read: cut_body only compares it with FIND_BODY, and room + 1 > FIND_BODY there, so the answer is the same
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


# owned_by: whether a result's kind has an owner, so a caller tells live records from stale ones (a record no Type owns is
# substrate). The owner is the Type the operator's seed key type:<kind> names (as list_orders reads it): its current revision
# written by core_operator() itself (server.op_wrote), its body {kind: Type, name: <kind>}, and visible to the caller, so the mark shows no more than the caller may read itself.
# The answer is that Type's id; what the Type says of itself is one get_node away. The kinds the core gives its own meaning to answer
# "core"; any other kind answers null; a record with no kind carries no mark. One read per call, for the distinct kinds of the answer.
CORE_KINDS = frozenset(("Person", "Group", "Identity", "Setup", "Tool", "Collection", "Automation", "Type", "Kind"))
TYPE_HEADS = ("SELECT id, by, CASE WHEN left(ltrim(body), 1) = '{' AND pg_input_is_valid(body, 'jsonb') THEN body::jsonb END"
              " FROM node WHERE id = ANY(%s::uuid[]) AND core_may_see(id)")


def type_heads(c, kinds):
    """{kind: (id, writer, body)} for each kind whose Type at the operator's seed key type:<kind> the caller may see, in c"""
    want = {S.seedkeys.sid("type:" + k): k for k in kinds if isinstance(k, str) and KIND.match(k)}
    if not want: return {}
    return {want[str(i)]: (str(i), by, b) for i, by, b in c.execute(TYPE_HEADS, (list(want),)).fetchall()}


def owned_by(kinds, types):
    """{kind: the owning Type's id | "core" | None}"""
    def one(k):
        tid, by, b = types.get(k, (None, None, None))
        if isinstance(b, dict) and b.get("kind") == "Type" and b.get("name") == k and S.op_wrote(by): return tid
        return "core" if k in CORE_KINDS else None
    return {k: one(k) for k in kinds}


def search(caller, q):
    """find with q only, answered in search's shape: {q, results: [{id, body}], cursor?, left_out?}; max_bytes as find's, q counted"""
    text = (q.get("q") or [""])[0]
    if not text.strip(): raise S.Fail(400, "q is required")
    most = S.limit("get_bytes"); room = S._int(q, "max_bytes", 1, most, most) - S.entry_bytes("q", text)
    if room < 1: raise S.Fail(400, "max_bytes: q alone passes it")
    r = find(caller, dict({"q": [text], "lim": q.get("lim") or ["20"], "max_bytes": [str(room)]}, **{k: q[k] for k in ("cursor", "ended") if q.get(k)}))
    return dict({"q": text, "results": [dict({"id": x["id"], "body": x["body"]}, **({"owned_by": x["owned_by"]} if "owned_by" in x else {}),
                                              **({"ended": True} if x.get("ended") else {})) for x in r["results"]]},
                **{k: r[k] for k in ("cursor", "left_out") if k in r})


def walk(caller, q):
    g = lambda k, d=None: (q.get(k) or [d])[0]
    root = S.U(g("node"), "node"); k = S.kind_of(g("kind")); out = g("dir", "out") != "in"
    if g("order") is not None or g("type") is not None: return ordered(caller, q, g, root, k, out)
    try: depth, lim, cap = int(g("depth", "1")), int(g("lim", "50")), int(g("cap", "2000"))
    except ValueError as exc: raise S.Fail(400, "depth, lim and cap are numbers") from exc
    if not (1 <= depth <= 5 and 1 <= lim <= 500 and 10 <= cap <= 20000): raise S.Fail(400, "depth 1..5, lim 1..500, cap 10..20000")
    gone = S._flag(q, "ended")                                         # ended=1: ended nodes too, each marked
    cur = None
    if g("cursor"): cur = unseal(g("cursor"), [root, k, out, depth, caller], "walk")
    st = {"res": [], "seen": 0, "cursor": None}
    with S.tx(caller) as c:
        if not c.execute(S.SEE, (root,)).fetchone()[0]: raise S.Fail(404, "not found", id=root)

        def step(x, after, n):
            r = c.execute("SELECT w.node, w.seen AND (%s OR core_ended_at(w.node) IS NULL), w.more FROM core_walk_step(%s, %s, %s, %s, %s, %s) w",
                          (gone, x, k, out, after, lim, n)).fetchall()   # an ended node is stepped past: not answered, not gone through
            return [(str(a), b) for a, b, _ in r], bool(r and r[-1][2])

        def visit(path, d, cpath, descend):
            """expand path[-1]; cpath: the cursor's rest under it. Returns False when the call must stop (cursor set)."""
            after = None; batch = max(2 * (lim - len(st["res"])), 32)
            if cpath:
                after = cpath[0]
                if (len(cpath) > 1 or descend) and d < depth:
                    if not visit(path + [cpath[0]], d + 1, cpath[1:], descend): return False
            while True:
                left = cap - st["seen"]
                if left <= 0:
                    st["cursor"] = (path + [after], False) if after else (path, True); return False
                rows, more = step(path[-1], after, min(left, batch, BATCH)); batch *= 4   # small first: a dense page reads ~2x what it returns
                st["seen"] += len(rows)
                for nid, seen in rows:
                    after = nid
                    if not seen: continue
                    st["res"].append({"id": nid, "path": path[1:] + [nid], "depth": d})
                    if len(st["res"]) >= lim:
                        st["cursor"] = (path + [nid], d < depth); return False
                    if d < depth and not visit(path + [nid], d + 1, None, False): return False
                if not more or not rows: return True

        cp, ds = (cur["p"], cur["d"]) if cur else (None, False)
        visit([root], 1, cp, ds)
    ids = [r["id"] for r in st["res"]]
    body = {}
    if ids:
        with S.tx(caller) as c:
            body = {str(i): (b, e) for i, b, e in c.execute("SELECT id, left(body, 200), core_ended_at(id) IS NOT NULL FROM node"
                                                            " WHERE id = ANY(%s::uuid[]) AND core_may_see(id)", (ids,)).fetchall()}
    for r in st["res"]:
        r["body"], e = body.get(r["id"], (None, False))
        if e: r["ended"] = True
    ans = {"node": root, "kind": S.KIND_NAMES.get(k, k), "dir": "out" if out else "in", "results": st["res"]}   # no count of links stepped: it counted hidden ones (access L6)
    if st["cursor"]:
        p, d = st["cursor"]
        ans["cursor"] = SEAL.seal("walk", {"q": [root, k, out, depth, caller], "p": p[1:], "d": d})
    return ans


def list_orders(name):
    """the fields the Type core_operator() wrote at the operator's seed key type:<name> declares as list orders (`list_orders`), or []. Read as the
    operator: it is the declaration the core enforces, not a read for the caller (a Type may be the operator's alone); only these
    field names leave it, and only to refuse or allow an order the caller already named"""
    op = S.seedkeys.OPERATOR
    try: t = S.get_node(op, S.seedkeys.key_id(op, "type:" + name), {"facts_limit": ["1"], "links_limit": ["1"]})
    except S.Fail: return []
    if t.get("vouched") is not True or not S.op_wrote(t.get("by")): return []   # the exact writer (server.op_wrote)
    try: b = json.loads(t["body"]) if isinstance(t["body"], str) else t["body"]
    except ValueError: return []
    if not isinstance(b, dict) or b.get("kind") != "Type" or b.get("name") != name: return []
    lo = b.get("list_orders")
    return [f for f in lo if isinstance(f, str) and FIELD.match(f)] if isinstance(lo, list) else []


ORDER_CEILING = 5000   # links of the kind at the node: above it an ordered walk is refused (order_ceiling) until its index exists
ORDER_SCAN = 1000                                                    # nodes one ordered call passes over (visible or not), then it answers
ORDERED = """SELECT s.id, s.body, s.rev, s.by, s.at, s.h, s.v, public.core_may_see(s.id) AND (%(gone)s OR public.core_ended_at(s.id) IS NULL),
  public.core_ended_at(s.id) IS NOT NULL FROM (
  SELECT n.id, n.body, n.rev, n.by, n.at, (p.j ->> %(f)s) IS NOT NULL AS h, coalesce(p.j ->> %(f)s, '') COLLATE "C" AS v
  FROM public.link l JOIN public.node n ON n.id = {end}
  CROSS JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb END AS j) p
  WHERE {start} = %(x)s AND l.kind = %(k)s AND p.j ->> 'kind' = %(t)s
    AND (%(ah)s::boolean IS NULL OR ((p.j ->> %(f)s) IS NOT NULL, coalesce(p.j ->> %(f)s, '') COLLATE "C", n.id) < (%(ah)s, %(av)s COLLATE "C", %(ai)s::uuid))
  ORDER BY 6 DESC, 7 DESC, n.id DESC LIMIT %(b)s) s ORDER BY s.h DESC, s.v DESC, s.id DESC"""


def _ordered_lim(g, order, name):
    if not (order and name and FIELD.match(order) and KIND.match(name)): raise S.Fail(400, "an ordered walk names both order (a field) and type (a Type's name)")
    if g("depth", "1") != "1" or g("cap") is not None: raise S.Fail(400, "an ordered walk is one step (depth 1), without cap")
    try: lim = int(g("lim", "50"))
    except ValueError as exc: raise S.Fail(400, "lim is a number") from exc
    if not 1 <= lim <= 100: raise S.Fail(400, "an ordered walk: lim 1..100")
    return lim


def _ordered_take(got, after, scanned, res, lim):
    # append what the caller may see to res until lim -> (after, scanned)
    for i, body, rev, by, at, h, v, seen, e in got:
        after = (h, v, str(i)); scanned += 1
        if not seen: continue
        res.append(dict({"id": str(i), "path": [str(i)], "depth": 1, "body": body, "rev": rev, "by": str(by) if by else None,
                         "at": at.isoformat() if hasattr(at, "isoformat") else at}, **({"ended": True} if e else {})))
        if len(res) == lim: break
    return after, scanned


def ordered(caller, q, g, root, k, out):
    """walk one step in a declared order: the nodes linked to (dir in) or from (dir out) `node` by one kind whose body is a `type`,
    newest first by `order`, a field that Type declares in `list_orders` (any other field is refused); those without it come last.
    Only nodes the caller may see; each whole (body, rev, by, at); a sealed cursor and nothing else: no total, no position."""
    order, name = g("order"), g("type")
    gone = S._flag(q, "ended")                                         # ended=1: ended nodes too, each marked
    lim = _ordered_lim(g, order, name)
    qk = [root, k, out, name, order, caller]; after = (None, None, None)
    if g("cursor"): after = tuple(unseal(g("cursor"), qk, "walk", "order")["a"])
    start = "l.src" if out else "l.dst"
    sql = ORDERED.format(end="l.dst" if out else "l.src", start=start)
    res, more, b, scanned = [], False, 2 * lim, 0
    with S.tx(caller) as c:
        if not c.execute(S.SEE, (root,)).fetchone()[0]: raise S.Fail(404, "not found", id=root)
    if order not in list_orders(name): raise S.Fail(400, "order: the Type %s declares no list order %s" % (name, order))
    with S.tx(caller) as c:
        n = c.execute("SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE %s = %%s AND l.kind = %%s LIMIT %%s) s" % start, (root, k, ORDER_CEILING + 1)).fetchone()[0]  # nosec B608: start is l.src or l.dst
        if n > ORDER_CEILING:
            raise S.Fail(400, "ordered walk: more than %d links of this kind here; an ordered list this long waits for its index" % ORDER_CEILING,
                         reason="order_ceiling", ceiling=ORDER_CEILING)
        while True:
            want = min(b, ORDER_SCAN - scanned)
            rows = c.execute(sql, {"f": order, "x": root, "k": k, "t": name, "ah": after[0], "av": after[1], "ai": after[2], "b": want,
                                   "gone": gone}).fetchall()
            after, scanned = _ordered_take(rows, after, scanned, res, lim)
            if len(res) == lim: more = True; break
            if len(rows) < want: break                                           # the end of the list
            if scanned >= ORDER_SCAN: more = True; break                          # the scan bound: rows so far + the cursor
            b = min(4 * b, BATCH)
    ans = {"node": root, "kind": S.KIND_NAMES.get(k, k), "dir": "out" if out else "in", "type": name, "order": order, "results": res}
    if more: ans["cursor"] = SEAL.seal("order", {"q": qk, "a": list(after)})
    return ans


def sum_(caller, q):
    g = lambda k, d=None: (q.get(k) or [d])[0]
    n = S.U(g("node"), "node"); k = S.kind_of(g("kind")); grp = S.U(g("group"), "group"); d = g("dir", "out"); f = g("field"); of = g("of")
    if k in (1, 2, 3): raise S.Fail(400, "sum runs over links of kind same-as, in, owned_by, keeps (7) or >= 100; member, see and change are grants")
    if d not in ("in", "out"): raise S.Fail(400, "dir is in or out")
    if not f or not FIELD.match(f): raise S.Fail(400, "field is a field name")
    if of is not None and not KIND.match(of): raise S.Fail(400, "of is a kind name")
    with S.tx(caller) as c:
        r = c.execute("SELECT total::text, counted, skipped FROM core_sum(%s, %s::smallint, %s, %s, %s, %s)", (n, k, d == "out", f, grp, of)).fetchone()
    if r is None: raise S.Fail(404, "not found", id=n)
    t = r[0].rstrip("0").rstrip(".") if "." in r[0] else r[0]     # numeric as text: a whole sum is an int, any other stays exact as text
    ans = {"node": n, "kind": S.KIND_NAMES.get(k, k), "dir": d, "field": f, "group": grp, "sum": int(t) if re.fullmatch(r"-?\d+", t) else t,
           "counted": r[1], "skipped": r[2]}
    if of is not None: ans["of"] = of
    return ans
