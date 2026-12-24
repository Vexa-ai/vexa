"""A count or a total over records, inside an automation."""

import re

from core.api.language import clock
from core.api.language import forms

# ---- tally ----------------------------------------------------------------------------------------------------------------
# No logic of a domain lives here: the table is data on a node the operator wrote. This code only looks up which outcome the table
# gives each named input, uses a whole number of minutes (given, or a duration rounded UP to whole minutes, once), adds the whole
# per-minute factors that apply, and multiplies: minutes x factors, exactly (no division, no rounding).
# Table node body:
#   unit:    a plain name (a-z, 1..16): the answer's fields are named after it
#   factors: [{what, per_minute}]                                    whole numbers per minute, in the unit
#   choose:  {inputs: {<input name>: {<value>: "count" | "zero" | "none"}},
#                                   every input named here must be given, with a listed value; zero = total 0; none = nothing
#             uses:   [{factor: <a factors[].what>, when?: {<input name>: [values]}}]}
#            a variant: choose.<variant> is its own {inputs?, uses}, picked by the step's `variant`
# How many minutes: given (minutes), or end - start: each time cut to its whole ms (as a JavaScript Date keeps it), the
#   difference in ms rounded UP to whole minutes, once; or a fractional count, microminutes (a whole number of 10^-6 minutes): the
#   factors are per minute, so the total is microminutes x factors / 10^6, rounded half-up once, and needs reconciliation unless
#   microminutes x factors is whole in thousandths of the unit.
# Answer (the fields the step writes on the target):
#   "tallied": minutes (or microminutes), <unit>_per_minute (the factors that applied, added), total_<unit>
#   "nothing": reason (an input whose value is none, or zero minutes), minutes 0, total_<unit> 0
#   "needs reconciliation": reason, total_<unit> 0 (an input missing or with an unlisted value; missing or conflicting times;
#   a table without the data or a factor it names)
TALLIED, NOTHING, RECON = "tallied", "nothing", "needs reconciliation"
OUTCOMES = ("count", "zero", "none")
UNIT = re.compile(r"^[a-z]{1,16}$")


def _scalar(v): return v if isinstance(v, (str, int, bool)) else None


def tally(table, start, end, inputs, only=None, variant=None, minutes=None, microminutes=None):
    """table: the table node's body; start, end: times (None = missing); inputs: {name: value} (absent = missing);
    only: these factor names alone may apply (one target per factor), or None for every use the table lists;
    variant: the name of a variant under table.choose (its own {inputs?, uses}), or None for table.choose itself;
    minutes: a whole number of minutes given in place of start and end (a count the source already made);
    microminutes: a whole number of 10^-6 minutes given in place of both (a fractional count, rounded half-up once)."""
    u = table.get("unit") if isinstance(table, dict) else None
    if not isinstance(u, str) or not UNIT.match(u): return {"state": RECON, "reason": "the table names no plain unit"}
    tot, per = "total_" + u, u + "_per_minute"
    recon = lambda why: {"state": RECON, "reason": why, tot: 0}
    r = tally_choose(table, variant)
    if not isinstance(r, dict): return recon("the table has no choose")
    named, uses = r.get("inputs", {}), r.get("uses")
    if not isinstance(named, dict) or not isinstance(uses, list) or not all(isinstance(x, dict) for x in named.values()):
        return recon("the table has no choose")
    got, bad = tally_got(named, inputs)
    if got is None: return recon("unknown %s" % bad[:64])
    nones = [k for k in sorted(got) if got[k] == "none"]
    qty = "microminutes" if microminutes is not None else "minutes"
    nothing = lambda why: {"state": NOTHING, "reason": why, qty: 0, tot: 0}
    m, ans = tally_count(minutes, microminutes, start, end, nones, inputs, recon, nothing)
    if ans is not None: return ans
    if nones: return nothing("%s %s" % (nones[0][:64], str(inputs.get(nones[0]))[:64]))
    if m == 0: return nothing("zero " + qty)
    out = {"state": TALLIED, qty: m}
    if "zero" in got.values(): return dict(out, **{per: 0, tot: 0})
    pm, ans = tally_pm(table, uses, inputs, only, recon)
    if ans is not None: return ans
    if m * pm > 2 ** 53: return recon("the total is over 2^53")      # never a total a JSON reader loses
    return tally_total(out, qty, m, pm, per, tot, recon)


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
        v = _scalar(inputs.get(name)); o = named[name].get(v) if isinstance(v, str) else None
        if o not in OUTCOMES: return None, name
        got[name] = o
    return got, None


def tally_count(minutes, microminutes, start, end, nones, inputs, recon, nothing):
    """the count of minutes (or microminutes) -> (count, None), or (None, the answer) when no count can be made"""
    if microminutes is not None:
        if minutes is not None or start is not None or end is not None: return None, recon("microminutes and minutes or times both given")
        if not forms.is_int(microminutes) or microminutes < 0: return None, recon("microminutes is not a whole number")
        return microminutes, None
    if minutes is not None:
        if start is not None or end is not None: return None, recon("minutes and times both given")
        if not forms.is_int(minutes) or minutes < 0: return None, recon("minutes is not a whole number")
        return minutes, None
    if nones:
        if start is not None or end is not None: return None, recon("conflicting times")
        return None, nothing("%s %s" % (nones[0][:64], str(inputs.get(nones[0]))[:64]))
    ta, td = clock._time(start), clock._time(end)
    if ta is None or td is None: return None, recon("missing times")
    if td < ta: return None, recon("conflicting times")
    ms = (td - clock.EPOCH) // clock.MS - (ta - clock.EPOCH) // clock.MS               # each time cut to its whole ms first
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
        if not all(_scalar(inputs.get(k)) in v for k, v in w.items()): continue
        f = factors.get(x["factor"])
        if not forms.is_int(f) or f < 0: return None, recon("no factor %s" % x["factor"][:64])
        pm += f
    return pm, None
