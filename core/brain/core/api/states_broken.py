"""states_broken.py · which checks apply to an item and how each is judged. Every states global is read as states.NAME at call time."""
import states


def applies_state(types, a, item, st):
    if a.get("stage") and st not in a["stage"] and not (a.get("or_ready") and states._ready(types, item)): return False
    if a.get("not_stage") and st in a["not_stage"]: return False
    return not (a.get("status") and st not in a["status"])


def x_event(x):
    """the event of a fact body (None when the body is not an object)"""
    return (x.get("body") or {}).get("event") if isinstance(x.get("body"), dict) else None


def own_move(f, hb):
    best, src = None, None
    le = f.get("last_event") if isinstance(f.get("last_event"), dict) else None
    if le and states.ms(le.get("at")) is not None and not states.is_hb(hb, "event", le.get("event")): best, src = states.ms(le.get("at")), {"last_event": le.get("at")}
    lf = f.get("last_fact") if isinstance(f.get("last_fact"), dict) else None
    if lf and states.ms(lf.get("at")) is not None and not states.is_hb(hb, states.fact_kind(lf), states.lf_event(lf)) and (best is None or states.ms(lf["at"]) > best):
        best, src = states.ms(lf["at"]), {"last_fact": lf.get("at")}
    return best, src


def newer_fact(x, K, hb, best):
    """a fact of kinds K that counts as movement (no heartbeat) and is newer than best"""
    if str(x.get("source") or "").startswith(states.OWN_SOURCES): return False      # the sweep's own state facts are not the card moving
    return states.fact_kind(x) in K and states.ms(x.get("at")) is not None and not states.is_hb(hb, states.fact_kind(x), x_event(x)) and (best is None or states.ms(x["at"]) > best)


def hb_own(f, hb):
    b = None
    le = f.get("last_event") if isinstance(f.get("last_event"), dict) else None
    if le and states.is_hb(hb, "event", le.get("event")) and states.ms(le.get("at")) is not None: b = states.ms(le.get("at"))
    lf = f.get("last_fact") if isinstance(f.get("last_fact"), dict) else None
    if lf and states.is_hb(hb, states.fact_kind(lf), states.lf_event(lf)) and states.ms(lf.get("at")) is not None and (b is None or states.ms(lf["at"]) > b): b = states.ms(lf["at"])
    return b


def open_free(types, item, r, ws, st, now):
    """the open waits outside the own one, none while a step is fresh; NR when that cannot be told"""
    gf = r.get("gate_field"); own = (r.get("own_gate") or {}).get(st) or []
    gated = lambda w: (types.get(w.get("kind")) is not None and states.terms_of(types.get(w.get("kind"))).get("answered_closes")
                       and (w.get(gf) if gf else None) in own)
    if st in (r.get("fresh_ok") or []):
        byk = {w["key"]: w for w in ws}
        op = [k for k in states._open_waits(types, item) if not gated(byk[k])]
    else: op = [w["key"] for w in ws if states._end_open(types, w) and states.terms_of(types.get(w.get("kind"))).get("answered_closes") and not gated(w)]
    if op:
        x = states._silent(item, r, now)
        if x == "not read": return states.NR
        if not x: op = []                                  # still moving: a later gate is not a wait yet
    return op


def strs(xs): return [x for x in xs or [] if isinstance(x, str)]


def term_field(e, item):
    v = (item.get("f") or {}).get(e["field"]) if isinstance(e["field"], str) else None
    m = states.ms(v) if isinstance(v, str) else None
    return states.NR if v is None else (m / 60000.0 if m is not None else v)


def term_lookup(e, t, item):
    L = e["lookup"] if isinstance(e["lookup"], dict) else {}
    m = states.at_path(t, L.get("in")) if isinstance(L.get("in"), str) else None
    key = (item.get("f") or {}).get(L.get("key")) if isinstance(L.get("key"), str) else None
    if not isinstance(m, dict) or key is None: return states.NR
    if isinstance(m.get("states"), dict):
        ent = dict(m.get("default") or {}) if isinstance(m.get("default"), dict) else {}
        if isinstance(m["states"].get(str(key)), dict): ent.update(m["states"][str(key)])
    else:
        only = m.get(L["only"]) if isinstance(L.get("only"), str) else None
        if isinstance(only, list) and key not in only: return states.SKIP
        ent = m
    v = ent.get(L.get("field")) if isinstance(L.get("field"), str) else None
    return states.NR if v is None else v


def term_op(e, t, item, now, depth):
    args = e.get("args") if isinstance(e.get("args"), list) and e.get("args") else None
    if args is None or (e["op"] in states.CMP and len(args) != 2): return states.NR
    a = []
    for x in args:
        v = states.term(x, t, item, now, depth + 1)
        if v is states.SKIP or v is states.NR: return v
        if states._num(v) is None: return states.NR
        a.append(states._num(v))
    try: return states._num((states.CMP.get(e["op"]) or states.OPS[e["op"]])(a)) if True else states.NR
    except (ValueError, ZeroDivisionError, TypeError, OverflowError): return states.NR


def judge(types, t, r, item, now):
    if "holds" in r: ev = states.holds(t, r, item, now)
    else:
        fn = states.TESTS.get(r.get("test"))
        if fn is None: return states.NR                               # a test this code does not know, or no terms: never guessed
        ev = fn(types, t, r, item, now)
    if ev is states.NR: return states.NR
    if ev is states.SKIP or ev is None: return None
    return {"rule": r["id"], "text": r.get("text") or r["id"], "evidence": ev}


def state_of_facts(mine):
    """the oldest-first facts -> ({id: its open one or None}, {id: how many were written})"""
    state, count = {}, {}
    for x in mine:
        b = x.get("body") or {}; rid = b.get("rule")
        if not rid: continue
        if states.fact_kind(x) == "finding": state[rid] = x; count[rid] = count.get(rid, 0) + 1
        elif states.fact_kind(x) == "resolved" and rid in state: state[rid] = None
    return state, count
