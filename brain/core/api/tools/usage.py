"""How often each tool is called, and where callers got stuck."""

import datetime
import threading
import time

from core.api.records import batch
from core.api.request import errors
from core.api.request import transaction
from core.api.tools import declared_tools
from core.api.tools import generic_tools

_cl = threading.Lock()
COUNTS: dict = {}          # (tool name, day) -> {"calls", "errors", "retries", "lat": {bucket: n}}
_last_err: dict = {}       # (caller, tool) -> monotonic time of the last error: a call within 60 s after it counts as a retry
KEEP_DAYS = 90             # the days COUNTS keeps, today included: as far back as counts_for reads
_DAY = [None]              # the day COUNTS was last pruned for
NAMES_PER_DAY = 1000       # distinct tool names counted in one day: the name is the caller's, so a later new name whose call failed counts as OTHER
OTHER = "(other)"
_NAMED: dict = {}          # day -> how many distinct names were counted that day
BUCKETS = ((50, "<50ms"), (200, "<200ms"), (1000, "<1s"), (10 ** 9, ">=1s"))


def count_call(me, name, ms, err):
    day = datetime.datetime.now(datetime.timezone.utc).date().isoformat(); now = time.monotonic()
    with _cl:
        if day != _DAY[0]:                                                    # a new day: the days counts_for no longer reads go
            first = (datetime.date.fromisoformat(day) - datetime.timedelta(days=KEEP_DAYS - 1)).isoformat()
            for k in [k for k in COUNTS if k[1] < first]: del COUNTS[k]
            for d in [d for d in _NAMED if d < first]: del _NAMED[d]
            _DAY[0] = day
        if (name, day) not in COUNTS:
            if err and _NAMED.get(day, 0) >= NAMES_PER_DAY: name = OTHER   # a name that has not run may be made up; one that ran is a tool
            if (name, day) not in COUNTS: _NAMED[day] = _NAMED.get(day, 0) + 1
        r = COUNTS.setdefault((name, day), {"calls": 0, "errors": 0, "retries": 0, "lat": {}})
        r["calls"] += 1
        if now - _last_err.get((me, name), -1e9) < 60: r["retries"] += 1
        if err: r["errors"] += 1; _last_err[(me, name)] = now
        else: _last_err.pop((me, name), None)
        b = next(lbl for lim, lbl in BUCKETS if ms < lim); r["lat"][b] = r["lat"].get(b, 0) + 1
        if len(_last_err) > 100000: _last_err.clear()


def counts_for(me, a):
    names = set(generic_tools.GENERIC) | set(declared_tools.declared(me))               # only the tools this caller is offered
    if a.get("tool"): names &= {a["tool"]}
    days = max(1, min(int(a.get("days") or 14), KEEP_DAYS))
    first = (datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(days=days - 1)).isoformat()
    with _cl: rows = [dict(v, tool=n, day=d, lat=dict(v["lat"])) for (n, d), v in COUNTS.items() if n in names and d >= first]
    return {"counts": sorted(rows, key=lambda r: (r["day"], r["tool"])), "kept": "in this brain-api process since it started"}


# ---- the friction fact: the caller's own Friction node, readable by the operator ----------------------------------------------
def friction(me, a):
    body = {"kind": "Friction", "what": a["what"][:2000], "tried": [str(x)[:100] for x in (a.get("tried") or [])][:20]}
    if a.get("on"): body["on"] = transaction.U(a["on"], "on")
    ops = [{"op": "node", "as": "$f", "body": body}]
    with transaction.tx(transaction.ALL) as c:
        op = c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END").fetchone()[0]
    if op is not None and str(op) != str(me): ops.append({"op": "link", "src": str(op), "dst": "$f", "kind": "see"})
    try: r = batch.write(me, ops)
    except errors.Fail as f:
        if f.status not in (403, 404) or len(ops) == 1: raise
        r = batch.write(me, ops[:1])                                      # the operator not reachable here: the node stays the caller's own
    marks = {k: True for k in ("replayed", "dry_run") if r[0].get(k)}   # as write() marked its answers
    return dict({"friction": r[0]["id"], "shared_with_keepers": len(r) == 2}, **marks)   # api.v1's name for: shared with the operator
