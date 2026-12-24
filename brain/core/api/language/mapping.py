"""A mapping: how another service's answer becomes records."""

import datetime

from core.api.language import check
from core.api.language import clock as language_clock
from core.api.language import compare
from core.api.language import convert
from core.api.language import forms
from core.api.language.ops import core
from core.api.language.ops import shape
from core.api.language import paths
from core.api.language import steps
from core.api.language import values

def held_of(m, answer):
    """how many items one piece carried"""
    lst = values.each_items(answer, m["each"]) if m.get("each") else paths.MISSING
    return len(lst) if isinstance(lst, list) else 0


def more_of(m, answer):
    """next, the more, token and last forms: (another piece follows, how many items this piece carried). `more` is true only when the
    answer's root carries JSON true there. The cursor form: next_cursor"""
    n = held_of(m, answer)
    if "token" in m["next"] or "last" in m["next"]:  # another piece follows when the answer names a non-empty token
        return next_token(m, answer) is not None, n
    return paths.walk(answer, m["next"]["more"]) is True, n


def next_token(m, answer):
    """the next piece's page token (token form of next), or None. The last form: the last item's value at `last` (a non-empty text, or a
    whole number as text), while the piece carried items and, when `more` is named, the answer's root has there something other than null,
    false or "" (an outside `next` link, a has_more true): a keyset piece goes on from where the last ended"""
    if "last" in m["next"]:
        if "more" in m["next"] and paths.walk(answer, m["next"]["more"]) in (paths.MISSING, None, False, ""): return None
        return values.last_value(m, answer)
    t = paths.walk(answer, m["next"]["token"])
    return t if isinstance(t, str) and 0 < len(t) <= 2048 else None


def next_cursor(m, answer, sent, what="cursor"):
    """next.cursor (or next.keep) over one piece sent with the cursor `sent` (None: the first): next_value"""
    return next_value(m["next"][what], answer, values.each_items(answer, m["each"]), sent)


def apply_mapping(m, answer, default_items, clock=None):
    """-> (cursor or None, [(key text, fields, skipped)], how many items past max_items). Copies and converts only. default_items: the
    Limits record's mapping_items_default, for a mapping with no max_items"""
    return _apply(m, answer, default_items, False, clock)


def apply_fields(m, answer, default_items, clock=None):
    """write "fields": apply_mapping's items, with a null read as missing (not written, not skipped), and each item's
    rules `at` times -> (cursor or None, [(key text, fields, skipped, {field: the at time in UTC, or None when absent or no time})], over)"""
    return _apply(m, answer, default_items, True, clock)


def _apply(m, answer, default_items, fields_mode, clock):     # clock: the run's one clock (None: this process's own)
    cur = paths.walk(answer, m["cursor"]) if m.get("cursor") else paths.MISSING
    cursor = cur if isinstance(cur, str) and len(cur) <= 2048 else None
    if m.get("each"):
        lst = values.each_items(answer, m["each"])
        items = lst if isinstance(lst, list) else []
    else: items = [answer]
    cap = m.get("max_items", default_items); out = []
    for it in items[:cap]:
        k = paths.walk(it, m["key"])
        if isinstance(k, bool) or not isinstance(k, (str, int)) or k == "": continue
        fields, skipped = item_fields(m, it, fields_mode, clock)
        if m.get("nodes"):  # nodes: and each extra node's own fields, and the item itself (its about key reads it), not in fields
            out.append((str(k), fields, skipped, item_ats(m, it) if fields_mode else {},
                        {"nodes": [node_fields(e, it, clock) for e in m["nodes"]], "item": it})); continue
        if not fields_mode: out.append((str(k), fields, skipped)); continue
        out.append((str(k), fields, skipped, item_ats(m, it)))
    return cursor, out, max(0, len(items) - cap)


def mp_carry(m):  # arguments of the request itself, copied into each row by the worker (never from the answer)
    c = m["carry"]
    if not m.get("per_person") or not isinstance(c, list) or not 1 <= len(c) <= 4 or len(set(c)) != len(c): raise forms.Bad("carry is 1 to 4 argument names, on a per_person mapping")
    for k in c:
        forms._s(k, forms.FIELD, "carry")
        if k in m["fields"] or k in check.RESERVED or k in ("person", "on"): raise forms.Bad("carry %s names a field the mapping already writes" % k)


