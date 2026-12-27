"""A release written by the database in one call (sql/packages/release.sql, core_apply), against the API's own way of writing it.
  1 a history of releases of three managers, written in two brains, one each way: the same releases go in and the same records, links, facts, ends and
    setups in force stand there after every one, but for times and for how a body's text is spaced
  2 what is sent again writes nothing; what is refused writes nothing, and says every reason; a brain that changed since the look is refused
  3 whoever is no operator is refused"""
import collections, json, os, random, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from psycopg_pool import ConnectionPool
from lib import *
sys.path.insert(0, REPO)
from core.api.records import apply as records_apply, batch, keys
from core.api.request import context, errors, postgres
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above

C = Checks(); J = json.dumps
NAMES = {1: "member", 2: "see", 3: "change", 4: "same-as", 5: "in"}
MGRS = {"M0": 0, "M1": 45, "M2": 90}


class Brain:
    """a brain with the same people, groups and collections at the same ids, whatever its database is called"""
    def __init__(self, name):
        self.w = w = World(name); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
        self.op = w.person(9961, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (self.op,))
        self.people = [w.person(9962 + i, J({"kind": "Person", "name": "p%d" % i})) for i in range(3)]
        self.pool = ConnectionPool(dsn(name, "core_app", APP_PW), min_size=1, max_size=2, open=True, kwargs={"prepare_threshold": 0})
        self.groups = [self.node(self.op, "group:g%d" % i, {"kind": "Group", "name": "g%d" % i}) for i in range(3)]
        for g in self.groups: self.write(self.op, [{"op": "link", "src": self.op, "dst": g, "kind": "member"}])
        self.out = [self.node(self.op, "out:%d" % i, {"kind": "Collection", "name": "out %d" % i}) for i in range(4)]
        r = random.Random(5)
        for o in self.out: self.write(self.op, [{"op": "link", "src": r.choice(self.people + self.groups), "dst": o, "kind": r.choice(["see", "change"])}])

    def write(self, me, ops):
        postgres.pool = self.pool; keys.OPERATOR = self.op
        return batch.write(me, ops)

    def node(self, me, key, body): return self.write(me, [{"op": "node", "key": key, "body": body}])[0]["id"]

    def given(self):   # the change rights the releases gave that stand
        return {(str(h), str(n)) for h, n in self.w.rows("SELECT g.holder, g.node FROM release_right g JOIN link l ON (l.src, l.dst, l.kind, l.seq) = (g.holder, g.node, g.kind, g.link)")}

    def id(self, key, space=None): return str(self.w.one("SELECT core_apply_id(%s, %s, %s)", (self.op, space, key)))

    def old(self, mgr, items):
        """as the API writes a release: a try, then the write of what was tried"""
        postgres.pool = self.pool; keys.OPERATOR = self.op
        try:
            context.AGENT.dry = True; d = records_apply.run(self.op, spoken(mgr, items)); context.AGENT.dry = False
            records_apply.run(self.op, dict(spoken(mgr, items), expect=d["plan_sha256"])); return None
        except errors.Fail as e: return "%s %s" % (e.status, e.msg)
        finally: context.AGENT.dry = False

    def apply(self, releases, me=None, **how):
        """the answer, or (code, which refusal, what it says, the answer it refuses)"""
        how = how or {"only_try": True}
        try: return self.w.run(me or self.op, "SELECT core_apply(%s::json, looked_at => %s, only_try => %s, only_these => %s)", (J(releases), how.get("looked_at"), how.get("only_try", False), how.get("only")))[0][0]
        except psycopg.Error as e:
            d = e.diag.message_detail
            return (e.sqlstate, e.diag.constraint_name, e.diag.message_primary, json.loads(d) if d and d.startswith("{") else e.diag.context)

    def put(self, releases):
        looked = self.apply(releases)
        return looked if isinstance(looked, tuple) else self.apply(releases, looked_at=looked["digest"])

    def state(self):
        """everything that stands there, but for times and the numbers of facts"""
        rows = lambda sql: collections.Counter(J(list(r), default=str, sort_keys=True) for r in self.w.rows(sql))
        plain = "f.body - 'lid' - 'at' - 'until' - 'fact' - 'pair' - 'undoes' || CASE WHEN f.body->>'prev' IS JSON THEN jsonb_build_object('prev', (f.body->>'prev')::jsonb) ELSE '{}' END"
        return {"records": rows("SELECT id, CASE WHEN body IS JSON THEN body::jsonb ELSE to_jsonb(body) END, rev, by FROM node"),
                "links": rows("SELECT src, dst, kind, until, by FROM link"),
                "facts": rows("SELECT f.node, %s, f.source, f.by FROM fact f" % plain),
                "ends": rows("SELECT node, reason FROM node_end"), "nesting": rows("SELECT node, kind, anc, paths FROM closure"),
                "in force": rows("SELECT scope, name, setup, version, by FROM landed"), "kinds": rows("SELECT scope, kname, setup, fields, spec, mode, frozen FROM landed_kind"),
                "declared": rows("SELECT key, setup, name, value, by FROM landed_decl"), "held": rows("SELECT id, setup, name FROM landed_hold")}

    def last(self): return self.w.one("SELECT (SELECT max(id) FROM fact)::text || ' ' || (SELECT count(*) FROM link) || ' ' || (SELECT sum(rev) FROM node)")


