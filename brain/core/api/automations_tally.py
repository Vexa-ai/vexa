"""automations_tally.py · the pieces of tally (choose, total, got, count, per-minute factors). Every automations global is read as automations.NAME at call time."""
import automations


def tally_choose(table, variant):
    r = table.get("choose")
    if variant is not None: r = r.get(variant) if isinstance(r, dict) and isinstance(variant, str) else None
    return r


def tally_total(out, qty, m, pm, per, tot, recon):
    if qty == "microminutes":
        if m * pm % 1000: return recon("the total is not whole in thousandths of the unit")
        return dict(out, **{per: pm, tot: (m * pm + 500000) // 1000000})   # / 10^6, half-up, once
    return dict(out, **{per: pm, tot: m * pm})                      # whole numbers, exactly: no division, no rounding


def tally_got(named, inputs):
    """-> ({input: its outcome}, None), or (None, the input whose value the table does not list)"""
    got = {}
    for name in sorted(named):
        v = automations._scalar(inputs.get(name)); o = named[name].get(v) if isinstance(v, str) else None
        if o not in automations.OUTCOMES: return None, name
        got[name] = o
    return got, None


def tally_count(minutes, microminutes, start, end, nones, inputs, recon, nothing):
    """the count of minutes (or microminutes) -> (count, None), or (None, the answer) when no count can be made"""
    if microminutes is not None:
        if minutes is not None or start is not None or end is not None: return None, recon("microminutes and minutes or times both given")
        if not automations.is_int(microminutes) or microminutes < 0: return None, recon("microminutes is not a whole number")
        return microminutes, None
    if minutes is not None:
        if start is not None or end is not None: return None, recon("minutes and times both given")
        if not automations.is_int(minutes) or minutes < 0: return None, recon("minutes is not a whole number")
        return minutes, None
    if nones:
        if start is not None or end is not None: return None, recon("conflicting times")
        return None, nothing("%s %s" % (nones[0][:64], str(inputs.get(nones[0]))[:64]))
    ta, td = automations._time(start), automations._time(end)
    if ta is None or td is None: return None, recon("missing times")
    if td < ta: return None, recon("conflicting times")
    ms = (td - automations.EPOCH) // automations.MS - (ta - automations.EPOCH) // automations.MS               # each time cut to its whole ms first
    if ms < 0: return None, recon("conflicting times")
    return -(-ms // 60000), None                                # up to whole minutes, once


def tally_pm(table, uses, inputs, only, recon):
    """the whole per-minute factors that apply, added -> (sum, None), or (None, the answer) when the table is malformed"""
    factors = {}
    for f in table.get("factors") or []:
        if isinstance(f, dict) and isinstance(f.get("what"), str): factors.setdefault(f["what"], f.get("per_minute"))
    pm = 0
    for x in uses:
        if not isinstance(x, dict) or not isinstance(x.get("factor"), str): return None, recon("the table's choose is malformed")
        if only is not None and x["factor"] not in only: continue
        w = x.get("when") or {}
        if not isinstance(w, dict) or any(not isinstance(v, list) for v in w.values()): return None, recon("the table's choose is malformed")
        if not all(automations._scalar(inputs.get(k)) in v for k, v in w.items()): continue
        f = factors.get(x["factor"])
        if not automations.is_int(f) or f < 0: return None, recon("no factor %s" % x["factor"][:64])
        pm += f
    return pm, None
