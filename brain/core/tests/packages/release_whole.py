"""A release compared as a whole gets the answer it got record by record (sql/packages/apply.sql, core_apply_diff; the reference is
release_one_by_one.sql, which compares record by record).
  1 a history of releases of three managers that add, change, drop, bring back, hand over and take each other's records, name records by key,
    in a group's names and by id, share them and file them: the same answer, letter by letter, before every write
  2 the refusals of a release that is not one: the same"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import apply
from core.api.records import batch
from core.api.records import keys as records_keys
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, random, sys

from psycopg_pool import ConnectionPool
from lib import *

C = Checks(); J = json.dumps; rnd = random.Random(11); DB = "core_release_whole"
w = World(DB); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9961, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
people = [w.person(9962 + i, J({"kind": "Person", "name": "p%d" % i})) for i in range(3)]
with open(os.path.join(BRAIN, "core", "tests", "packages", "release_one_by_one.sql")) as f: old = f.read()
w.su.execute("SET ROLE core_owner"); w.su.execute(old); w.su.execute("GRANT EXECUTE ON FUNCTION release_one_by_one TO core_app"); w.su.execute("RESET ROLE")
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=2, open=True, kwargs={"prepare_threshold": 0}); records_keys.OPERATOR = OP

def write(me, ops):
    try: return batch.write(me, ops)
    except errors.Fail as e: return "%s %s" % (e.status, e.msg)

GROUPS = [write(OP, [{"op": "node", "key": "group:g%d" % i, "body": {"kind": "Group", "name": "g%d" % i}}])[0]["id"] for i in range(3)]
for g in GROUPS: write(OP, [{"op": "link", "src": OP, "dst": g, "kind": "member"}])
OUT = [write(OP, [{"op": "node", "key": "out:%d" % i, "body": {"kind": "Collection", "name": "out %d" % i}}])[0]["id"] for i in range(4)]
for o in OUT: write(OP, [{"op": "link", "src": rnd.choice(people + GROUPS), "dst": o, "kind": rnd.choice(["see", "change"])}])
# records from before any release: the operator's own, named for a manager or filed in an unlanded Setup of its name; some touched by others
for i in range(24):
    b = {"kind": rnd.choice(["Type", "Tool", "List"]), "name": "r%d" % i, "v": 0}
    if i % 3: b["package"] = "M%d" % (i % 4)
    r = write(OP, [{"op": "node", "key": "rec:%d" % (i * 5), "body": b}])[0]["id"]
    if i % 3 == 0:
        s = write(OP, [{"op": "node", "key": "older:%d" % i, "body": {"kind": "Setup", "name": "M%d" % (i % 4), "version": 0, "shape": "Setup/1"}}])[0]["id"]
        write(OP, [{"op": "link", "src": r, "dst": s, "kind": "in"}])
    if i % 4 == 0: write(OP, [{"op": "link", "src": people[0], "dst": r, "kind": "change"}, {"op": "link", "src": GROUPS[1], "dst": r, "kind": "see"}])
    if i % 8 == 0: write(people[0], [{"op": "fact", "node": r, "body": {"kind": "said"}, "source": "test"}])

KIND = {"see": 2, "change": 3, "in": 5, "member": 1, "same-as": 4}
def record(i, mgr, v):
    """record i as manager mgr's release v has it; the same call gives the same record"""
    r = random.Random("%d %s %d" % (i, mgr, v // 2 if i % 3 else 0))
    kind = {0: "Kind", 1: "GlobalDeclaration"}.get(i % 11, ["Type", "Tool", "List"][i % 3])
    b = {"kind": kind, "name": ("Thing%d" if kind == "Kind" else "r%d") % i, "package": mgr, "v": r.randrange(3)}
    if kind == "Kind": b = {"kind": "Kind", "name": "Thing%d" % i, "shape": "Kind/2", "fields": {f: {"type": "string"} for f in r.sample("abcde", 3)}}
    if kind == "GlobalDeclaration": b = {"kind": "GlobalDeclaration", "key": "erase.keep:%s%d" % (mgr, i), "value": True, "n": r.randrange(3)}
    links = [{"kind": 5, "dst_key": "setup:%s:%d" % (mgr, v)}] if i % 7 else []
    if r.random() < .3: links.append({"kind": 5, "dst": r.choice(OUT)})
    if r.random() < .2: links.append({"kind": r.choice([4, 5]), "dst_key": "rec:%d" % r.randrange(120)})
    if r.random() < .1: links.append({"kind": 5, "dst_key": "made:%d" % (i % 4), "dst_space": GROUPS[0]})
    grants = [{"kind": r.choice([2, 3]), "holder": h} for h in r.sample(people + GROUPS + [ALL], r.randrange(4))]
    if r.random() < .1: grants.append({"kind": 2, "holder_key": "group:g1"})
    d = {"key": "rec:%d" % i, "space": None, "body": b, "links": links, "grants": grants}
    if i % 13 == 0: d.update(key="made:%d" % i, space=GROUPS[0])
    return d

def release(mgr, v):
    r = random.Random("%s %d" % (mgr, v)); base = {"M0": 0, "M1": 45, "M2": 90}[mgr]
    has = [base + n for n in range(45) if random.Random("%s %d %d" % (mgr, n, v // 3)).random() < .75]
    if v % 3 == 2: has.append((base + 50 + v) % 135)                 # one of a neighbour's
    setup = {"kind": "Setup", "name": mgr, "version": v + 1, "shape": "Setup/1"}
    if v % 3: setup["owns"] = sorted("rec:%d" % i for i in has if i % 7 == 0 and i % 13)
    if v % 4 == 1: setup["holds"] = [r.choice(OUT)]
    items = [{"key": "setup:%s:%d" % (mgr, v), "space": None, "body": setup, "links": [], "grants": [{"kind": 2, "holder": GROUPS[2]}] if v % 2 else []}] + [record(i, mgr, v) for i in has]
    keys = {d["key"] for d in items}                             # a link to a record nobody made would refuse the whole release
    there = lambda x: "dst_key" not in x or x["dst_key"] in keys or w.one("SELECT EXISTS (SELECT 1 FROM node WHERE id = core_key_id_of(%s, %s))", (OP, x["dst_key"]))
    for d in items: d["links"] = [x for x in d["links"] if there(x)]
    return items

def both(mgr, items):
    out = []
    for f in ("core_apply_diff", "release_one_by_one"):
        try: out.append(w.run(OP, "SELECT %s(%%s, %%s::jsonb)" % f, (mgr, J(items)))[0][0])
        except psycopg.Error as e: out.append((e.sqlstate, str(e).split("\n")[0]))
    return out

NAMES = {v: k for k, v in KIND.items()}
def spoken(mgr, items):
    out = [dict({k: v for k, v in d.items() if v is not None}, links=[dict(x, kind=NAMES[x["kind"]]) for x in d["links"]], grants=[dict(x, kind=NAMES[x["kind"]]) for x in d["grants"]]) for d in items]
    return {"manager": mgr, "setup": out[0], "desired": out[1:]}

def norm(d):
    """the ties of an order by key only are in no order"""
    for k in ("filings", "grants", "members", "outside"):
        if isinstance(d, dict) and "facts" in d: d["facts"]["access"][k] = sorted(d["facts"]["access"][k], key=J)
    return d

bad, seen, wrote, refused = [], {}, 0, 0
for v in range(12):
    for mgr in ("M0", "M1", "M2"):
        items = release(mgr, v)
        for turn in range(2):                                    # as sent, then without what is somebody else's, so that it goes in
            a, b = map(norm, both(mgr, items))
            if a != b: bad.append((mgr, v, [k for k in (a if isinstance(a, dict) else {}) if a[k] != b.get(k)] if isinstance(b, dict) else (a, b)))
            for x in (a.get("conflicts", []) if isinstance(a, dict) else [{"why": a[0]}]): seen[x["why"]] = seen.get(x["why"], 0) + 1
            if not (isinstance(a, dict) and a["conflicts"]): break
            gone = {x.get("key") for x in a["conflicts"]}
            items = [items[0]] + [d for d in items[1:] if d["key"] not in gone]
            items[0]["body"] = {k: x for k, x in items[0]["body"].items() if k != "owns"} if any(k in items[0]["body"].get("owns", []) for k in gone) else items[0]["body"]
        if isinstance(a, dict) and not a["conflicts"]:
            for s in ("create", "edit", "same"): seen[s] = seen.get(s, 0) + sum(x["state"] == s for x in a["items"])
            for k in ("retire",): seen[k] = seen.get(k, 0) + len(a[k])
            for k in ("adopted", "misfits", "removed_fields", "frozen", "unowned_after"): seen[k] = seen.get(k, 0) + len(a["facts"][k])
            seen["inherits"] = seen.get("inherits", 0) + sum(len(x["inherits"]) for x in a["facts"]["access"]["filings"])
            seen["unend"] = seen.get("unend", 0) + sum(x["unend"] for x in a["items"])
            try:
                context.AGENT.dry = True; d = apply.run(OP, spoken(mgr, items)); context.AGENT.dry = False
                apply.run(OP, dict(spoken(mgr, items), expect=d["plan_sha256"])); wrote += 1
            except errors.Fail as e: refused += 1; seen.setdefault("not written", []).append("%s %s %s" % (e.status, e.msg[:90], getattr(e, "more", None) or vars(e)))
            finally: context.AGENT.dry = False
            for x in a["items"][:3]: write(rnd.choice(people), [{"op": "node", "body": {"kind": "Thing%d" % rnd.randrange(0, 130, 11), "a": "x", "e": 1}}])
C.add("1 the same answer for every release of the history (%d written, %d not)" % (wrote, refused), not bad, bad[:4])
print(J(seen, default=str)[:900])
need = ("create", "edit", "same", "retire", "adopted", "inherits", "unowned_after", "misfits", "unend", "moving between managers")
C.add("1 the history had each case", wrote > 10 and all(seen.get(k) for k in need), [k for k in need if not seen.get(k)])
S1 = {"key": "setup:X", "body": {"kind": "Setup", "name": "X"}}
ways = {"no list": {}, "empty": [], "no setup": [{"key": "a", "body": {"kind": "Note"}}], "one key twice": [S1, {"key": "a", "body": {}}, {"key": "a", "body": {}}],
        "owns not keys": [{"key": "setup:X", "body": {"kind": "Setup", "name": "X", "owns": [OP]}}], "a setup and no more": [S1]}
for name, items in ways.items():
    a, b = both("X", items); C.add("2 %s: the same" % name, a == b, (a, b))
finish("release_whole", C, "a release compared as a whole answers what it answered record by record")
