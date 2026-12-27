"""releases.py · how long the comparison of a release takes. A measurement, not a check.

  python3 releases.py [records] [packages]        prints one line of JSON
One release of that many records, each filed in its setup and in a collection of its own release and shared with two groups: as a first install,
then sent again unchanged, then as a new version in which one record in twenty changed. Each is timed three ways: the comparison alone; the API's
try and write of it; and the same in one call to the database (core_apply), in a second brain with the same records.
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import apply
from core.api.records import batch
from core.api.records import keys
from core.api.request import context
from core.api.request import postgres
from core.api.request import time_bound
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys, time
from psycopg_pool import ConnectionPool
from lib import *

N = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
J = json.dumps
class Brain:
    def __init__(self, name):
        self.w = w = World(name); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
        self.op = w.person(9961, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (self.op,))
        self.pool = ConnectionPool(dsn(name, "core_app", APP_PW), min_size=1, max_size=2, open=True, kwargs={"prepare_threshold": 0}); postgres.pool = self.pool; keys.OPERATOR = self.op
        self.g = [batch.write(self.op, [{"op": "node", "key": "group:%d" % i, "body": {"kind": "Group", "name": "g%d" % i}}])[0]["id"] for i in range(2)]
new, old = Brain("speed_releases_new"), Brain("speed_releases"); w, OP, G = old.w, old.op, old.g
def release(v):
    s = "setup:M:%d" % v; ins = lambda *k: [{"kind": 5, "dst_key": x} for x in k]
    return [{"key": s, "body": {"kind": "Setup", "name": "M", "version": v, "shape": "Setup/1"}, "links": [], "grants": []},
            {"key": "page", "body": {"kind": "Collection", "name": "page"}, "links": ins(s), "grants": [{"kind": 2, "holder": g} for g in G]}] + [
        {"key": "r%d" % i, "body": {"kind": "Page", "name": "r%d" % i, "v": v if i % 20 == 0 else 0, "text": "word " * 100}, "links": ins(s, "page"),
         "grants": [{"kind": 2, "holder": g} for g in G]} for i in range(N)]
NAMES = {2: "see", 5: "in"}
def spoken(items):
    out = [dict(d, links=[dict(x, kind=NAMES[x["kind"]]) for x in d["links"]], grants=[dict(x, kind=NAMES[x["kind"]]) for x in d["grants"]]) for d in items]
    return {"manager": "M", "setup": out[0], "desired": out[1:]}
def compare(items):
    t = []
    for _ in range(3):
        t0 = time.perf_counter(); w.run(OP, "SELECT core_apply_diff('M', %s::jsonb)", (J(items),)); t.append(time.perf_counter() - t0)
    return round(sorted(t)[1], 2)
def put(items):
    context.AGENT.dry = True; t0 = time.perf_counter(); d = apply.run(OP, spoken(items)); context.AGENT.dry = False
    apply.run(OP, dict(spoken(items), expect=d["plan_sha256"])); return round(time.perf_counter() - t0, 1)
def one_call(v):
    s = spoken(release(v)); r = J([{"package": "M", "scope": "all", "version": "%d.0.0" % v, "records": [s["setup"]] + s["desired"]}]); t0 = time.perf_counter()
    d = new.w.run(OP, "SELECT core_apply(%s::json, only_try => true)", (r,))[0][0]; t1 = time.perf_counter()
    if d["changes"]: new.w.run(OP, "SELECT core_apply(%s::json, looked_at => %s)", (r, d["digest"]))
    return [round(t1 - t0, 1), round(time.perf_counter() - t1, 1)]
time_bound.TX_MAX_S = time_bound.RELEASE_MAX_S = 600
out = {"records": N}
for name, v in (("first install", 1), ("sent again", 1), ("next version", 2)):
    out[name] = {"comparison, s": compare(release(v)), "API, try and write, s": put(release(v)), "one call, try and write, s": one_call(v)}
    for b in (old, new): b.w.su.execute("VACUUM ANALYZE")
if len(sys.argv) > 2:                                               # many packages in one request, each of N records
    many = J([{"package": "P%d" % p, "scope": "all", "version": "1.0.0", "records": [
        {"key": "setup:P%d" % p, "body": {"kind": "Setup", "name": "P%d" % p, "version": 1, "shape": "Setup/1"}, "grants": [{"kind": "see", "holder": ALL}]}] + [
        {"key": "p%d:%d" % (p, i), "body": {"kind": "Page", "name": "r%d" % i, "text": "word " * 450}, "links": [{"kind": "in", "dst_key": "setup:P%d" % p}]} for i in range(N)]} for p in range(int(sys.argv[2]))])
    t0 = time.perf_counter(); d = new.w.run(OP, "SELECT core_apply(%s::json, only_try => true)", (many,))[0][0]; t1 = time.perf_counter()
    new.w.run(OP, "SELECT core_apply(%s::json, looked_at => %s)", (many, d["digest"])); out["%s packages, %.1f MB" % (sys.argv[2], len(many) / 1e6)] = {"look, s": round(t1 - t0, 1), "write, s": round(time.perf_counter() - t1, 1)}
print(J(out))
