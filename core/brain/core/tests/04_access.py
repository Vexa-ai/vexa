"""Access: the owner-rights functions and the walls under them, on the core-company fixture.
1. Every caller against every node, exhaustively: core_may_see / core_may_change, a naive read through the walls, facts, closure
   rows, links and the list, each compared with an independent walk over the links done in this file (it never calls the core).
2. The model, case by case (ported from A16's rights test): member on the caller's side, in on the node's side, both ends,
   what a group's members and admins can and cannot do, A9's findings 1 and 2.
3. The functions give nothing away (ported from A9b's twelve checks)."""
import datetime
import psycopg
from lib import *
import shapes

su, app = fresh_db("core_access"); fixture("core-company", "core_access"); w = World("core_access", su, app); C = Checks()
cast = dict(su.execute("SELECT name, id::text FROM fx.cast").fetchall())
people = ["root", "admin_a", "admin_b", "outsider", "contractor"] + ["member_%d" % p for p in range(10, 22)]
NOW = datetime.datetime.now(datetime.timezone.utc)

# ---------- the independent walk: who may see and change what, from the links alone
def truth():
    links = su.execute("SELECT src::text, dst::text, kind, until FROM link").fetchall()
    up = {1: {}, 5: {}}
    for s, d, k, u in links:
        if k in up: up[k].setdefault(s, set()).add(d)
    def reach(k, n):
        seen, stack = set(), [n]
        while stack:
            for m in up[k].get(stack.pop(), ()):
                if m not in seen: seen.add(m); stack.append(m)
        return seen
    grants = [(s, d, k) for s, d, k, u in links if k in (2, 3) and (u is None or u > NOW)]
    nodes = [r[0] for r in su.execute("SELECT id::text FROM node").fetchall()]
    side = {c: {cast[c], ALL} | reach(1, cast[c]) for c in people}          # the caller, its groups, "all"
    cols = {n: {n} | reach(5, n) for n in nodes}                             # the node and every collection it is in
    see = {c: {n for n in nodes if any(s in side[c] and d in cols[n] for s, d, k in grants)} for c in people}
    chg = {c: {n for n in nodes if any(s in side[c] and d in cols[n] and k == 3 for s, d, k in grants)} for c in people}
    held = {c: {d for s, d, k in grants if s in side[c] - {ALL}} for c in people}
    # the caller's own space, what list returns: granted to the caller or its groups (not "all"), and everything in a collection
    # so granted, at any depth (A5's shape, 11-cgrant.sql)
    direct = {c: held[c] | {n for n in nodes if (cols[n] - {n}) & held[c]} for c in people}
    return links, nodes, side, cols, see, chg, direct, reach
links, nodes, side, cols, see, chg, direct, reach = truth()
factnodes = {r[0] for r in su.execute("SELECT DISTINCT node::text FROM fact").fetchall()}
# step 16 (R7): `see` reads facts written as content; the change record, reserved sources and consent need change
content_nodes = {r[0] for r in su.execute("SELECT DISTINCT node::text FROM fact WHERE source <> 'core' AND left(source, 5) <> 'core:' AND source <> 'consent'"
                                           " AND source <> 'confirm' AND source NOT IN (SELECT source FROM core_reserved_source)").fetchall()}
