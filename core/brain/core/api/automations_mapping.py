"""automations_mapping.py · the pieces of apply_mapping and check_mapping (carry, node, fields, guards, values, converters, items). Every automations global is read as automations.NAME at call time."""
import datetime, re
import automations, automations_ops


def mp_carry(m):                # 30 Nov 2026: arguments of the request itself, copied into each row by the worker (never from the answer)
    c = m["carry"]
    if not m.get("per_person") or not isinstance(c, list) or not 1 <= len(c) <= 4 or len(set(c)) != len(c): raise automations.Bad("carry is 1 to 4 argument names, on a per_person mapping")
    for k in c:
        automations._s(k, automations.FIELD, "carry")
        if k in m["fields"] or k in automations.RESERVED or k in ("person", "on"): raise automations.Bad("carry %s names a field the mapping already writes" % k)


def mp_in(x, what):              # where a node is filed: a Collection's node id, a @seed: key, or the target below
    if automations.is_account(x): automations._account(x, what)     # 12 Dec 2026: rule 23's account target, applied by a map step only (worker)
    elif not (isinstance(x, str) and (automations.UUID.match(x) or automations.SEED.match(x))): raise automations.Bad(what)


def mp_node(n):
    automations._keys(n, ("in", "kind", "match"), ("in", "kind", "match", "key"), "node")
    mp_in(n["in"], "node in")
    automations._s(n["kind"], automations.KIND, "node kind"); automations._s(n["match"], automations.FIELD, "node match")
    if "key" in n:                  # 12 Dec 2026: the node at core_space_key_id(space, <prefix>:<item key>), as a keyed create (rule 19)
        automations._keys(n["key"], ("space", "prefix"), ("space", "prefix"), "node key")
        if not (isinstance(n["key"]["space"], str) and (automations.UUID.match(n["key"]["space"]) or automations.SEED.match(n["key"]["space"]))): raise automations.Bad("node key space is a Group's node id or a @seed: key")
        automations._s(n["key"]["prefix"], automations.FIELD, "node key prefix")


def mp_fields(f):
    if not isinstance(f, dict) or not 1 <= len(f) <= 32: raise automations.Bad("fields holds 1 to 32")
    for k, p in f.items():
        automations._s(k, automations.FIELD, "field")
        if automations_ops.is_op(p): automations_ops.check(p, "field %s" % k, op_leaf, automations.MPATH)   # 14 Dec 2026: an op tree over the item
        elif isinstance(p, dict):     # 13 Dec 2026: a literal {value: <scalar>}: a string of at most LITERAL_MAX, a finite number, a bool or null
            automations._keys(p, ("value",), ("value",), "field %s" % k); v = p["value"]
            if not (v is None or isinstance(v, (bool, int)) or (isinstance(v, float) and automations._finite(v)) or (isinstance(v, str) and len(v) <= automations.LITERAL_MAX)):
                raise automations.Bad("field %s: a literal value is a string of at most %d, a number, a bool or null" % (k, automations.LITERAL_MAX))
        else: automations._s(p, automations.MPATH, "field path")
        if k in automations.RESERVED: raise automations.Bad("field %s is reserved" % k)


NODES_MAX = 2                     # 19 Dec 2026: at most two extra nodes per item


