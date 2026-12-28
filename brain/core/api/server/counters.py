"""The logs and counters of this process. They are kept in memory and start again with it.

In memory, per process: they reset on restart and are per pod, never summed across replicas. No table, no outside service.

  * per call name: requests, errors by class (4xx, 5xx), dropped (no answer went out), time in a fixed histogram (p50/p95 read from its bucket bounds)
  * gate checks per second per account: usage facts ({"meter", "use"}) brain-api was asked to write, by the node they meter,
    over the last WINDOW_S seconds (accepted or refused alike: each is one check of the gate)
  * one JSON line per call on stdout: time, call, status, ms, request id; for a tools/call also `tool`, the tool's name
    (per-tool counts over days come from these lines). No body, no path, no query, no argument, no token, no caller.
  * GET /ops/counters: only the operator (core_is_operator: a stepped-up member of its group too); anyone else, signed or not, gets 404
    like a missing path.
"""

import html
import json
import os
import re
import sys
import threading
import time
import uuid
from collections import Counter, deque

from core.api.request import errors
from core.api.request import postgres
from core.api.request import transaction
from core.api.server import ready

BUCKETS = (5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000, 30000)   # ms upper bounds; one more bucket for above
WINDOW_S = 60
TOP = 5
STARTED = time.time()
_lk = threading.Lock()
_calls: dict = {}                 # name -> {"n", "4xx", "5xx", "h": [counts], "ms": total}
_gate: deque = deque()             # (second, Counter(node -> checks)), newest last, at most WINDOW_S entries
_prev_blks = None           # (blks_hit, blks_read) at the previous page read, for the ratio over that window


def call_name(m, p):
    """method + path -> a fixed call name (never an id or a query)"""
    if p in ("/mcp", "/mcp/"): return "mcp"
    if p == "/ops/counters": return "ops counters"
    if p in ("/healthz", "/readyz"): return "health"
    v = re.match(r"^/v\d+(/.*)?$", p)
    if not v: return "web"
    parts = [x for x in (v.group(1) or "/").split("/") if x]
    c, n = (parts[0] if parts else ""), len(parts)
    names = {("GET", "whoami"): "whoami", ("GET", "count"): "count", ("POST", "fact"): "add fact", ("POST", "batch"): "batch",
             ("POST", "link"): "put link", ("DELETE", "link"): "end link", ("GET", "search"): "search", ("GET", "walk"): "walk",
             ("GET", "stream"): "stream", ("POST", "claim"): "claim", ("POST", "done"): "done", ("POST", "sign"): "sign",
             ("POST", "erase"): "erase", ("GET", "health"): "health", ("POST", "tool"): "tool", ("GET", "find"): "find", ("GET", "nodes"): "get nodes",
             ("GET", "sum"): "sum", ("POST", "apply"): "apply"}
    if c == "node": return "get revision" if m == "GET" and n == 4 else {"GET": "get node", "POST": "put node", "PUT": "edit node"}.get(m, "other")
    if c == "bytes": return "get bytes" if m == "GET" else "put bytes" if m in ("PUT", "POST") else "other"
    return names.get((m, c), "other")


def record(name, status, ms, rid, db=None, tool=None):
    b = next((i for i, u in enumerate(BUCKETS) if ms <= u), len(BUCKETS))
    with _lk:
        d = _calls.setdefault(name, {"n": 0, "4xx": 0, "5xx": 0, "dropped": 0, "h": [0] * (len(BUCKETS) + 1), "ms": 0.0})
        d["n"] += 1; d["h"][b] += 1; d["ms"] += ms
        if 400 <= status < 500: d["4xx"] += 1
        elif status >= 500: d["5xx"] += 1
        elif not status: d["dropped"] += 1   # no answer went out: the client left, or an error past the handler
    sys.stdout.write(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + "Z", "call": name, "status": status,
                                 "ms": round(ms, 1), "rid": rid, **({} if db is None else {"db_ms": round(db[0], 1), "tx": db[1]}),
                                 **({} if tool is None else {"tool": tool})},
                                separators=(",", ":")) + "\n")
    sys.stdout.flush()


def new_rid(): return uuid.uuid4().hex[:16]


def gate(ops):
    """count each usage fact in a write as one gate check on the node it meters"""
    nodes = [str(a.get("node")) for a in ops if isinstance(a, dict) and a.get("op") == "fact" and isinstance(a.get("body"), dict)
             and "meter" in a["body"] and "use" in a["body"]]
    if not nodes: return
    now = int(time.time())
    with _lk:
        if not _gate or _gate[-1][0] != now: _gate.append((now, Counter()))
        _gate[-1][1].update(nodes)
        while _gate and _gate[0][0] <= now - WINDOW_S: _gate.popleft()


def _pct(h, q):
    n = sum(h)
    if not n: return None
    k, acc = q * n, 0
    for i, c in enumerate(h):
        acc += c
        if acc >= k: return BUCKETS[i] if i < len(BUCKETS) else None   # None: above the last bound
    return None


