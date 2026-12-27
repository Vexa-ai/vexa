"""A kind or a tool passes from one package to another once the first has given it up (sql/packages/release-checks.sql, core_release_taken): its setup in
force lists it no more. The records of the kind stay as they are.
  1 in two requests, and in one when the package that gives it up stands first; and back again
  2 a name that is in force, or given up only in a version that is not in force, is not given up; nor is one of a package that ended
  3 a group's package takes no name that a package above ever had, and none of another group; packages of one group pass it like everyone's
  4 a kind whose records lie only in a collection that a release ended stays until it is brought back, or they were filed elsewhere before
  5 the same while groups have kinds of their own, when everyone's kinds are asked again as a collection goes into the next setup (kinds.sql, b2_in)
  6 the package that gives a kind up may use the one that takes it: it stands first all the same, and what it needs is found in the request"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from any_depth import ALL_CHANGES, package
from release_written import *

B = Brain("core_name_passes"); w = B.w; op = B.op; C = Checks()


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


key = lambda k: str(w.one("SELECT core_apply_id(%s, NULL, %s)", (op, k)))
HELD = "a setup of People has the Kind Human"
holder = lambda: w.rows("SELECT l.name, k.frozen FROM landed_kind k JOIN landed l USING (setup) WHERE k.kname = 'Human'")

# ---- 1
C.add("1 a package with a kind goes in", ask(rel("People", "Human", "1.0.0")) == "")
box = key("collection:people/inbox"); people = B.people
recs = [B.node(op, "h%d" % i, {"kind": "Human", "line": "n%d" % i}) for i in range(3)]
for r in recs: B.write(op, [{"op": "link", "src": r, "dst": box, "kind": "in"}])
state = lambda: (w.rows("SELECT id::text, rev, body, xmin::text, ctid::text FROM node WHERE id = ANY (%s::uuid[]) ORDER BY id", (recs,)),
                 w.rows("SELECT src::text, dst::text, kind, by::text FROM link WHERE src = ANY (%s::uuid[]) OR dst = ANY (%s::uuid[]) ORDER BY 1, 2, 3", (recs, recs)),
                 [w.may(who, r, k) for who in people for r in recs for k in (2, 3)])
was = state()
gives, takes = rel("People", "Other", "2.0.0"), rel("Crm", "Human", "1.0.0")
C.add("2 while it is in force nobody takes it", "is already People's" in ask(takes, look=True), ask(takes, look=True))
C.add("1 in one request, the one that takes it first: refused", HELD in ask(takes, gives, look=True), ask(takes, gives, look=True))
C.add("1 in one request, the one that gives it up first: a look says that it goes in", ask(gives, takes, look=True) == "", ask(gives, takes, look=True))
C.add("2 after a look nothing is given up", "is already People's" in ask(takes, look=True))
C.add("1 given up alone", ask(gives) == ""); C.add("1 and then taken", ask(takes) == "", ask(takes, look=True))
C.add("1 the kind holds as the other's now", holder() == [("Crm", False)], holder()); C.add("1 its records are untouched: the row, the revision, the links and who may do what", state() == was)
try: B.node(op, "bad", {"kind": "Human"}); C.add("1 a record that misses its field is refused", False)
except errors.Fail as e: C.add("1 a record that misses its field is refused", "Human" in str(e.msg), e.msg)
C.add("1 so did the one record that declares the kind", w.rows("SELECT b2_json(s.body)->>'name' FROM link l JOIN landed d ON d.setup = l.dst JOIN node s ON s.id = l.dst WHERE l.src = %s AND l.kind = 5", (key("kind:human"),)) == [("Crm",)]
      and not w.one("SELECT count(*) FROM node_end WHERE node = %s", (key("kind:human"),)))
C.add("1 the tool went with it", w.rows("SELECT l.name FROM landed l JOIN link f ON f.dst = l.setup AND f.kind = 5 JOIN node n ON n.id = f.src WHERE b2_json(n.body)->>'name' = 'new_human'") == [("Crm",)])
C.add("1 the first does not take it back while it is the other's", "is already Crm's" in ask(rel("People", "Human", "3.0.0"), look=True))
C.add("1 back again, in one request", ask(rel("Crm", "Else", "1.1.0"), rel("People", "Human", "3.0.0")) == ""); C.add("1 it is the first one's, the records untouched", holder() == [("People", False)] and state() == was, holder())

# ---- 2
C.add("2 a third package names it: refused", "is already People's" in ask(rel("Third", "Human", "1.0.0"), look=True))
C.add("2 a package that ended holds its names", ask(rel("Gone", "Bird", "1.0.0")) == "" and ask(end("Gone", "1.0.0")) == "" and "a setup of Gone has the Kind Bird" in ask(rel("Third", "Bird", "1.0.0"), look=True), ask(rel("Third", "Bird", "1.0.0"), look=True))

def takes_in(k, who):
    w.su.execute("SELECT set_config('core.caller', %s, false)", (op,))
    try: return w.su.execute("SELECT core_apply_adoptable(%s, %s, 'Kind')", (key(k), who)).fetchone()[0]
    finally: w.su.execute("SELECT set_config('core.caller', '', false)")
C.add("2 nor is its record of the kind taken in, as one that was given up is", takes_in("kind:bird", "Third") is None and takes_in("kind:other", "Third") == {"by": "given up"}, takes_in("kind:other", "Third"))

# ---- 3
maker, other = people[0], people[1]
def group(who, name):
    g = B.node(who, "place:" + name, {"kind": "Group", "name": name}); w.link(who, who, g, MEMBER); return g
G, H = group(maker, "one"), group(other, "two")
C.add("3 at the top a name was given up", ask(rel("People", "Other", "4.0.0")) == "")
mine = ask(rel("Mine", "Human", "1.0.0"), look=True, me=maker, at=G); C.add("3 a package of a group does not take it", "has the Kind Human" in mine and "has the tool new_human" in mine, mine)
C.add("3 a group's package with a kind of its own, and one in another group with the same name", ask(rel("Mine", "Fish", "1.0.0"), me=maker, at=G) == "" and ask(rel("Yours", "Fish", "1.0.0"), me=other, at=H) == "")
C.add("3 one group's package gives it up", ask(rel("Mine", "Bee", "2.0.0"), me=maker, at=G) == "")
why = ask(rel("Next", "Fish", "1.0.0"), look=True, me=other, at=H); C.add("3 in the other group it is still held", "is already Yours's" in why, why)
C.add("3 and in the first another package of the group takes it", ask(rel("Next", "Fish", "1.0.0"), me=maker, at=G) == "", ask(rel("Next", "Fish", "1.0.0"), look=True, me=maker, at=G))

gear = "a setup of Toolbox has the tool new_gear"
C.add("3 a tool given up above", ask(rel("Toolbox", "Gear", "1.0.0")) == "" and ask(rel("Toolbox", "Cog", "2.0.0")) == "")
why = ask(rel("Mine", "Gear", "2.5.0"), look=True, me=maker, at=G); C.add("3 is not taken by a group's package", gear in why, why)

# ---- 4
C.add("4 the package drops the collection too", ask(rel("People", "Other", "5.0.0", box=False)) == "" and w.one("SELECT reason FROM node_end WHERE node = %s", (box,)) == "retired")
C.add("4 the records are there, and whoever read them reads them", state() == was)
why = ask(rel("Crm", "Human", "2.0.0"), look=True); C.add("4 but they are in no collection that is shown: the kind is not taken", "lie only in a collection that a release ended" in why, why)
why = ask(rel("People", "Other", "5.1.0")); C.add("4 the collection is brought back by a release", why == "" and not w.one("SELECT count(*) FROM node_end WHERE node = %s", (box,)), why)
C.add("4 and the kind passes, the records untouched", ask(rel("Crm", "Human", "2.0.0")) == "" and holder() == [("Crm", False)] and state() == was, ask(rel("Crm", "Human", "2.0.0"), look=True))
why = ask(rel("People", "Other", "5.3.0")); C.add("4 the package that gave it up goes on to its next version, the records in its collection", why == "" and state() == was, why)
home = B.node(op, "home", {"kind": "Collection", "name": "Home"}); crm = key("collection:crm/inbox")
def move(r, a, b): B.write(op, [{"op": "link", "src": r, "dst": b, "kind": "in"}]); w.run(op, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 5 RETURNING 1", (r, a))
for r in recs: move(r, box, crm)
both = [rel("Crm", "Else", "3.0.0", box=False), rel("People", "Human", "6.0.0")]
why = ask(*both, look=True); C.add("4 in one request with the end of the collection it is refused as well", "lie only in" in why, why)
for r in recs[:2]: move(r, crm, home)
C.add("4 one record left there still holds it", "lie only in" in ask(*both, look=True))
move(recs[2], crm, home); C.add("4 filed elsewhere before, they let it pass", ask(*both) == "" and holder() == [("People", False)], ask(*both, look=True))
# ---- 5
for r in recs: move(r, home, box)
was = state(); why = ask(rel("People", "Other", "7.0.0"), rel("Crm", "Human", "4.0.0")); C.add("5 with groups that have kinds of their own it passes in one request", why == "" and holder() == [("Crm", False)] and state() == was, why)
why = ask(rel("Crm", "Else", "4.1.0"), rel("People", "Human", "8.0.0")); C.add("5 and back in one request, the records still in the collection", why == "" and holder() == [("People", False)] and state() == was, why)
why = ask(rel("People", "Other", "9.0.0")) or ask(rel("People", "Other", "9.1.0")); C.add("5 the package that gave it up goes on to its next version before another takes it", why == "" and state() == was, why)
def refused(*ops):
    try: B.write(op, list(ops)); return ""
    except errors.Fail as e: return str(e.msg)
C.add("5 a kind that nobody has stays closed: no new record", "is frozen" in refused({"op": "node", "body": {"kind": "Human", "line": "x"}, "as": "x"}))
C.add("5 and none of its records is filed anywhere, into a setup neither", "is frozen" in refused({"op": "link", "src": recs[0], "dst": home, "kind": "in"}) and "is frozen" in refused({"op": "link", "src": recs[0], "dst": str(w.one("SELECT setup FROM landed WHERE name = 'People' AND scope = %s", (ALL,))), "kind": "in"}))
shelf = B.node(op, "shelf", {"kind": "Collection", "name": "Shelf"})
C.add("5 nor is a collection with them, unless it goes into a setup", "is frozen" in refused({"op": "link", "src": box, "dst": shelf, "kind": "in"}))
# ---- 6
def uses(r, **what):
    r["uses"] = what
    for x in r["records"]:
        if x["body"]["kind"] == "PackageRelease": x["body"]["uses"] = what
    return r
why = ask(uses(rel("People", "Other", "12.0.0"), Crm="^5.0"), rel("Crm", "Human", "5.0.0")); C.add("6 the one that gives it up uses the one that takes it, and stands first", why == "" and holder() == [("Crm", False)] and state() == was, why)
subset = w.one("""SELECT count(*) FROM landed_name r WHERE NOT EXISTS (
    SELECT 1 FROM record_head h JOIN node n ON n.id = h.node, core_release_setup_names(b2_json(n.body)) s
     WHERE h.kind = 'Setup' AND b2_json(n.body)->>'name' = r.package AND core_place_made(n.id) = r.scope AND s.sort = r.sort AND s.name = r.name)""")
C.add("the names kept beside landed are a part of what the Setups say, one Setup a version" if not w.one("SELECT core_one_setup()") else "the names kept beside landed (one Setup kept)", w.one("SELECT core_one_setup()") or subset == 0, subset)
finish("name_passes", C, "a kind or a tool passes to another package once the first has given it up")