bad = {k: [] for k in ("may_see", "may_see_any", "may_change", "naive node", "gated read", "naive fact", "naive closure", "naive link", "list", "list by pages")}
for c in people:
    me = cast[c]
    r = w.run(me, "SELECT x::text, core_may_see(x), core_may_change(x) FROM unnest(%s::uuid[]) x", (nodes,))
    if {x for x, s, g in r if s} != see[c]: bad["may_see"].append(c)
    if {x for x, s, g in r if g} != chg[c]: bad["may_change"].append(c)
    # step 25: core_may_see_any (core/sql/35-db-cpu.sql) on every node at once, with repeats and a NULL, is core_may_see's answer
    if {x[0] for x in w.run(me, "SELECT x::text FROM unnest(core_may_see_any(%s::uuid[] || %s::uuid[] || ARRAY[NULL::uuid])) x", (nodes, nodes[:7]))} != see[c]: bad["may_see_any"].append(c)
    if {x[0] for x in w.run(me, "SELECT id::text FROM node")} != see[c]: bad["naive node"].append(c)
    if {x[0] for x in w.run(me, "SELECT id::text FROM node WHERE core_may_see(id)")} != see[c]: bad["gated read"].append(c)
    if {x[0] for x in w.run(me, "SELECT DISTINCT node::text FROM fact")} != (see[c] & content_nodes) | (chg[c] & factnodes): bad["naive fact"].append(c)
    # closure through the wall: my own memberships; the members of a group, or the contents of a collection, I hold a live grant on
    held = {d for s, d, k, u in links if k in (2, 3) and (u is None or u > NOW) and s in side[c]}
    want = {(k, n, a) for (k, n, a) in closure_stored(su) if (k == 1 and n == me) or a in held}
    if {(k, n, a) for k, n, a in w.run(me, "SELECT kind, node::text, anc::text FROM closure")} != want: bad["naive closure"].append(c)
    # links through the wall: my side's live grants; my own member, in and grant links; links between two nodes I see; member, in and grant links into a node I may change
    wantl = {(s, d, k) for s, d, k, u in links if (k in (2, 3) and s in side[c] and (u is None or u > NOW)) or (k in (1, 2, 3, 5) and s == me)
             or (s in see[c] and d in see[c]) or (k in (1, 2, 3, 5) and d in chg[c])}
    if {(s, d, k) for s, d, k in w.run(me, "SELECT src::text, dst::text, kind FROM link")} != wantl: bad["naive link"].append(c)
    top = sorted(direct[c], reverse=True)
    if [x[0] for x in w.run(me, "SELECT x::text FROM core_list(NULL, 500) x")] != top[:500]: bad["list"].append(c)
    paged, cur = [], None
    while True:
        page = [x[0] for x in w.run(me, "SELECT x::text FROM core_list(%s, 4) x", (cur,))]
        paged += page
        if len(page) < 4: break
        cur = page[-1]
    if paged != top: bad["list by pages"].append(c)
n_pairs = len(people) * len(nodes)
for k, v in bad.items():
    C.add("every caller x every node (%d pairs): %s equals the independent walk" % (n_pairs, k), not v, "differs for: %s" % v if v else "%d callers" % len(people))
C.add("the matrix is not trivial: callers see different things, and seeing is wider than changing",
      len({frozenset(v) for v in see.values()}) >= 8 and all(chg[c] <= see[c] for c in people) and any(chg[c] < see[c] for c in people),
      {c: (len(see[c]), len(chg[c])) for c in ("root", "admin_a", "member_10", "member_14", "outsider", "contractor")})
none = [w.run(None, q) for q in ("SELECT id FROM node", "SELECT node FROM fact", "SELECT node FROM closure", "SELECT src FROM link", "SELECT * FROM core_list(NULL, 500)")]
none.append(w.run(None, "SELECT x FROM unnest(core_may_see_any(%s::uuid[])) x", (nodes,)))
C.add("no caller set: every naive read, the list and core_may_see_any return nothing", none == [[], [], [], [], [], []], [len(x) for x in none])

# ---------- 2. the model, case by case
I = fid
read = lambda who, n: w.act(cast.get(who, who), shapes.SEE, (cast.get(n, n),))
naive = lambda who, n: w.act(cast.get(who, who), "SELECT id FROM node WHERE id = %s", (cast.get(n, n),))
change = lambda who, n: w.act(cast.get(who, who), "UPDATE node SET body = body || ' +', rev = rev + 1 WHERE id = %s", (cast.get(n, n),))
LINK = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)"; UNLINK = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s"
link = lambda who, s, d, k: w.act(cast.get(who, who), LINK, (cast.get(s, s), cast.get(d, d), k))
unlink = lambda who, s, d, k: w.act(cast.get(who, who), UNLINK, (cast.get(s, s), cast.get(d, d), k))
def expect(name, got, want): C.add(name, want(got) if callable(want) else got == want, got)
seen_no = lambda r: r[0] == "seen" and no_(r[1])
expect("own page: read and changed", (read("member_10", "page_10_0"), change("member_10", "page_10_0")), ("seen", "done"))
expect("member: a department member reads and changes what the department may change", (read("member_11", "dept_page_0_0"), change("member_11", "dept_page_0_0")), ("seen", "done"))
expect("member nests up on the caller's side: a department member reads what the company may see, and may not change it", (read("member_14", "handbook"), change("member_14", "handbook")), seen_no)
expect("in: a document nobody was granted is read through its folder, which the department may see; not changed", (read("member_11", "doc_0_0"), change("member_11", "doc_0_0")), seen_no)
expect("in nests up on the node's side: a sales member reads an engineering document through folder and library; not a document of support", (read("member_14", "doc_0_1"), read("member_14", "doc_2_0")), ("seen", "nothing"))
expect("the outsider reads none of it, by the function or naively", [read("outsider", n) for n in ("page_10_0", "dept_page_0_0", "handbook", "doc_0_0", "company", "member_10")] +
       [naive("outsider", n) for n in ("page_10_0", "handbook", "doc_0_0")], ["nothing"] * 9)