def mp_nodes(m):
    """19 Dec 2026: nodes, 1 to NODES_MAX extra nodes per item beside the item's own node. Each {key: {prefix}, target, kind, fields,
    about?}: the node at core_space_key_id(node.key.space, <prefix>:<the item's key>), so the mapping needs node.key and an
    extra node's prefix is its own (not node.key's, not another's); target is filed as node.in is; fields are mp_fields'
    grammar, written only to that node; about, one keyed target ({key, space, prefix}, read only, no hop) the node is linked to"""
    x, n = m["nodes"], m["node"]
    if not isinstance(x, list) or not 1 <= len(x) <= NODES_MAX: raise automations.Bad("nodes is 1 to %d entries" % NODES_MAX)
    if "key" not in n: raise automations.Bad("nodes needs node.key: an extra node is keyed in node.key's space")
    taken = {n["key"]["prefix"]}
    for e in x:
        automations._keys(e, ("key", "target", "kind", "fields"), ("key", "target", "kind", "fields", "about"), "nodes entry")
        automations._keys(e["key"], ("prefix",), ("prefix",), "nodes key")
        automations._s(e["key"]["prefix"], automations.FIELD, "nodes key prefix")
        if e["key"]["prefix"] in taken: raise automations.Bad("nodes key prefix is its own: not node.key's, not another's")
        taken.add(e["key"]["prefix"])
        mp_in(e["target"], "nodes target")
        automations._s(e["kind"], automations.KIND, "nodes kind")
        mp_fields(e["fields"])
        if "about" in e:
            a = e["about"]
            if not (automations.is_keyed(a) and set(a) == {"key", "space", "prefix"}): raise automations.Bad("nodes about is a keyed target {key, space, prefix}")
            automations._target(a, "nodes about")


def _scalar(v): return v is None or isinstance(v, (bool, int)) or (isinstance(v, float) and automations._finite(v)) or (isinstance(v, str) and len(v) <= automations.LITERAL_MAX)


def op_leaf(v, what):             # an op's literal arg in a mapping: a scalar as a literal field holds, or a list of at most INT_LIST_MAX of them
    if _scalar(v) or (isinstance(v, list) and len(v) <= automations.INT_LIST_MAX and all(_scalar(y) for y in v)): return
    raise automations.Bad("%s: an arg is an op, a string of at most %d, a number, a bool, null, or a list of at most %d of them" % (what, automations.LITERAL_MAX, automations.INT_LIST_MAX))


def mp_guards(m, f, n):                # 12 Dec 2026: per-field write rules, only when the mapping writes the node's fields
    r = m["rules"]
    if m.get("write") != "fields": raise automations.Bad("rules only with write fields")
    if not isinstance(r, dict) or not 1 <= len(r) <= 32: raise automations.Bad("rules holds 1 to 32")
    for k, x in r.items():
        if k not in f: raise automations.Bad("rules %s names no field of the mapping" % k)
        if x == {"once": True}: continue
        automations._keys(x, ("newer", "at"), ("newer", "at"), "rules " + k)
        automations._s(x["newer"], automations.FIELD, "rules %s newer" % k); automations._s(x["at"], automations.MPATH, "rules %s at" % k)
        if x["newer"] in f or x["newer"] in ("kind", n["match"]): raise automations.Bad("rules %s: newer names a guard field the mapping does not map, never kind or match" % k)


def mp_as(m):
    a = m.get("as", {})
    if not isinstance(a, dict) or len(a) > 32: raise automations.Bad("as")
    if "links" in m: automations._links(m["links"])
    elif any(c in ("link", "link_word") for c in a.values()): raise automations.Bad("the link converters need the mapping's links")
    for k, c in a.items():
        automations._s(k, automations.FIELD, "as field")
        if c not in automations.CONVERTERS: raise automations.Bad("converter %r is not one of %s" % (c, ", ".join(automations.CONVERTERS)))


def mp_cursor(x):                                          # 15 Dec 2026: the next piece's argument as an op tree over this piece
    automations._keys(x, ("cursor", "arg"), ("cursor", "arg", "as", "keep", "limit", "resume"), "next")
    automations._s(x["arg"], automations.ARG, "next arg")
    if automations.NOCOOKIE.search(x["arg"]): raise automations.Bad("no cookie or session argument (P107)")
    if "as" in x and x["as"] != "int": raise automations.Bad("next as is int or absent")
    if "keep" in x and "resume" not in x: raise automations.Bad("next keep is what resume goes on from at the end of the list: it needs resume")
    for k in ("cursor", "keep"):
        if k not in x: continue
        if not automations_ops.is_op(x[k]): raise automations.Bad("next %s is an op tree" % k)
        automations_ops.check(x[k], "next " + k, op_leaf, automations.NEXT_PATH)
        if automations_ops.uses_clock(x[k]): raise automations.Bad("next %s reads no clock: such a cursor never repeats" % k)