def mp_in(x, what):              # where a node is filed: a Collection's node id, a @seed: key, or the target below
    if steps.is_account(x): check._account(x, what)  # an account target, applied by a map step only (runs/steps.py account_in)
    elif not (isinstance(x, str) and (forms.UUID.match(x) or forms.SEED.match(x))): raise forms.Bad(what)


def mp_node(n):
    forms._keys(n, ("in", "kind", "match"), ("in", "kind", "match", "key"), "node")
    mp_in(n["in"], "node in")
    forms._s(n["kind"], forms.KIND, "node kind"); forms._s(n["match"], forms.FIELD, "node match")
    if "key" in n:  # the node at core_space_key_id(space, <prefix>:<item key>), as a keyed create
        forms._keys(n["key"], ("space", "prefix"), ("space", "prefix"), "node key")
        if not (isinstance(n["key"]["space"], str) and (forms.UUID.match(n["key"]["space"]) or forms.SEED.match(n["key"]["space"]))): raise forms.Bad("node key space is a Group's node id or a @seed: key")
        forms._s(n["key"]["prefix"], forms.FIELD, "node key prefix")


def mp_fields(f):
    if not isinstance(f, dict) or not 1 <= len(f) <= 32: raise forms.Bad("fields holds 1 to 32")
    for k, p in f.items():
        forms._s(k, forms.FIELD, "field")
        if shape.is_op(p): core.check(p, "field %s" % k, op_leaf, forms.MPATH)  # an op tree over the item
        elif isinstance(p, dict):  # a literal {value: <scalar>}: a string of at most LITERAL_MAX, a finite number, a bool or null
            forms._keys(p, ("value",), ("value",), "field %s" % k); v = p["value"]
            if not (v is None or isinstance(v, (bool, int)) or (isinstance(v, float) and compare._finite(v)) or (isinstance(v, str) and len(v) <= forms.LITERAL_MAX)):
                raise forms.Bad("field %s: a literal value is a string of at most %d, a number, a bool or null" % (k, forms.LITERAL_MAX))
        else: forms._s(p, forms.MPATH, "field path")
        if k in check.RESERVED: raise forms.Bad("field %s is reserved" % k)


NODES_MAX = 2  # the most extra nodes per item


def mp_nodes(m):
    """nodes, 1 to NODES_MAX extra nodes per item beside the item's own node. Each {key: {prefix}, target, kind, fields,
    about?}: the node at core_space_key_id(node.key.space, <prefix>:<the item's key>), so the mapping needs node.key and an
    extra node's prefix is its own (not node.key's, not another's); target is filed as node.in is; fields are mp_fields'
    grammar, written only to that node; about, one keyed target ({key, space, prefix}, read only, no hop) the node is linked to"""
    x, n = m["nodes"], m["node"]
    if not isinstance(x, list) or not 1 <= len(x) <= NODES_MAX: raise forms.Bad("nodes is 1 to %d entries" % NODES_MAX)
    if "key" not in n: raise forms.Bad("nodes needs node.key: an extra node is keyed in node.key's space")
    taken = {n["key"]["prefix"]}
    for e in x:
        forms._keys(e, ("key", "target", "kind", "fields"), ("key", "target", "kind", "fields", "about"), "nodes entry")
        forms._keys(e["key"], ("prefix",), ("prefix",), "nodes key")
        forms._s(e["key"]["prefix"], forms.FIELD, "nodes key prefix")
        if e["key"]["prefix"] in taken: raise forms.Bad("nodes key prefix is its own: not node.key's, not another's")
        taken.add(e["key"]["prefix"])
        mp_in(e["target"], "nodes target")
        forms._s(e["kind"], forms.KIND, "nodes kind")
        mp_fields(e["fields"])
        if "about" in e:
            a = e["about"]
            if not (values.is_keyed(a) and set(a) == {"key", "space", "prefix"}): raise forms.Bad("nodes about is a keyed target {key, space, prefix}")
            check._target(a, "nodes about")


def _one_value(v): return v is None or isinstance(v, (bool, int)) or (isinstance(v, float) and compare._finite(v)) or (isinstance(v, str) and len(v) <= forms.LITERAL_MAX)