expect("anyone reads the public page; nobody but its maker changes it", (read("outsider", "public_page"), change("outsider", "public_page"), change("root", "public_page")), lambda r: r[0] == "seen" and no_(r[1]) and r[2] == "done")
expect("a grant with an end time in the future works; one that has ended gives nothing", (read("contractor", "handbook"), read("contractor", "dept_page_0_0")), ("seen", "nothing"))
expect("department mates see each other's person nodes (each granted it); other departments do not; nobody changes a colleague",
       (read("member_10", "member_11"), read("member_14", "member_11"), change("member_10", "member_11")), lambda r: r[:2] == ("seen", "nothing") and no_(r[2]))
expect("a person in two departments sees both", (read("member_13", "member_10"), read("member_13", "member_14")), ("seen", "seen"))
expect("a member sees their department and the company, and changes neither", (read("member_10", "dept_eng"), read("member_10", "company"), change("member_10", "dept_eng"), change("member_10", "company")),
       lambda r: r[:2] == ("seen", "seen") and no_(r[2]) and no_(r[3]))
expect("a member cannot add an outsider, remove a fellow member, or grant on the department",
       (link("member_10", "outsider", "dept_eng", MEMBER), unlink("member_10", "member_11", "dept_eng", MEMBER), link("member_10", "member_10", "dept_eng", CHANGE), link("member_10", "outsider", "dept_eng", SEE)),
       lambda r: all(no_(x) for x in r))
expect("an admin (member of the nested admins group) changes a department and sees its members; cannot change a member's person node or the admins group",
       (change("admin_a", "dept_sales"), w.run(cast["admin_a"], "SELECT count(*) FROM closure WHERE anc = %s AND kind = 1", (cast["dept_sales"],))[0][0], change("admin_a", "member_14"), change("admin_a", "admins")),
       lambda r: r[0] == "done" and r[1] == 5 and no_(r[2]) and no_(r[3]))
expect("an admin does not see a member's person node (the member granted it to the department, and admins are not in it)", read("admin_a", "member_14"), "nothing")
# THE RULE: a member or in link needs the right to change both ends
expect("member, one side only: an admin (may change the department, not the person) adds the outsider: refused", link("admin_a", "outsider", "dept_eng", MEMBER), no_)
expect("member, one side only: the outsider (may change itself, not the department) joins: refused", link("outsider", "outsider", "dept_eng", MEMBER), no_)
expect("in, one side only: may change the folder, not the page", link("member_10", "page_11_0", "folder_0", IN), no_)
expect("in, one side only: may change the page, not the folder", link("member_11", "page_11_0", "folder_0", IN), no_)
expect("both sides: accepted (the folder's owner files an own page; then takes it out)", (link("member_10", "page_10_2", "folder_0", IN), read("member_11", "page_10_2"), unlink("member_10", "page_10_2", "folder_0", IN), read("member_11", "page_10_2")),
       ("done", "seen", "done", "nothing"))
# A9 finding 1: an outsider puts someone's page in a collection of their own
w.mk(cast["outsider"], "INSERT INTO node (id, body) VALUES (%s, 'the outsider''s collection')", (I(9000),))
expect("A9 finding 1: the outsider cannot put a member's page in their own collection (as `in` or as `member`), then reads and changes nothing",
       (link("outsider", "page_10_0", I(9000), IN), link("outsider", "page_10_0", I(9000), MEMBER), read("outsider", "page_10_0"), naive("outsider", "page_10_0"), change("outsider", "page_10_0")),
       lambda r: no_(r[0]) and no_(r[1]) and r[2] == r[3] == "nothing" and no_(r[4]))
