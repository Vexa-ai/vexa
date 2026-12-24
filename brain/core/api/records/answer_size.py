"""An answer cut to the bytes its caller asked for, always at the end of an entry."""

import json

from core.api.records import kinds
from core.api.records import nodes

PIECES = ("body", "meter", "filed_in", "facts", "links", "grants")    # include=a,b names them; they take the room in this order
NEXT = {"facts": lambda x: x["id"], "links": lambda x: "%s:%s:%s" % (x["dir"], kinds.KINDS.get(x["kind"], x["kind"]), x["id"]),
        "grants": lambda x: "%s:%s:%s" % (x["dst"], x["holder"], kinds.KINDS.get(x["kind"], x["kind"]))}   # the cursor after an item (facts_before, links_after, grants_after); a kind's name reads back as its number


def answer_bytes(v):
    """bytes of v as both doors write it: the REST answer and the tool's text are json.dumps(v, default=str)"""
    return len(json.dumps(v, default=str))


def entry_bytes(k, v):
    """bytes one more field k: v adds to an answer (', "k": v')"""
    return 4 + len(json.dumps(k)) + answer_bytes(v)


def fit(d, inc, fields, body_from, room):
    """d cut to the pieces in inc and to room bytes, the pieces taking the room in PIECES order. The head always comes. A list stops
    before the first item that would pass room, and its *_next reads on from the last item answered; an item that alone would pass it
    is named with its bytes, and its `next` reads on past it. left_out names every cut ({name, bytes?, next?}) and comes on top of
    room: it is the one thing an answer carries beyond max_bytes. The one place an answer's bytes are counted (get_node, get_nodes)."""
    keep, left = {}, []
    room -= answer_bytes({k: d[k] for k in nodes.HEAD if k in d})          # `ended` only on an ended node
    for p in PIECES + ("grants_hidden",):                               # grants_hidden comes with grants
        if ("grants" if p == "grants_hidden" else p) not in inc or p not in d: continue
        v = d[p]
        if p == "body":
            got, e = fit_body(v, fields, body_from, room)
            keep.update(got); room -= sum(entry_bytes(k, x) for k, x in got.items())
            if e: left.append(e)
            continue
        if p in NEXT:                                                   # facts, links, grants: item by item
            got, cur, used, e = fit_items(p, v, d.get(p + "_next"), room, NEXT[p])
            if got is not None: keep[p], keep[p + "_next"] = got, cur; room -= used
            if e: left.append(e)
            continue
        if entry_bytes(p, v) > room: left.append({"name": p, "bytes": answer_bytes(v)}); continue
        keep[p] = v; room -= entry_bytes(p, v)
    out = {k: (keep[k] if k in keep else d[k]) for k in d if k in nodes.HEAD or k in keep}  # the order get_node answers its fields in
    out.update((k, x) for k, x in keep.items() if k not in out)                         # what only a cut adds: body_next, fields_bytes
    if left: out["left_out"] = left
    return out


def fit_items(p, v, nxt, room, after, nkey=None):
    """-> (items, cursor, bytes, left_out entry or None): list p's items in order while they fit room beside their cursor field nkey
    (default p_next), which is nxt when all fit, else after(the last item answered). When the first item alone would pass room, none
    is answered, and the entry names its bytes and the cursor past it. find's results take the room through it too."""
    nkey = nkey or p + "_next"
    got, used = [], entry_bytes(p, [])
    for x in v:
        c = answer_bytes(x) + (2 if got else 0)
        if used + c + entry_bytes(nkey, after(x)) > room: break
        got.append(x); used += c
    if len(got) < len(v) and not got: return None, None, 0, {"name": p, "bytes": answer_bytes(v[0]), "next": after(v[0])}
    cur = nxt if len(got) == len(v) else after(got[-1])
    if used + entry_bytes(nkey, cur) > room: return None, None, 0, {"name": p, "bytes": answer_bytes(v)}
    return got, cur, used + entry_bytes(nkey, cur), (None if len(got) == len(v) else {"name": p, "next": cur})


def fit_body(b, fields, body_from, room):
    """-> (answer fields, left_out entry or None) for a body in room bytes: whole when it fits. fields: only those top-level fields of a
    JSON object body, each whole; body_from: the one field named, when its value is text, from that character on, as far as fits, with
    body_next where it stops. A JSON object body that does not fit comes as fields_bytes ({field: bytes of the body with that field
    alone}); any other body that does not fit, or that fields cannot pick from, is named in left_out with its bytes."""
    o = None
    if fields or entry_bytes("body", b) > room:
        try: o = json.loads(b)
        except ValueError: pass
        if not isinstance(o, dict): o = None
    if fields:
        if o is None: return {}, {"name": "body", "bytes": answer_bytes(b)}
        o = {k: o[k] for k in fields if k in o}
        f = fields[0]
        if len(fields) == 1 and isinstance(o.get(f), str) and (body_from or entry_bytes("body", json.dumps(o, separators=(",", ":"))) > room):
            return text_from(f, o[f], body_from, room)
        b = json.dumps(o, separators=(",", ":"))
    if entry_bytes("body", b) <= room: return {"body": b}, None
    if o is None: return {}, {"name": "body", "bytes": answer_bytes(b)}
    sizes = {k: answer_bytes(json.dumps({k: x}, separators=(",", ":"))) for k, x in o.items()}
    return ({"fields_bytes": sizes} if entry_bytes("fields_bytes", sizes) <= room else {}), {"name": "body", "bytes": answer_bytes(b)}


def text_from(f, s, start, room):
    """the body {f: s[start:end]} for the largest end that fits room (bytes grow with end), with body_next = end while text is left"""
    rest = s[start:]
    def body(n): return json.dumps({f: rest[:n]}, separators=(",", ":"))
    def fits(n): return entry_bytes("body", body(n)) + (entry_bytes("body_next", start + n) if n < len(rest) else 0) <= room
    lo, hi = 0, max(0, min(len(rest), room))                           # a character is one byte or more
    if fits(hi): lo = hi
    while lo < hi:                                                      # else the largest n that fits, by halves
        m = (lo + hi + 1) // 2
        if fits(m): lo = m
        else: hi = m - 1
    if not fits(lo) or (lo == 0 and rest): return {}, {"name": "body", "bytes": answer_bytes(body(len(rest)))}
    if lo == len(rest): return {"body": body(lo)}, None
    return {"body": body(lo), "body_next": start + lo}, {"name": "body", "next": start + lo}
