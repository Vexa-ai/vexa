"""states_path.py · the chains, dependencies and schedule behind path_of. Every states global is read as states.NAME at call time."""
import re
import states


def opn(c): return bool(c) and not c.get("done") and not c.get("dropped")


def mark(c, hf, HM, AK):
    f = c.get("f") or {}
    if c.get("request"): return AK.get(str(f.get("ask_kind") or "")) or "approval"
    v = str(f.get(hf) if f.get(hf) is not None else "")
    return v if v in HM else ""


def mods_of(t):
    MODS = {}
    for m, x in ((t or {}).get("modules") or {}).items():
        x = x or {}
        if x.get("layer"):
            MODS[m.lower()] = x["layer"]
            if x.get("name"): MODS[str(x["name"]).lower()] = x["layer"]
    return MODS


def layer(c, R, MODS):
    f = (c or {}).get("f") or {}; v = f.get(R["layers"].get("field") or "layer")
    if v: return str(v)
    return MODS.get(str(f.get("module") or "").strip().lower(), "")


def weight(c, t, DONE):
    if not opn(c): return 0
    f = c.get("f") or {}
    lc = [str(x) for x in f["lifecycle"]] if isinstance(f.get("lifecycle"), list) and f["lifecycle"] else \
         [x.get("name") for x in (t or {}).get("stages") or [] if isinstance(x, dict) and x.get("name")]
    s = states.stage_of(f); i = lc.index(s) if s in lc else -1
    if i < 0 and f.get("waiting_from") and str(f["waiting_from"]) in lc: i = lc.index(str(f["waiting_from"]))
    e = next((j for j, n in enumerate(lc) if n in DONE), len(lc))  # the first stage in the Type's terms.done is the last step
    return 1 if i < 0 else max(1, e - i)


def deps_of(keys, by, err):
    deps = {}
    for k in keys:
        c = by[k]
        if c.get("deps") is None:
            if opn(c): err["notRead"].append(k)
            deps[k] = []; continue
        ds = []
        for x in c["deps"]:
            if x not in by: err["broken"].append({"from": k, "to": x}); continue
            if by[x].get("dropped"):
                if opn(c): err["broken"].append({"from": k, "to": x, "dropped": True})
                continue
            if x not in ds: ds.append(x)
        deps[k] = ds
    return deps


def cycles(keys, deps, err):
    """marks the keys on a cycle (into err["cycle"]) -> {key: 1}"""
    col, in_cycle = {}, {}
    def visit(k, stack):
        col[k] = 1; stack.append(k)
        for x in deps[k]:
            if col.get(x) == 1:
                cyc = stack[stack.index(x):]
                for y in cyc: in_cycle[y] = 1
                err["cycle"].append(cyc + [x])
            elif not col.get(x): visit(x, stack)
        stack.pop(); col[k] = 2
    for k in keys:
        if not col.get(k): visit(k, [])
    return in_cycle


def kind_of(c, mk, dep_lays, R):
    """how an item is worked: you (a person's act), auto, or by its own wording"""
    f = c.get("f") or {}; nm = str(f.get("short") or c.get("name") or "")
    if mk:
        if str(f.get("ask_kind") or "") != R["layers"].get("deploy_ask"): return "you"
        NY = R["layers"].get("no_yes") or []
        return "auto" if dep_lays and all(x in NY for x in dep_lays) else "you"
    if re.match(r"(?i)^design\b", nm) or (states.stage_of(f) == "Proposed" and str(f.get("awaiting") or "") == "design OK"): return "design"
    if f.get("hold") is not None and f.get("hold") != "": return "hold"
    return "build"


def longest(keys, by, dag, W):
    """the heaviest chain under each key -> (dist, memo)"""
    dist, memo = {}, {}
    def D(k):
        if k in dist: return dist[k]
        dist[k] = W[k]; b, bk = 0, None
        for x in dag(k):
            if not opn(by[x]): continue
            v = D(x)
            if v > b or (v == b and bk is not None and x < bk): b, bk = v, x
        dist[k] = W[k] + b; memo[k] = bk
        return dist[k]
    for k in keys: D(k)
    return dist, memo