def next_value(tree, answer, items, sent):
    """next.cursor or next.keep over one piece: its roots are answer (this piece), items (its each list) and cursor (the text this piece
    was sent, absent on the first). -> a text (a whole number as text), None for null, false or "" (the end, said), or MISSING when it
    did not compute or is another type: never read as the end"""
    M = automations.MISSING; roots = {"answer": answer, "items": items if isinstance(items, list) else M, "cursor": M if sent is None else sent}
    def get(p):
        root, _, rest = p.partition("."); v = roots.get(root, M)
        return automations.walk(v, rest) if rest else v
    ok, v = automations_ops.run(tree, lambda a: (True, a), get)
    if not ok: return M
    if v is None or v is False or v == "": return None
    if automations.is_int(v): v = str(v)
    return v if isinstance(v, str) and len(v) <= 2048 else M


def mp_next(m):                                            # the next piece of a long answer (28 Nov 2026)
    x = m["next"]
    if isinstance(x, dict) and "cursor" in x: mp_cursor(x)
    elif isinstance(x, dict) and "last" in x:             # 14 Dec 2026: keyset: the next piece goes on from the last item's value (its path
        automations._keys(x, ("last", "arg"), ("last", "arg", "more", "limit", "resume"), "next")   # in the item) in one argument, the order fixed in the call
        automations._s(x["last"], automations.MPATH, "next last"); automations._s(x["arg"], automations.ARG, "next arg")
        if "more" in x: automations._s(x["more"], automations.MPATH, "next more")
        if automations.NOCOOKIE.search(x["arg"]): raise automations.Bad("no cookie or session argument (P107)")
    elif isinstance(x, dict) and "token" in x:            # cal.2 (1 Dec 2026): a page token the answer names, sent back in one argument
        automations._keys(x, ("token", "arg"), ("token", "arg", "limit", "resume"), "next"); automations._s(x["token"], automations.MPATH, "next token"); automations._s(x["arg"], automations.ARG, "next arg")
        if automations.NOCOOKIE.search(x["arg"]): raise automations.Bad("no cookie or session argument (P107)")
    else:
        automations._keys(x, ("more", "offset"), ("more", "offset", "limit", "resume"), "next")
        automations._s(x["more"], automations.MPATH, "next more"); automations._s(x["offset"], automations.ARG, "next offset")
        if automations.NOCOOKIE.search(x["offset"]): raise automations.Bad("no cookie or session argument (P107)")
    if "limit" in x and not (automations.is_int(x["limit"]) and x["limit"] >= 1): raise automations.Bad("next limit is a whole number, at least 1 (its top: the Limits record)")
    if "resume" in x and x["resume"] is not True: raise automations.Bad("next resume is true or absent")   # 13 Dec 2026: the cursor kept per for_each node
    if "each" not in m: raise automations.Bad("next needs each: the pieces are counted in items")
    if "cursor" in m: raise automations.Bad("next keeps its own cursor: a mapping has cursor or next, not both")


def value_times(v, ctx):       # {copy, times} is {copy, by: [], times, per: 1}: one evaluator computes every multiplied value
    return value_multiplied(v, ctx)