expect("...nor make a department a member of the outsider's group, nor join it", (link("outsider", "dept_eng", I(9000), MEMBER), link("outsider", "outsider", "dept_eng", MEMBER), read("outsider", "dept_page_0_0")), lambda r: no_(r[0]) and no_(r[1]) and r[2] == "nothing")
# A9 finding 2: a grant on a group does not reach its members' own nodes
w.must(cast["root"], LINK, (cast["outsider"], cast["dept_eng"], CHANGE))
expect("A9 finding 2: change ON a department reaches the department node only: not a member's person node, not a member's page, not the department's pages",
       (change("outsider", "dept_eng"), read("outsider", "member_10"), change("outsider", "member_10"), read("outsider", "page_10_0"), read("outsider", "dept_page_0_0")),
       lambda r: r[0] == "done" and r[1] == "nothing" and no_(r[2]) and r[3] == r[4] == "nothing")
expect("...and it shows the member list, by choice (seeing a group shows who is in it)", w.run(cast["outsider"], "SELECT count(*) FROM closure WHERE anc = %s AND kind = 1", (cast["dept_eng"],))[0][0], 4)
expect("...and change on a group is admin of it: the holder makes itself a member and then reads the department's pages",
       (link("outsider", "outsider", "dept_eng", MEMBER), read("outsider", "dept_page_0_0")), ("done", "seen"))
w.must(cast["outsider"], UNLINK, (cast["outsider"], cast["dept_eng"], MEMBER)); w.must(cast["root"], UNLINK, (cast["outsider"], cast["dept_eng"], CHANGE))
expect("...after both are ended the outsider reads nothing again", (read("outsider", "dept_page_0_0"), read("outsider", "dept_eng")), ("nothing", "nothing"))
# step 15 (R5): a person's identity node or a group is never filed in a collection, so a collection's grants never reach them
w.mk(cast["member_10"], "INSERT INTO node (id, body) VALUES (%s, 'a collection member 10 owns')", (I(9001),))
expect("R5 a person cannot file their own identity node in a collection", w.act(cast["member_10"], LINK, (cast["member_10"], I(9001), IN)).startswith("refused"), True)
w.mk(cast["root"], "INSERT INTO node (id, body) VALUES (%s, 'root''s collection')", (I(9002),))
expect("R5 a group (engineering) cannot be filed in a collection; reads still answer",
       (link("root", "dept_eng", I(9002), IN).startswith("refused"), read("member_10", "dept_page_0_0"), read("outsider", "dept_page_0_0")), (True, "seen", "nothing"))
# leaving and removing
expect("a member leaves alone; then no longer reads the department's pages; their own grant to the department stays until they end it",
       (unlink("member_12", "member_12", "dept_eng", MEMBER), read("member_12", "dept_page_0_0"), read("member_10", "member_12"), unlink("member_12", "dept_eng", "member_12", SEE), read("member_10", "member_12")),
       ("done", "nothing", "seen", "done", "nothing"))
expect("an admin removes a member; cannot end the removed member's own see grant to the department (A16 finding 4, as the rule stands)",
       (unlink("admin_b", "member_15", "dept_sales", MEMBER), read("member_15", "dept_page_1_0"), unlink("admin_b", "dept_sales", "member_15", SEE)), lambda r: r[0] == "done" and r[1] == "nothing" and no_(r[2]))
# the walls alone: a statement that forgets its condition
for who, sql, p in [("outsider", "UPDATE node SET body = 'pwned', rev = rev + 1 WHERE id = %s", ("page_10_0",)),
                    ("member_14", "UPDATE node SET body = 'pwned', rev = rev + 1 WHERE id = %s", ("handbook",)),
                    ("outsider", "DELETE FROM link WHERE dst = %s", ("page_10_0",)),
                    ("outsider", "UPDATE link SET until = now() WHERE dst = %s", ("dept_page_0_0",)),
                    ("member_14", "INSERT INTO fact (node, body, source) VALUES (%s, '{}', 'x')", ("handbook",)),
                    ("outsider", "INSERT INTO fact (node, body, source) VALUES (%s, '{}', 'x')", ("page_10_0",)),
                    ("outsider", "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 100)", ("outsider_page", "page_10_0")),
                    ("member_10", "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 100)", ("page_10_0", "outsider_page"))]:
    expect("walls alone, no condition in the statement: %s runs «%s»" % (who, sql[:44]), w.act(cast[who], sql, tuple(cast[x] for x in p)), no_)
C.add("...and the pages attacked are unchanged", w.one("SELECT count(*) FROM node WHERE body = 'pwned'") == 0)

# ---------- 3. the functions give nothing away
O, X = cast["outsider"], cast["page_10_0"]
def fn(name, caller, sql, want, params=None):
    try: got = w.run(caller, sql, params)
    except psycopg.Error as e: got = "refused: " + str(e).split("\n")[0]
    C.add("function: " + name, got == want, got)