def op_leaf(v, what):             # an op's literal arg in a mapping: a scalar as a literal field holds, or a list of at most INT_LIST_MAX of them
    if _one_value(v) or (isinstance(v, list) and len(v) <= convert.INT_LIST_MAX and all(_one_value(y) for y in v)): return
    raise forms.Bad("%s: an arg is an op, a string of at most %d, a number, a bool, null, or a list of at most %d of them" % (what, forms.LITERAL_MAX, convert.INT_LIST_MAX))


def mp_guards(m, f, n):  # per-field write rules, only when the mapping writes the node's fields
    r = m["rules"]
    if m.get("write") != "fields": raise forms.Bad("rules only with write fields")
    if not isinstance(r, dict) or not 1 <= len(r) <= 32: raise forms.Bad("rules holds 1 to 32")
    for k, x in r.items():
        if k not in f: raise forms.Bad("rules %s names no field of the mapping" % k)
        if x == {"once": True}: continue
        forms._keys(x, ("newer", "at"), ("newer", "at"), "rules " + k)
        forms._s(x["newer"], forms.FIELD, "rules %s newer" % k); forms._s(x["at"], forms.MPATH, "rules %s at" % k)
        if x["newer"] in f or x["newer"] in ("kind", n["match"]): raise forms.Bad("rules %s: newer names a guard field the mapping does not map, never kind or match" % k)


def mp_as(m):
    a = m.get("as", {})
    if not isinstance(a, dict) or len(a) > 32: raise forms.Bad("as")
    if "links" in m: check._links(m["links"])
    elif any(c in ("link", "link_word") for c in a.values()): raise forms.Bad("the link converters need the mapping's links")
    for k, c in a.items():
        forms._s(k, forms.FIELD, "as field")
        if c not in convert.CONVERTERS: raise forms.Bad("converter %r is not one of %s" % (c, ", ".join(convert.CONVERTERS)))


def mp_cursor(x):  # the next piece's argument as an op tree over this piece
    forms._keys(x, ("cursor", "arg"), ("cursor", "arg", "as", "keep", "limit", "resume"), "next")
    forms._s(x["arg"], forms.ARG, "next arg")
    if forms.NOCOOKIE.search(x["arg"]): raise forms.Bad("no cookie or session argument (P107)")
    if "as" in x and x["as"] != "int": raise forms.Bad("next as is int or absent")
    if "keep" in x and "resume" not in x: raise forms.Bad("next keep is what resume goes on from at the end of the list: it needs resume")
    for k in ("cursor", "keep"):
        if k not in x: continue
        if not shape.is_op(x[k]): raise forms.Bad("next %s is an op tree" % k)
        core.check(x[k], "next " + k, op_leaf, forms.NEXT_PATH)
        if core.uses_clock(x[k]): raise forms.Bad("next %s reads no clock: such a cursor never repeats" % k)


def next_value(tree, answer, items, sent):
    """next.cursor or next.keep over one piece: its roots are answer (this piece), items (its each list) and cursor (the text this piece
    was sent, absent on the first). -> a text (a whole number as text), None for null, false or "" (the end, said), or MISSING when it
    did not compute or is another type: never read as the end"""
    M = paths.MISSING; roots = {"answer": answer, "items": items if isinstance(items, list) else M, "cursor": M if sent is None else sent}
    def get(p):
        root, _, rest = p.partition("."); v = roots.get(root, M)
        return paths.walk(v, rest) if rest else v
    ok, v = core.run(tree, lambda a: (True, a), get)
    if not ok: return M
    if v is None or v is False or v == "": return None
    if forms.is_int(v): v = str(v)
    return v if isinstance(v, str) and len(v) <= 2048 else M


