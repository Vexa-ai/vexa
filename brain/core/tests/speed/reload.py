"""After an install, the worker reads again only what the install touched (core/api/runs/loading.py). 55 Setups landed on "all", each
filing 7 automations and 20 other records; then one Setup gets one more automation and one edited. The load after it must take at most
a second and read a number of records that follows the change, not the brain. Then 200 changes of several sorts, one after the other;
after each the list the partial read gives is compared with the list a whole read gives."""

import os
import random
import sys
import threading
import time

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import batch
from core.api.records import keys
from core.api.limits import limits
from core.api.records import nodes as records_nodes
from core.api.request import errors
from core.api.request import postgres
from core.api.runs import loading
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json
from psycopg_pool import ConnectionPool
from lib import *

C = Checks(); J = json.dumps
SAME = os.environ.get("RELOAD") == "same"   # the comparison after each change, on a small brain: each compare reads it whole
DB = "core_speed_reload_same" if SAME else "core_speed_reload"
SETUPS, AUTOS, OTHERS, CHANGES = (8, 3, 1, 200) if SAME else (55, 7, 20, 0)
su, app = fresh_db(DB); w = World(DB, su, app)
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9952, J({"kind": "Person", "name": "operator"}))
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=2, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402
LJ = limits_record()
loading.LIMS, loading.CEILS, _ = limits.check(LJ)
batch.write(OP, [{"op": "node", "key": "operator:limits", "as": "l", "body": LJ}, {"op": "link", "src": ALL, "dst": "l", "kind": "see"}])
w.run(None, "SELECT core_worker_ensure()")
WK = str(w.one("SELECT id FROM core_worker_id"))


def write(ops):
    try: return batch.write(OP, ops)
    except errors.Fail as e: raise AssertionError("%s %s" % (e.status, e.msg)) from e