fn("outsider: may_see / may_change on a private node are false", O, "SELECT core_may_see(%s), core_may_change(%s)", [(False, False)], (X, X))
fn("outsider: a node that does not exist answers the same", O, "SELECT core_may_see(%s), core_may_change(%s)", [(False, False)], (I(987654321), I(987654321)))
fn("outsider: a public page is see, not change", O, "SELECT core_may_see(%s), core_may_change(%s)", [(True, False)], (cast["public_page"],) * 2)
fn("owner: true, true", cast["member_10"], "SELECT core_may_see(%s), core_may_change(%s)", [(True, True)], (X, X))
fn("no caller: false", None, "SELECT core_may_see(%s), core_may_change(%s)", [(False, False)], (cast["public_page"],) * 2)
fn("a NULL node: false", O, "SELECT core_may_see(NULL), core_may_change(NULL)", [(False, False)])
fn("outsider: list never contains anyone else's node", O, "SELECT count(*) FROM core_list(NULL, 500) x WHERE x <> ALL(%s)", [(0,)], ([O, cast["outsider_page"], I(9000), I(9001), cast["member_10"]],))      # own node, own page, own collection, the one collection granted above, and what is in it (member 10's person node, put in it above: the list follows collections, 11-cgrant.sql)
fn("list is capped at 500 whatever is asked; a negative or NULL size is safe", cast["member_10"], "SELECT (SELECT count(*) FROM core_list(NULL, 1000000)) <= 500, (SELECT count(*) FROM core_list(NULL, -5)), (SELECT count(*) FROM core_list(NULL, NULL)) > 0", [(True, 0, True)])
for name, sql in [("call a function with a caller argument (none exists)", "SELECT core_may_see('%s'::uuid, '%s'::uuid)" % (cast["member_10"], X)),
                  ("replace a function", "CREATE OR REPLACE FUNCTION core_may_see(x uuid) RETURNS boolean LANGUAGE sql AS 'SELECT true'"),
                  ("call the owner's upkeep", "SELECT core_closure_repair()"),
                  ("read the grants partition's siblings directly", "SELECT * FROM link_member"),
                  ("switch row security off for the session and read", "SET row_security = off; SELECT * FROM node WHERE id = '%s'" % X),
                  ("switch the wall off on the table", "ALTER TABLE node DISABLE ROW LEVEL SECURITY"),
                  ("drop a wall", "DROP POLICY node_see ON node"),
                  ("become the owner, who bypasses the walls", "SET ROLE core_owner")]:
    r = w.act(O, sql); C.add("function / wall: the application role cannot " + name, r.startswith("refused"), r)
app.execute("RESET row_security")
# a temporary table named like a core table does not fool a function: the outsider plants "I am in engineering" and asks again
r = w.act(O, "CREATE TEMP TABLE closure (node uuid, kind smallint, anc uuid, paths bigint); INSERT INTO closure VALUES ('%s', 1, '%s', 1); SELECT 1 / (core_may_see('%s')::int)" % (O, cast["dept_eng"], cast["dept_page_0_0"]))
C.add("function: a temporary table named closure does not fool the check (every table is named with its schema, the search path is pinned)", "division by zero" in r, r)
app.execute("DROP TABLE IF EXISTS pg_temp.closure")
# changing the caller mid-transaction is the application's power, not a hole in the database: stated, as A9 finding 5
with app.transaction():
    app.execute("SELECT set_config('core.caller', %s, true)", (O,)); a = app.execute(shapes.SEE, (X,)).fetchall()
    app.execute("SELECT set_config('core.caller', %s, true)", (cast["member_10"],)); b = app.execute(shapes.SEE, (X,)).fetchall()
C.add("stated, not a wall: the database trusts the application for who is calling (the setting can be changed by the application role)", a == [] and len(b) == 1)
C.add("end: no node without a lasting change link; closure has 0 differences", unruly(su) == 0 and w.one("SELECT core_closure_check()") == 0)
finish("04_access", C, "access: %d callers x %d nodes agree with an independent walk on 9 kinds of read; the model's cases and the functions hold: %s" % (len(people), len(nodes), "all" if C.ok else "NOT ALL"),
       dict(pairs=n_pairs, nodes=len(nodes), callers=len(people)),
       "the core-company fixture (87 nodes, 17 people, two kinds of closure); every act by role core_app with the caller in core.caller; truth computed in the test from the link table read by the stand's superuser; no cost measured here")
