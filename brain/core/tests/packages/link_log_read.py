"""An install answers the same whether it reads the log of ties (link_log_reads on) or the link halves, on one database: a release, a
version that drops things, a refusal, a package whose identity a release puts in its group and its end, the first version again, and
a person who may not install. Every record's filing events and every group's joins are the same both ways after each step.
Then the pages of an install's look and of core_tools_moved over one release, at one and at ten times the filing history of the
package's records, both ways: the look reads the same pages at both, and one record's filing events, with the
log read, cost about the same at both."""
import json, time

from lib import *

C = Checks(); J = lambda o: json.dumps(o, default=str, sort_keys=True)
w = World("link_log_read"); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9971, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
X = w.person(9972, J({"kind": "Person", "name": "x"}))


def reads(on):
    w.su.execute("INSERT INTO core_setting (key, value) VALUES ('link_log_reads', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                 ("true" if on else "false",))


def look(rel, who=OP):
    try: return w.run(who, "SELECT core_apply(%s::json, only_try => true)", (J(rel),))[0][0]
    except psycopg.Error as e: return (e.sqlstate, e.diag.message_primary)


def events():
    return w.rows("SELECT n.id, e.* FROM node n, core_apply_in_events(n.id) e ORDER BY 1, 2, 3, 4, 5")


def joins():
    return (sorted(J(r) for r in w.rows("SELECT dst, by FROM link_log WHERE kind = 1 AND op = 1")),
            sorted(J(r) for r in w.rows("SELECT node, by FROM fact WHERE source = 'core' AND body->>'op' = 'link.add' AND body->>'kind' = '1' AND body->>'side' = 'dst'")))


def step(name, rel, who=OP):
    reads(False); old = look(rel, who); reads(True); new = look(rel, who)
    C.add("%s: the same answer both ways" % name, J(old) == J(new), (str(old)[:300], str(new)[:300]))
    reads(False)
    if who == OP and isinstance(old, dict) and old.get("changes") and not old.get("in_the_way"):
        w.run(OP, "SELECT core_apply(%s::json, looked_at => %s)", (J(rel), old["digest"]))
    reads(False); e0 = events(); reads(True); e1 = events()
    C.add("%s: every record's filing events the same both ways after it" % name, e0 == e1, (len(e0), len(e1), [r for r in e0 if r not in e1][:3]))
    a, b = joins(); C.add("%s: every group's joins the same both ways" % name, a == b, (a[:3], b[:3]))
    return old


def release(pkg, v, pages, tool=True):
    low = pkg.lower(); s = "setup:%s/%d" % (low, v); seen = [{"kind": "see", "holder": ALL}]; inside = [{"kind": "in", "dst_key": s}]
    recs = [{"key": s, "body": {"kind": "Setup", "name": pkg, "version": v, "shape": "Setup/1"}, "grants": seen}]
    if tool:
        recs.append({"key": "tool:%s/new" % low, "body": {"kind": "Tool", "name": "new_" + low, "description": "One more",
                     "input": {"type": "object", "properties": {}}, "steps": []}, "links": inside, "grants": seen})
    recs += [{"key": "page:%s/p%d" % (low, i), "body": {"kind": "Page", "name": "p%d" % i, "v": v}, "links": inside, "grants": seen} for i in pages]
    return [{"package": pkg, "scope": "all", "version": "%d.0.0" % v, "records": recs}]


def team(ver, on=True, name="Team"):
    """a package whose automation identity a release puts in the package's own group; on False: the next version drops it"""
    low = name.lower(); n = [int(x) for x in ver.split(".")]; st = "setup:%s/%s" % (low, ver); rel = "%s@%s" % (name, ver)
    who = "@identity:automations:" + low; ident = "automation-identity:@seed:automations:" + low
    inside = [{"kind": "in", "dst_key": st}]; seen = [{"kind": "see", "holder": ALL}]
    joins_ = [["automation-identity:%s" % w.one("SELECT core_key_id_of(%s, %s)", (OP, "automations:" + low)), "group:" + low]] if on else []
    recs = [{"key": st, "body": {"kind": "Setup", "shape": "Setup/1", "name": name, "version": n[0] * 10000 + n[1] * 100 + n[2],
                                 "owns": ["group:" + low] + ([ident] if on else [])}, "links": [], "grants": seen},
            {"key": "group:" + low, "body": {"kind": "Group", "name": name}, "links": [], "grants": []},
            {"key": "collection:%s/inbox" % low, "body": {"kind": "Collection", "name": "Inbox"}, "links": inside,
             "grants": [{"kind": "see", "holder_key": "group:" + low}] + ([{"kind": "change", "holder_key": who}] if on else [])},
            {"key": "release:" + rel, "body": {"kind": "PackageRelease", "package": name, "version": ver, "digest": rel, "types": [],
                                                "names": {}, "members": joins_, "public": [], "contributions": [], "uses": {}}, "links": [], "grants": seen},
            {"key": "installed:" + low, "body": {"kind": "Installed", "package": name, "version": ver, "release": rel, "digest": rel}, "links": [], "grants": seen}]
    if on:
        recs += [{"key": ident, "body": {"kind": "Identity", "name": low}, "links": [{"kind": "member", "dst_key": "group:" + low}], "grants": []},
                 {"key": "automation:%s/file" % low, "body": {"kind": "Automation", "name": low + ".file", "run_as": who,
                  "scope": "@seed:collection:%s/inbox" % low, "steps": [{"action": "note"}]}, "links": inside, "grants": []}]
    return [{"package": name, "scope": "all", "version": ver, "records": recs}]


C.add("the switch is off until it is set", w.one("SELECT core_link_log_reads()") is False)
step("a first version", release("M", 1, range(6)))
step("a next version that drops the tool and two pages", release("M", 2, (0, 1, 2, 3), tool=False))
step("a package whose identity a release puts in its group", team("1.0.0"))
step("its next version drops the identity", team("1.1.0", on=False))
a = step("refused: a record another package holds", [dict(release("M", 3, (0,))[0], records=release("M", 3, (0,))[0]["records"] +
         [{"key": "group:team", "body": {"kind": "Group", "name": "q"}, "links": [{"kind": "in", "dst_key": "setup:m/3"}]}])])
C.add("... it is refused, or stands in the way", isinstance(a, tuple) or bool(a.get("in_the_way")), str(a)[:300])
step("another such package", team("1.0.0", name="Crew"))
step("that package ends", [{"package": "Crew", "scope": "all", "version": "1.0.0", "records": []}])
step("the first version again", release("M", 4, range(6)))
a = step("a person who may not install looks", release("M", 5, range(6)), who=X)
C.add("... and is refused the same way", isinstance(a, tuple), str(a)[:200])

# ---- pages: the filing history of the package's records, once and ten times
SIDE = w.node(OP, 9973, J({"kind": "Collection", "name": "side"}))
P = [w.one("SELECT core_apply_id(%s, NULL, %s)", (OP, "page:m/p%d" % i)) for i in range(6)]
def churn(k):
    for j in range(k):
        w.link(OP, P[j % 6], SIDE, IN); w.unlink(OP, P[j % 6], SIDE, IN)

NEXT = J(release("M", 6, range(6)))
def pages(sql, p):
    with As(w.app, OP) as c:
        c.execute("SET LOCAL jit = off"); c.execute(sql, p)
        t0 = time.perf_counter(); c.execute(sql, p); s = time.perf_counter() - t0
        q = c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, p).fetchone()[0][0]["Plan"]
    return q.get("Shared Hit Blocks", 0) + q.get("Shared Read Blocks", 0), round(s, 3)