def schedule(keys, by, dag, dur, now, blocked):
    """start and finish of each open key -> (es, ef, the keys with no size)"""
    es, ef, miss = {}, {}, []
    def P(k):
        if ef.get(k) is not None: return ef[k]
        c = by[k]
        if not opn(c): ef[k] = None; return None
        base = (blocked or {}).get(k, now)                       # R13: a blocked card starts at its last movement, never now
        ef[k] = base; s = base
        for x in dag(k):
            v = P(x)
            if v is not None and v > s: s = v
        m = dur(k)
        if m is None: miss.append(k)
        es[k] = s; ef[k] = s + (m or 0) * 60000
        return ef[k]
    for k in keys: P(k)
    return es, ef, miss


def by_key(cs):
    by, keys = {}, []
    for c in cs or []:
        if c and c.get("key") and c["key"] not in by: by[c["key"]] = c; keys.append(c["key"])
    return by, keys


def kinds(keys, by, deps, R, MODS, hf, HM, AK):
    kind = {}; lay = {k: layer(by.get(k), R, MODS) for k in keys}
    for k in keys: kind[k] = kind_of(by[k], mark(by.get(k) or {}, hf, HM, AK), [lay[x] for x in deps[k]], R)
    return kind


def dur(t, c, kind_k, HB):
    m = states.duration(t, c.get("f"))
    return max(m or 0, HB) if kind_k == "you" else m


def tips(keys, shown, GD, succ): return [k for k in keys if shown(k) and (GD.get(k) or not any(shown(s) for s in succ[k]))]


def open_of(ks, by): return [k for k in ks if opn(by[k])]


def loose(ends, by, GD): return [k for k in ends if not GD.get(k) and opn(by[k]) and not by[k].get("request")]


def dag(deps, in_cycle, k): return [x for x in deps[k] if not (in_cycle.get(k) and in_cycle.get(x))]


def shown(c, linked, gd, all_, hist):
    return (bool(linked) or bool(gd) or (bool(all_) and not c.get("request"))) and not c.get("dropped") and (opn(c) or (hist and c.get("done")))


def linked(keys, dag):
    linked = {}
    for k in keys:
        for x in dag(k): linked[k] = 1; linked[x] = 1
    return linked


def succ(keys, dag):
    succ = {k: [] for k in keys}
    for k in keys:
        for x in dag(k): succ[x].append(k)
    return succ


def top_of(ends, by, dist):
    """the open tip with the longest chain, the least key on a tie -> (its weight, key)"""
    cp, last = 0, None
    for k in ends:
        if not opn(by[k]): continue
        if dist[k] > cp or (dist[k] == cp and last is not None and k < last): cp, last = dist[k], k
    return cp, last


def goal_finish(keys, ef, shown):
    fin = None
    for k in keys:
        if ef.get(k) is not None and shown(k) and (fin is None or ef[k] > fin): fin = ef[k]
    return fin


def now_pick(chain, by, deps):
    """the first key on the chain with everything it needs done and nothing it needs"""
    for k in chain:
        if all(by[x].get("done") for x in deps[k]) and not by[k].get("needs"): return k
    return None


def your_time(chain, kind, by, R, HB):
    your = 0.0
    for k in chain:
        if kind[k] == "you": your += max(states.minutes((by[k].get("f") or {}).get("takes"), R["units"]) or 0, HB)
    return your


def delivered_of(keys, by, scope, dur):
    SC = set(scope) if scope is not None else None
    dm = rm = 0.0; du = []; dc = tc = 0
    for k in keys:
        c = by[k]
        if c.get("dropped") or (SC is not None and k not in SC): continue
        tc += 1
        if c.get("done"): dc += 1
        m = dur(k)
        if m is None: du.append(k); continue
        if c.get("done"): dm += m
        elif opn(c): rm += m
    return {"by_time": dm / (dm + rm) if (dm + rm) > 0 else None, "done_min": dm, "remaining_min": rm, "unsized": du, "done": dc,
            "total": tc, "by_count": dc / tc if tc else None}