def _mem_bytes():
    v = os.environ.get("BRAIN_PG_MEMORY", "").strip()
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([kmgt]i?b?)?$", v, re.I)
    if not m: return None
    mult = {"": 1, "k": 1 << 10, "m": 1 << 20, "g": 1 << 30, "t": 1 << 40}[(m.group(2) or "")[:1].lower()]
    return int(float(m.group(1)) * mult)


def snapshot():
    """the page's content as JSON-able data; a number that cannot be read is None with the reason"""
    global _prev_blks
    now = time.time()
    with _lk:
        calls = {k: {"requests": d["n"], "4xx": d["4xx"], "5xx": d["5xx"], "dropped": d["dropped"], "p50_ms_le": _pct(d["h"], 0.5), "p95_ms_le": _pct(d["h"], 0.95),
                     "mean_ms": round(d["ms"] / d["n"], 1) if d["n"] else None, "hist": dict(zip([str(b) for b in BUCKETS] + ["inf"], d["h"], strict=False))}
                 for k, d in sorted(_calls.items())}
        tot = Counter()
        for sec, c in _gate:
            if sec > now - WINDOW_S: tot.update(c)
    span = min(WINDOW_S, max(1.0, now - STARTED))
    db = {"cache_hit_ratio": None, "cache_hit_ratio_window": None, "size_bytes": None, "error": None}
    try:
        with postgres.pool.connection(timeout=2) as c:
            r = c.execute("SELECT blks_hit, blks_read, pg_database_size(current_database()) FROM pg_stat_database "
                          "WHERE datname = current_database()").fetchone()
        hit, rd, size = int(r[0]), int(r[1]), int(r[2])
        db["cache_hit_ratio"] = round(hit / (hit + rd), 5) if hit + rd else None
        if _prev_blks and (hit - _prev_blks[0]) + (rd - _prev_blks[1]) > 0:
            dh, dr = hit - _prev_blks[0], rd - _prev_blks[1]; db["cache_hit_ratio_window"] = round(dh / (dh + dr), 5)
        _prev_blks = (hit, rd); db["size_bytes"] = size
    except Exception as e: db["error"] = type(e).__name__
    mem = _mem_bytes()
    db["memory_bytes"] = mem
    db["memory_missing"] = None if mem else "BRAIN_PG_MEMORY not set"
    db["size_over_memory"] = round(db["size_bytes"] / mem, 4) if mem and db["size_bytes"] is not None else None
    return {"pod": os.environ.get("HOSTNAME", ""), "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(STARTED)),
            "limits": "in memory: reset on restart; per pod, not summed across replicas", "calls": calls, "state_db": db,
            "gate_window_s": round(span, 1),
            "gate_top": [{"account": k, "checks": n, "per_s": round(n / span, 2)} for k, n in tot.most_common(TOP)],
            "process": ready.figures()}


def page(d):
    e = lambda x: "—" if x is None else html.escape(str(x))
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
        e(k), e(v["requests"]), e(v["4xx"]), e(v["5xx"]), e(v["dropped"]), e(v["p50_ms_le"]), e(v["p95_ms_le"])) for k, v in d["calls"].items())
    g = "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (e(x["account"]), e(x["checks"]), e(x["per_s"])) for x in d["gate_top"])
    db = d["state_db"]
    return ("<!doctype html><meta charset=utf-8><title>Counters</title><style>body{font:14px system-ui,sans-serif;margin:24px;"
            "background:#fff;color:#111}table{border-collapse:collapse;margin:8px 0 20px}td,th{border:1px solid #ccc;padding:3px 8px;"
            "text-align:right}td:first-child,th:first-child{text-align:left}</style><h1>Counters</h1><p>%s · %s</p>"
            "<h2>Calls</h2><table id=calls><tr><th>Call</th><th>Requests</th><th>4xx</th><th>5xx</th><th>Dropped</th><th>p50 ms ≤</th><th>p95 ms ≤</th></tr>%s</table>"
            "<h2>State database</h2><table id=db><tr><th>Cache hit</th><td>%s</td></tr><tr><th>Cache hit, window</th><td>%s</td></tr>"
            "<tr><th>Size bytes</th><td>%s</td></tr><tr><th>Memory bytes</th><td>%s</td></tr><tr><th>Size / memory</th><td>%s</td></tr></table>"
            "<h2>Gate checks</h2><table id=gate><tr><th>Account</th><th>Checks</th><th>Per s</th></tr>%s</table>") % (
        e(d["pod"]), e(d["since"]), rows, e(db["cache_hit_ratio"]), e(db["cache_hit_ratio_window"]),
        e(db["size_bytes"]), e(db["memory_bytes"]), e(db["size_over_memory"]), g)


def serve(h):
    """GET /ops/counters on handler h: operator only, else 404"""
    try:
        me = h.caller(required=False)
        with transaction.tx(me) as c: ok = bool(me) and c.execute("SELECT core_is_operator(%s::uuid)", (me,)).fetchone()[0] is True   # or a member stepped up
    except Exception: ok = False
    if not ok: raise errors.Fail(404, "no such path")
    d = snapshot()
    if "text/html" in h.headers.get("Accept", ""):
        return h.send(200, raw=page(d).encode(), ctype="text/html; charset=utf-8",
                      headers=[("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")])
    return h.send(200, d)