def mp_next(m):  # the next piece of a long answer
    x = m["next"]
    if isinstance(x, dict) and "cursor" in x: mp_cursor(x)
    elif isinstance(x, dict) and "last" in x:  # keyset: the next piece goes on from the last item's value (its path
        forms._keys(x, ("last", "arg"), ("last", "arg", "more", "limit", "resume"), "next")   # in the item) in one argument, the order fixed in the call
        forms._s(x["last"], forms.MPATH, "next last"); forms._s(x["arg"], forms.ARG, "next arg")
        if "more" in x: forms._s(x["more"], forms.MPATH, "next more")
        if forms.NOCOOKIE.search(x["arg"]): raise forms.Bad("no cookie or session argument (P107)")
    elif isinstance(x, dict) and "token" in x:  # a page token the answer names, sent back in one argument
        forms._keys(x, ("token", "arg"), ("token", "arg", "limit", "resume"), "next"); forms._s(x["token"], forms.MPATH, "next token"); forms._s(x["arg"], forms.ARG, "next arg")
        if forms.NOCOOKIE.search(x["arg"]): raise forms.Bad("no cookie or session argument (P107)")
    else:
        forms._keys(x, ("more", "offset"), ("more", "offset", "limit", "resume"), "next")
        forms._s(x["more"], forms.MPATH, "next more"); forms._s(x["offset"], forms.ARG, "next offset")
        if forms.NOCOOKIE.search(x["offset"]): raise forms.Bad("no cookie or session argument (P107)")
    if "limit" in x and not (forms.is_int(x["limit"]) and x["limit"] >= 1): raise forms.Bad("next limit is a whole number, at least 1 (its top: the Limits record)")
    if "resume" in x and x["resume"] is not True: raise forms.Bad("next resume is true or absent")  # the cursor kept per for_each node
    if "each" not in m: raise forms.Bad("next needs each: the pieces are counted in items")
    if "cursor" in m: raise forms.Bad("next keeps its own cursor: a mapping has cursor or next, not both")


def value_times(v, ctx):       # {copy, times} is {copy, by: [], times, per: 1}: one evaluator computes every multiplied value
    return value_multiplied(v, ctx)


def value_multiplied(v, ctx):     # whole numbers >= 0 multiplied, times 10^k, floor-divided by per; exact, every step at most 2^53
    out = 1
    for path in [v["copy"]] + list(v.get("by", [])):
        x = values.at_path(path, ctx); w = None if x is paths.MISSING else values.whole(x)
        if w is None or w < 0: return (False, None)
        out *= w
        if out > 2 ** 53: return (False, None)
    out *= v.get("times", 1)
    if out > 2 ** 53: return (False, None)
    return (True, out // v.get("per", 1))


def value_now(v, ctx):  # the run's one clock (clock.clock_of), never the caller's
    t = language_clock.now_time(v, language_clock.clock_of(ctx))  # None past 366 days ahead
    return (t is not None, t)


def value_as(v, ctx):
    if v["as"] == "link":
        x = values.at_path(v["copy"], ctx)
        r = None if x is paths.MISSING else convert.first_link(x, [{"host": h, "sub": True, "path": v.get("path_prefix", "/"), "word": ""} for h in v.get("hosts", ())])
        return (True, r[0]) if r else (False, None)
    if v["as"] == "at_host":
        x = values.at_path(v["copy"], ctx); d = None if x is paths.MISSING else convert.at_host(x)
        return (d is not None, d)
    # epoch_ms: never a guess; not whole thousandths of a second in a sane range is absent
    x = values.at_path(v["copy"], ctx); w = None if x is paths.MISSING else values.whole(x)
    if w is None or not 0 < w < 32503680000000: return (False, None)
    return True, datetime.datetime.fromtimestamp(w / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def item_fields(m, it, fields_mode, clock=None):
    fields, skipped = {}, []
    for f, p in m["fields"].items():
        if shape.is_op(p):  # an op tree: its gets read the item; absent writes nothing
            ok, x = core.run(p, lambda a: (True, a), lambda q: paths.walk(it, q), clock)
            x = x if ok else paths.MISSING
        else: x = p["value"] if isinstance(p, dict) else paths.walk(it, p)  # a literal as it is, else the path in the item
        # a missing path writes nothing, never a guess (fields, or a literal: nor a null)
        if x is paths.MISSING or ((fields_mode or isinstance(p, dict)) and x is None): continue
        ok, v = convert.convert(m.get("as", {}).get(f), x, m.get("links"))
        if ok: fields[f] = v
        else: skipped.append(f)
    return fields, skipped


def node_fields(e, it, clock=None):
    """an extra node's own fields over the item (mapping.v1 nodes): write fields' reading, a null or missing value writes no field; no
    converter (an op tree converts); a value that does not convert is left out"""
    return item_fields({"fields": e["fields"]}, it, True, clock)[0]


def item_ats(m, it):
    ats = {}
    for f, r in (m.get("rules") or {}).items():
        if "at" in r:
            ok, t = convert.convert("time", paths.walk(it, r["at"]))
            ats[f] = t if ok else None
    return ats