def moved_pages():
    """over the transactions of the last hundred filings: a window as the change listener asks it"""
    lo = w.one("SELECT min(tx)::text::numeric FROM (SELECT tx FROM fact WHERE source = 'core' AND body->>'op' = 'link.remove' ORDER BY tx DESC LIMIT 100) t")
    hi = w.one("SELECT max(tx)::text::numeric + 1 FROM fact")
    q = w.su.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT core_tools_moved(%s, %s)", (lo, hi)).fetchone()[0][0]["Plan"]
    return q.get("Shared Hit Blocks", 0) + q.get("Shared Read Blocks", 0)

def owner_pages(x):
    q = w.su.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT count(*) FROM core_apply_in_events(%s)", (x,)).fetchone()[0][0]["Plan"]
    return q.get("Shared Hit Blocks", 0) + q.get("Shared Read Blocks", 0)

runs = {}
for times, k in (("1x", 100), ("10x", 900)):
    churn(k); w.su.execute("VACUUM ANALYZE"); runs[times] = {}
    for on in (False, True):
        reads(on)
        runs[times]["rows" if on else "halves"] = {"look": pages("SELECT core_apply(%s::json, only_try => true)", (NEXT,)),
                                                   "tools_moved": moved_pages(), "one record's filings": owner_pages(P[0])}
reads(False)
for way in ("halves", "rows"):
    a, b = runs["1x"][way]["look"][0], runs["10x"][way]["look"][0]
    C.add("%s: ten times the filing history, the look reads the same pages" % way, b <= 1.25 * a + 50, (a, b))
a, b = runs["1x"]["rows"]["one record's filings"], runs["10x"]["rows"]["one record's filings"]
C.add("with the log of ties read, one record's filing events at ten times the history cost at most a quarter more pages", b <= 1.25 * a + 50, (a, b))
print(J(runs))
finish("link_log_read", C, "an install reads the log of ties as it reads the link halves", runs)