def value_multiplied(v, ctx):     # whole numbers >= 0 multiplied, times 10^k, floor-divided by per; exact, every step at most 2^53
    out = 1
    for path in [v["copy"]] + list(v.get("by", [])):
        x = automations.at_path(path, ctx); w = None if x is automations.MISSING else automations.whole(x)
        if w is None or w < 0: return (False, None)
        out *= w
        if out > 2 ** 53: return (False, None)
    out *= v.get("times", 1)
    if out > 2 ** 53: return (False, None)
    return (True, out // v.get("per", 1))


def value_now(v, ctx):             # the run's one clock (automations.clock_of), never the caller's
    t = automations.now_time(v, automations.clock_of(ctx))        # review nit: the same bounds as the check
    return (t is not None, t)


def value_as(v, ctx):
    if v["as"] == "link":
        x = automations.at_path(v["copy"], ctx)
        r = None if x is automations.MISSING else automations.first_link(x, [{"host": h, "sub": True, "path": v.get("path_prefix", "/"), "word": ""} for h in v.get("hosts", ())])
        return (True, r[0]) if r else (False, None)
    if v["as"] == "at_host":
        x = automations.at_path(v["copy"], ctx); d = None if x is automations.MISSING else automations.at_host(x)
        return (d is not None, d)
    x = automations.at_path(v["copy"], ctx); w = None if x is automations.MISSING else automations.whole(x)      # epoch_ms: never a guess; not whole thousandths of a second in a sane range is absent
    if w is None or not 0 < w < 32503680000000: return (False, None)
    return True, datetime.datetime.fromtimestamp(w / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def conv_string(x): return (True, x if isinstance(x, str) else ("true" if x is True else "false" if x is False else str(x))) if isinstance(x, (str, int, float, bool)) else (False, None)


def conv_int_list(x):             # 12 Dec 2026: a list of at most INT_LIST_MAX whole numbers, each as "int" reads it; else absent
    if not isinstance(x, list) or len(x) > automations.INT_LIST_MAX: return False, None
    got = [automations.convert("int", y) for y in x]
    return (True, [v for _, v in got]) if all(ok for ok, _ in got) else (False, None)


def conv_first_https(x):                  # 30 Nov 2026: the first https link in a text (e.g. a link inside a longer text), as it is
    u = next(automations.https_links(x), None) if isinstance(x, str) else None
    return (True, u) if u else (False, None)


def conv_int(x):
    if automations.is_int(x): return True, x
    if isinstance(x, float) and x.is_integer(): return True, int(x)
    if isinstance(x, str) and re.fullmatch(r"-?[0-9]{1,18}", x): return True, int(x)
    return False, None


def conv_self_status(x):          # cal.2 (1 Dec 2026): a list of attendees -> the responseStatus of the ONE entry with self true
    mine = [a for a in x if isinstance(a, dict) and a.get("self") is True] if isinstance(x, list) else []
    return (True, mine[0]["responseStatus"]) if len(mine) == 1 and mine[0].get("responseStatus") in automations.SELF_STATUS else (False, None)


def conv_time(x):
    if not isinstance(x, str) or not automations.TIME.match(x): return False, None
    try: t = datetime.datetime.fromisoformat(x.replace("Z", "+00:00"))
    except ValueError: return False, None
    return True, t.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def item_fields(m, it, fields_mode, clock=None):
    fields, skipped = {}, []
    for f, p in m["fields"].items():
        if automations_ops.is_op(p):                                         # an op tree (14 Dec 2026): its gets read the item; absent writes nothing
            ok, x = automations_ops.run(p, lambda a: (True, a), lambda q: automations.walk(it, q), clock)
            x = x if ok else automations.MISSING
        else: x = p["value"] if isinstance(p, dict) else automations.walk(it, p)    # a literal (13 Dec 2026) as it is, else the path in the item
        if x is automations.MISSING or ((fields_mode or isinstance(p, dict)) and x is None): continue   # a missing path writes nothing, never a guess (fields, or a literal: nor a null)
        ok, v = automations.convert(m.get("as", {}).get(f), x, m.get("links"))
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
            ok, t = automations.convert("time", automations.walk(it, r["at"]))
            ats[f] = t if ok else None
    return ats