def auto(name, n=0): return {"kind": "Automation", "name": "%s.%d" % (name.split(".")[0], n), "run_as": OP, "scope": OP, "trigger": {"every": 3600}, "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "t"}}]}


def setup(name, autos=AUTOS):
    """a Setup landed on "all" that holds the operator, filing `autos` automations and OTHERS notes -> (setup, [automations])"""
    ops = [{"op": "install"}, {"op": "node", "as": "s", "body": {"kind": "Setup", "name": name, "version": 1, "shape": "Setup/1"}}]
    for i in range(autos): ops += [{"op": "node", "as": "a%d" % i, "body": auto("%s-%d" % (name, i))}, {"op": "link", "src": "a%d" % i, "dst": "s", "kind": "in"}]
    for i in range(OTHERS): ops += [{"op": "node", "as": "n%d" % i, "body": {"kind": "Note", "name": "%s-%d" % (name, i)}}, {"op": "link", "src": "n%d" % i, "dst": "s", "kind": "in"}]
    r = write(ops + [{"op": "link", "src": ALL, "dst": "s", "kind": 110}])
    sid, ids = r[1]["id"], [r[2 + 2 * i]["id"] for i in range(autos)]
    hold(sid, ids)
    return sid, ids


def hold(sid, ids):
    """the Setup lists its automations themselves in `holds` (their identity is a person's, which no package may hold)"""
    n = records_nodes.get_node(OP, sid, {"facts_limit": ["0"], "links_limit": ["0"]})
    body = dict(records_nodes.body_of(n), holds=sorted(set(records_nodes.body_of(n).get("holds", [])) | set(ids)))
    write([{"op": "install"}, {"op": "edit", "id": sid, "rev": n["rev"], "body": body}])


SEALED = []   # the automations whose identity load() made


class Loader(loading.Loading):
    """the worker's loading part alone: what load() reads and keeps"""
    def __init__(s):
        s.op, s.wid, s.coll = OP, WK, "00000000-0000-4000-8000-000000000952"
        s.lk, s.load_lk = threading.Lock(), threading.Lock(); s.over = {}; s.dirty = False; s.why = None; s.live = None
        s.autos, s.known, s.idents, s.key, s.mem = {}, set(), set(), None, None   # mem: nothing read yet, as the worker starts
    def last_run(s, *a): pass
    def sealed(s, *a): SEALED.append(a[0])


READS, GONE = [0], [False]   # GONE: the operator's own node reads as missing, as an erased identity would
_one = records_nodes.node_or_none
def counted(*a, **k):
    READS[0] += 1
    return None if GONE[0] and a[:2] == (OP, OP) else _one(*a, **k)
records_nodes.node_or_none = counted


def measure(ld, why):
    READS[0] = 0; t0 = time.monotonic(); ld.load(why)
    return round((time.monotonic() - t0) * 1000), READS[0]


setups = [setup("p%02d" % i) for i in range(SETUPS)]
ld = Loader()
whole_ms, whole_reads = measure(ld, "start")
C.add("0 the first load lists every automation", len(ld.autos) == SETUPS * AUTOS, (len(ld.autos), sorted(set(ld.over.values()))[:3]))

# one install: one more automation filed in one Setup, and one of its automations edited
S0, A0 = setups[0]
NEW = write([{"op": "install"}, {"op": "node", "as": "a", "body": auto("p00-new")}, {"op": "link", "src": "a", "dst": S0, "kind": "in"},
             {"op": "edit", "id": A0[0], "rev": 1, "body": auto("p00-0", 1)}])[1]["id"]
hold(S0, [NEW])
part_ms, part_reads = measure(ld, "setup")
C.add("1 the load after one install takes at most a second", part_ms <= 1000, (part_ms,))
C.add("1 and reads the records the install touched, not the brain (at most 2 + the Setup's own)", part_reads <= 2 + AUTOS + OTHERS + 1, (part_reads, whole_reads))
C.add("1 the new automation and the edit are in the list", len(ld.autos) == SETUPS * AUTOS + 1 and ld.autos[A0[0]]["rev"] == 2)

# a sealed automation (its identity its own): made once a revision, made again at the whole read when erased, forgotten once it ends
class Through:
    """a module seen through, with one name replaced"""
    def __init__(s, mod, **one): s.mod, s.one = mod, one
    def __getattr__(s, k): return s.one.get(k) or getattr(s.mod, k)
SX = A0[1]; mods = (loading.check, loading.writers)
loading.check = Through(mods[0], is_sealed=lambda b: b.get("name") == "p00-1.0" or mods[0].is_sealed(b))
loading.writers = Through(mods[1], identity_of=lambda op, aid: OP if aid == SX else mods[1].identity_of(op, aid))
ld.load("automation"); GONE[0] = True; ld.load("automation"); once = list(SEALED)
ld.mem = None; ld.load("automation"); again = list(SEALED)   # a whole read: what the loader does when it knows nothing (after a failed read)
C.add("3 a sealed automation's identity, erased under an unchanged revision, is made at the next whole read and not before", once == [] and again == [SX], (once, again))
GONE[0] = False; write([{"op": "end", "id": SX, "reason": "owner"}]); ld.load("automation")
C.add("3 an automation that leaves the list leaves the memory of identities made", SX not in ld.sealed_at, sorted(ld.sealed_at))
loading.check, loading.writers = mods

# 200 changes, each followed by a partial load and compared with a whole read
same = hasattr(loading, "read_whole")
differ, rng, n, unfit = [], random.Random(952), 0, {}
for k in range(CHANGES if same else 0):
    s, a = rng.choice(setups); kind = rng.choice(("edit", "end", "file", "take back", "new", "unfit"))
    live = [x for x in a if x in ld.autos]
    if kind == "edit" and live:
        x = rng.choice(live); write([{"op": "edit", "id": x, "rev": ld.autos[x]["rev"], "body": auto(records_nodes.body_of(ld.autos[x])["name"], k)}])
    elif kind == "end" and live: write([{"op": "end", "id": rng.choice(live), "reason": "owner"}])
    elif kind == "file":
        a.append(write([{"op": "install"}, {"op": "node", "as": "a", "body": auto("f%d" % k)}, {"op": "link", "src": "a", "dst": s, "kind": "in"}])[1]["id"]); hold(s, [a[-1]])
    elif kind == "take back" and len(setups) > 4: write([{"op": "end", "id": s, "reason": "owner"}]); setups.remove((s, a))
    elif kind == "new": setups.append(setup("q%d" % k, 2))
    elif kind == "unfit" and unfit:   # one made unfit before is made fit again
        x, rev = unfit.popitem(); write([{"op": "edit", "id": x, "rev": rev, "body": auto("u%d" % k, k)}])
    elif kind == "unfit" and live:    # a body the contract refuses: listed, never run
        x = rng.choice(live); write([{"op": "edit", "id": x, "rev": ld.autos[x]["rev"], "body": dict(auto("u%d" % k, k), bad=1)}]); unfit[x] = ld.autos[x]["rev"] + 1
    ld.load("setup"); n += 1
    want = loading.listed_of(loading.read_whole(OP, loading.sources(ld.coll, ld.live)))
    if loading.listed_of(ld.mem) != want or {i for i in want if not loading.unfit(ld.mem["nodes"][i])} != set(ld.autos): differ.append((k, kind))
if SAME: C.add("2 after each of %d changes the partial list is the whole list, and so is what runs" % CHANGES, same and n == CHANGES and not differ, (n, differ[:5]))

finish("speed_reload_same" if SAME else "speed_reload", C, "load after one install: %d ms, %d records read (whole load: %d ms, %d records)" % (part_ms, part_reads, whole_ms, whole_reads),
       {"whole_ms": whole_ms, "whole_reads": whole_reads, "part_ms": part_ms, "part_reads": part_reads, "automations": SETUPS * AUTOS, "changes_compared": n})