def spoken(mgr, items):
    out = [dict({k: v for k, v in d.items() if v is not None}, links=[dict(x, kind=NAMES[x["kind"]]) for x in d["links"]], grants=[dict(x, kind=NAMES[x["kind"]]) for x in d["grants"]]) for d in items]
    return {"manager": mgr, "setup": out[0], "desired": out[1:]}

def asked(mgr, v, items): return [dict(package=mgr, scope="all", version="1.%d.0" % v, records=[d for d in (lambda s: [s["setup"]] + s["desired"])(spoken(mgr, items))])]

def apart(a, b):
    return {k: ([x[:300] for x in list((a[k] - b[k]).elements())[:3]], [x[:300] for x in list((b[k] - a[k]).elements())[:3]]) for k in a if a[k] != b[k]}


# ---- 1 the history
def record(B, i, mgr, v):
    r = random.Random("%d %s %d" % (i, mgr, v // 2 if i % 3 else 0))
    kind = {0: "Kind", 1: "GlobalDeclaration"}.get(i % 11, ["Type", "Tool", "List"][i % 3])
    b = {"kind": kind, "name": "r%d" % i, "package": mgr, "v": r.randrange(3)}
    if kind == "Kind": b = {"kind": "Kind", "name": "Thing%d" % i, "shape": "Kind/2", "fields": {f: {"type": "string"} for f in r.sample("abcde", 3)}}
    if kind == "GlobalDeclaration": b = {"kind": "GlobalDeclaration", "key": "erase.keep:%s%d" % (mgr, i), "value": True, "n": r.randrange(3)}
    links = [{"kind": 5, "dst_key": "setup:%s:%d" % (mgr, v)}] if i % 7 else []
    if r.random() < .3: links.append({"kind": 5, "dst": r.choice(B.out)})
    if r.random() < .2: links.append({"kind": r.choice([4, 5]), "dst_key": "rec:%d" % r.randrange(120)})
    if r.random() < .1: links.append({"kind": 5, "dst_key": "made:%d" % (i % 4), "dst_space": B.groups[0]})
    grants = [{"kind": r.choice([2, 3]), "holder": h} for h in r.sample(B.people + B.groups + [ALL], r.randrange(4))]
    if r.random() < .1: grants.append({"kind": 2, "holder_key": "group:g1"})
    d = {"key": "rec:%d" % i, "space": None, "body": b, "links": links, "grants": grants}
    if i % 13 == 0: d.update(key="made:%d" % i, space=B.groups[0])
    return d

def release(B, mgr, v):
    r = random.Random("%s %d" % (mgr, v)); base = MGRS[mgr]
    has = [base + n for n in range(45) if random.Random("%s %d %d" % (mgr, n, v // 3)).random() < .75]
    if v % 3 == 2: has.append((base + 50 + v) % 135)                 # one of a neighbour's
    setup = {"kind": "Setup", "name": mgr, "version": v + 1, "shape": "Setup/1"}
    if v % 3: setup["owns"] = sorted("rec:%d" % i for i in has if i % 7 == 0 and i % 13)
    if v % 4 == 1: setup["holds"] = [r.choice(B.out)]
    items = [{"key": "setup:%s:%d" % (mgr, v), "space": None, "body": setup, "links": [], "grants": [{"kind": 2, "holder": B.groups[2]}] if v % 2 else []}] + [record(B, i, mgr, v) for i in has]
    keys = {d["key"] for d in items}                                 # a link to a record nobody made would refuse the whole release
    there = lambda x: "dst_key" not in x or x["dst_key"] in keys or B.w.one("SELECT EXISTS (SELECT 1 FROM node WHERE id = core_apply_id(%s, %s, %s))", (B.op, x.get("dst_space"), x["dst_key"]))
    for d in items: d["links"] = [x for x in d["links"] if there(x)]
    return items

def untie(X, taken):
    """the one thing the API's way does not do: a change right that an earlier version gave and a later one does not ends with it"""
    taken = [x for x in taken if X.w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", x)]
    if taken: X.write(X.op, [{"op": "unlink", "src": h, "dst": n, "kind": "change"} for h, n in taken])
    return len(taken)


def history():
    A, B = Brain("core_release_old"), Brain("core_release_new"); r = random.Random(11)
    for X in (A, B):   # the API's way makes a Setup for each version; keeping one (one_setup) is the release's alone, shown in one_setup_sight
        X.w.su.execute("INSERT INTO core_setting (key, value) VALUES ('one_setup', 'false') ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value")
    for X in (A, B):
        n = random.Random(12)
        for i in range(24):                                          # records from before any release
            b = {"kind": n.choice(["Type", "Tool", "List"]), "name": "r%d" % i, "v": 0}
            if i % 3: b["package"] = "M%d" % (i % 4)
            x = X.node(X.op, "rec:%d" % (i * 5), b)
            if i % 3 == 0:
                s = X.node(X.op, "older:%d" % i, {"kind": "Setup", "name": "M%d" % (i % 4), "version": 0, "shape": "Setup/1"}); X.write(X.op, [{"op": "link", "src": x, "dst": s, "kind": "in"}])
            if i % 4 == 0: X.write(X.op, [{"op": "link", "src": X.people[0], "dst": x, "kind": "change"}, {"op": "link", "src": X.groups[1], "dst": x, "kind": "see"}])
            if i % 8 == 0: X.write(X.people[0], [{"op": "fact", "node": x, "body": {"kind": "said"}, "source": "test"}])
    C.add("1 the two brains start alike", A.state() == B.state(), apart(A.state(), B.state()))
    wrote, refused, bad, seen, again, listed = 0, 0, [], collections.Counter(), [], []
    for v in range(12):
        for mgr in MGRS:
            items = release(A, mgr, v)
            for turn in range(2):                                    # as sent, then without what is somebody else's, so that it goes in
                was = B.last(); look = B.apply(asked(mgr, v, items))
                if B.last() != was: bad.append((mgr, v, "a look wrote"))
                if isinstance(look, dict) and look["in_the_way"]:
                    said = B.apply(asked(mgr, v, items), looked_at=look["digest"]); seen["refused"] += 1
                    if B.last() != was or said[:2] != ("23514", "apply_in_the_way"): bad.append((mgr, v, "a refused release", said))
                given = B.given(); one = A.old(mgr, items); new = look if isinstance(look, tuple) else B.apply(asked(mgr, v, items), looked_at=look["digest"])
                seen["rights a release no longer gave"] += untie(A, given - B.given())
                if (one is None) != isinstance(new, dict): bad.append((mgr, v, turn, "old: %s" % one, "new: %s" % (new if isinstance(new, tuple) else "written",)))
                d = apart(A.state(), B.state())
                if d: bad.append((mgr, v, turn, d)); break
                if one is None: break
                gone = {x["name"] for x in (look["in_the_way"] if isinstance(look, dict) else [])}
                items = [items[0]] + [d for d in items[1:] if d["key"] not in gone]
                if gone & set(items[0]["body"].get("owns", [])): items[0]["body"] = {k: x for k, x in items[0]["body"].items() if k != "owns"}
            if one is None:
                wrote += 1; seen.update(x["change"] for x in new["changes"]); seen["access"] += len(new["access"])
                was = B.last(); same = B.apply(asked(mgr, v, items), only=["new"])
                # a record it lists nowhere is taken over once more, or nobody's: the comparison says which, for both ways
                d = B.w.run(B.op, "SELECT core_apply_diff(%s, %s::jsonb)", (mgr, J(items)))[0][0]
                if d["conflicts"]: ok = same[:2] == ("23514", "apply_in_the_way"); seen["refused again"] += 1
                elif any(x["state"] != "same" for x in d["items"]): ok = same[:2] == ("23514", "apply_not_only_these"); seen["taken over again"] += 1
                else: ok = isinstance(same, dict) and not same["changes"] and not same["access"]; seen["sent again"] += 1
                if not ok or B.last() != was: again.append((mgr, v, same))
            else: refused += 1; seen["not written: " + one[:60]] += 1; print(J([mgr, v, look["in_the_way"][:3] if isinstance(look, dict) else look])[:900])
            if bad: break
            ops = [(r.randrange(3), "note:%d:%s:%d" % (v, mgr, k), {"kind": "Thing%d" % r.randrange(0, 130, 11), "a": "x", "e": 1}) for k in range(3)]
            for p, k, b in ops:
                got = []
                for X in (A, B):
                    try: X.node(X.people[p], k, b); got.append(None)
                    except errors.Fail as e: got.append(e.status)
                if got[0] != got[1]: bad.append((mgr, v, "a person's write", got))
        if bad: break
    print(J(seen))
    C.add("1 the same releases go in, and the same stands there after each (%d written, %d not)" % (wrote, refused), not bad and wrote > 10, bad[:3])
    C.add("1 the history had each case", all(seen[k] for k in ("new", "changed", "gone", "refused", "access", "refused again", "taken over again")), dict(seen))
    C.add("2 a release sent again writes nothing", not again, again[:2])
    kept = {(k, str(n), str(a)): p for k, n, a, p in B.w.rows("SELECT kind, node, anc, paths FROM closure")}
    true = {(k, str(n), str(a)): p for (k, n, a), p in closure_truth(B.w.su).items()}
    C.add("1 the nesting kept is the nesting there is", kept == true, list(set(kept.items()) ^ set(true.items()))[:4])
    return A, B


if __name__ == "__main__":
    A, B = history()
    look = release(B, "M0", 99); was = B.last()
    for who in (B.people[0], B.groups[0]): C.add("3 whoever is no operator is refused", B.apply(asked("M0", 99, look), me=who)[0] == "42501")
    C.add("3 and wrote nothing", B.last() == was)
    finish("release_written", C, "a release written in one call is the release the API writes record by record")
