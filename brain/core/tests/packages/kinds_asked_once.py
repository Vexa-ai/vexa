"""What lies in a package's collection is not asked for its kinds again each time the collection goes into the next setup (sql/packages/kinds.sql, b2_in).
  1 as many calls of the check for 200 records as for 20, for a package of everybody's and for one of a group, while groups have kinds of their own
  2 it need not be: for every record in it the kinds that hold are the same with the new setup and without it
  3 a collection of another maker is asked as before, and so is a record that is filed itself
  4 the filing of many records asks once for each who made it, also on a connection that filed single ones before (sql/reading/index-words.sql)
  5 a version that changes the kind still reads its records: a refusing kind that some of them do not fit goes in as one that warns"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from any_depth import ALL_CHANGES, package
from release_written import *

B = Brain("core_kinds_asked_once"); w = B.w; op = B.op; C = Checks()


def rel(name, kind, ver, box=True):
    """a release with its kind and its tool in its setup's lists, as the installer writes them, and a collection of everybody's"""
    p = json.loads(J(package(name, kind, ver=ver, without=() if box else ("collection",))).replace(', "each": true', ""))
    names = [r["body"] for r in p["records"] if r["body"]["kind"] == "PackageRelease"][0]["names"]
    p["records"][0]["body"].update(kinds=names["Kind"], tools=names["tool"])
    p["records"][1]["key"] = "kind:" + kind.lower()                         # as the installer keys it: one record a name, whichever package has it
    return p


def end(name, ver): return {"package": name, "scope": "all", "version": ver, "records": []}


def ask(*releases, look=False, me=None, at=ALL):
    """"" when it goes in; else what stands in the way"""
    try: a = w.run(me or op, "SELECT core_apply(%s::json, only_try => %s, only_these => %s, at => %s)", (J(list(releases)), look, None if look else ALL_CHANGES, at))[0][0]
    except psycopg.Error as e: a = json.loads(e.diag.message_detail) if e.diag.constraint_name == "apply_in_the_way" else {"in_the_way": [{"why": str(e)}]}
    return "; ".join(x["why"] for x in a["in_the_way"])



maker, other = B.people[0], B.people[1]
def group(who, name):
    g = B.node(who, "place:" + name, {"kind": "Group", "name": name}); w.link(who, who, g, MEMBER); return g
G, H = group(maker, "one"), group(other, "two")
at_key = lambda place, k: str(w.one("SELECT core_apply_id(core_keeper(%s), NULL, %s)", (place, k)))
in_force = lambda name, place: str(w.one("SELECT setup FROM landed WHERE name = %s AND scope = %s", (name, place)))   # the package's Setup in force
why = ask(rel("People", "Human", "1.0.0")) or ask(rel("Mine", "Fish", "1.0.0"), me=maker, at=G) or ask(rel("Yours", "Fish", "1.0.0"), me=other, at=H)
C.add("1 packages go in: everybody's, and one in each of two groups with a kind of the same name", why == "", why)
box, mine = at_key(ALL, "collection:people/inbox"), at_key(G, "collection:mine/inbox")

def fill(who, where, n, kind):
    made = []
    for i in range(n):
        made.append(B.node(who, "r%s%d%d" % (where[:4], n, i), {"kind": kind, "line": "n%d" % i})); B.write(who, [{"op": "link", "src": made[-1], "dst": where, "kind": "in"}])
    return made
w.link(str(w.one("SELECT core_keeper(%s)", (G,))), maker, mine, 3)
w.su.execute("ALTER SYSTEM SET track_functions = 'all'"); w.su.execute("SELECT pg_reload_conf()")
calls = lambda name="b2_check": w.one("SELECT coalesce(sum(calls), 0)::int FROM pg_stat_user_functions WHERE funcname = %s", (name,))
def asked(*a, **k):
    """how often the check ran while the release went in, and how often it was asked who made a record"""
    time.sleep(1.2); was = calls(), calls("core_made_here"); why = ask(*a, **k); time.sleep(1.2); return why, calls() - was[0], calls("core_made_here") - was[1]

for name, kind, who, at, where in (("People", "Human", op, ALL, box), ("Mine", "Fish", maker, G, mine)):
    recs = fill(who, where, 20, kind)
    first = asked(rel(name, kind, "2.0.0"), me=who, at=at); recs += fill(who, where, 180, kind); then = asked(rel(name, kind, "3.0.0"), me=who, at=at)
    C.add("1 %s goes to its next version, and the check runs as often with 200 records as with 20" % name, first[0] == then[0] == "" and 0 < first[1] == then[1] < 40, (first, then))
    C.add("4 and who made each of the 200 records is asked once", then[2] < 300, then)

# ---- 2: collections that lie in no setup yet, one of each maker, with records of three people
keeper = str(w.one("SELECT core_keeper(%s)", (G,)))
near = lambda recs, *going: [w.rows("SELECT k, ARRAY(SELECT unnest(core_kind_near(k, %s" + ", %s" * len(going) + ")) ORDER BY 1)::text FROM unnest('{Human,Fish,Else}'::text[]) k ORDER BY 1", (r, *going)) for r in recs]
for name, owner, place in (("everybody's", op, ALL), ("a group's", keeper, G)):
    loose = B.node(owner, "loose", {"kind": "Collection", "name": "Loose"}); recs = []
    for who in (op, maker, other):
        if who != owner: w.link(owner, who, loose, 3)
        recs += fill(who, loose, 1, "Else")
    st = in_force("People" if place == ALL else "Mine", place); alone, going = near(recs), near(recs, st)
    C.add("2 the kinds that hold for a record in %s collection are the same once that maker's setup holds the collection" % name, alone == going, (alone, going))

# ---- 3
theirs = B.node(other, "box", {"kind": "Collection", "name": "Box"}); fish = fill(other, theirs, 1, "Fish")[0]
w.link(other, G, theirs, 3); w.link(other, op, theirs, 3); w.link(other, op, fish, 3)
def into(who, a, b):
    was = calls()
    try: B.write(who, [{"op": "link", "src": a, "dst": b, "kind": "in"}]); why = ""
    except errors.Fail as e: why = str(e.msg)
    time.sleep(1.2); return why, calls() - was
time.sleep(1.2); got = into(op, theirs, in_force("People", ALL)); C.add("3 a collection that somebody else made is asked with all that lies in it", got[0] == "" and got[1] >= 1, got)

# ---- 5
mode = lambda: w.rows("SELECT k.mode FROM landed_kind k JOIN landed l USING (setup) WHERE l.name = 'People' AND k.kname = 'Human' AND NOT k.frozen")
def changed(ver, **fields):
    p = rel("People", "Human", ver); p["records"][1]["body"]["fields"].update(fields); return p
was = mode(); why = ask(changed("4.0.0", size={"required": False})); C.add("5 a field more that nobody must fill: the kind goes on refusing", why == "" and was == mode() == [("refuse",)], (why, was, mode()))
got = asked(changed("5.0.0", size={"required": True})); reads = calls("core_release_misses"); C.add("5 a field that the records lack: they were read, and the kind only warns now", got[0] == "" and reads >= 200 and mode() == [("warn",)], (got, reads, mode()))
w.su.execute("ALTER SYSTEM RESET track_functions"); w.su.execute("SELECT pg_reload_conf()")
finish("kinds_asked_once", C, "a collection goes into the next setup of its package without asking all that lies in it again")
