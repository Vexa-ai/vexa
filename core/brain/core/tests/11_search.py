"""Search: core_search(q, lim) returns exactly what an independent check computes without the index, and nothing it should not.
On the core-company fixture plus a caller in 200 groups (each group holding pages) and a collection reached only by being shared:
1. For every caller (the company's 17 people, the 200-group caller, "all") and a set of queries (common, rare, absent, two words,
   punctuation and case): the ids equal the independent answer: the newest nodes (by seq, the order a node was first written) the caller may see (a walk over the links done in
   this file, `in` walked here, end times honoured) whose words include every word of the query. At lim 500 and at lim 5.
2. A stale index row never leaks: a planted row for a node the caller may not see, a grant removed with its rows left behind
   (triggers off), a grant whose end time passed. 3. The function gives nothing away (no caller, NULL, lim 0 or huge, direct reads)."""
import datetime, re
import psycopg
from lib import *

su, app = fresh_db("core_search"); fixture("core-company", "core_search"); w = World("core_search", su, app); C = Checks(); I = fid
cast = dict(su.execute("SELECT name, id::text FROM fx.cast").fetchall()); ROOT = cast["root"]
people = ["root", "admin_a", "admin_b", "outsider", "contractor"] + ["member_%d" % p for p in range(10, 22)]
callers = {c: cast[c] for c in people}
numbers = {}

# a caller in 200 groups: root makes 200 groups (each sees itself), the caller joins each, each group gets 2 pages it may see,
# one of them with the word "zzmany"; half the groups are nested in a parent group the caller is not directly in
big = w.person(6000, "the 200-group caller")
groups = [w.node(ROOT, 6100 + g, "team many %d" % g) for g in range(200)]
parents = [w.node(ROOT, 6400 + g, "team parent %d" % g) for g in range(10)]
for g, gid in enumerate(groups):
    w.link(ROOT, gid, gid, SEE)
    if g % 2: w.link(ROOT, gid, parents[g % 10], MEMBER)
    w.join(ROOT, big, gid)
for g, gid in enumerate(groups):
    for j in range(2):
        pg = w.node(ROOT, 6500 + g * 2 + j, "page %d of group %d%s" % (j, g, ", zzmany" if j == 0 else ""))
        w.link(ROOT, (parents[g % 10] if g % 4 == 3 else gid), pg, SEE)       # some granted to the parent: reached through nesting on the caller's side
# a collection shared with the 200-group caller only: 30 documents nobody was granted directly, one nested folder inside
box = w.node(ROOT, 7000, "a shared box"); sub = w.node(ROOT, 7001, "a folder inside the box")
w.link(ROOT, sub, box, IN)
for d in range(30):
    doc = w.node(ROOT, 7100 + d, "boxed document %d zzboxed%s" % (d, " zzmany" if d % 3 == 0 else ""))
    w.link(ROOT, doc, sub if d % 2 else box, IN)
w.link(ROOT, big, box, SEE)
callers["many_200"] = big; callers["all"] = ALL
NOW = datetime.datetime.now(datetime.timezone.utc)
C.add("the 200-group caller is in 205 groups (200 by joining, 5 parents by nesting)", w.one("SELECT count(*) FROM closure WHERE node = %s AND kind = 1", (big,)) == 205)

def terms(b): return [t for t in dict.fromkeys(re.split(r"[^0-9a-z_]+", (b or "").lower())) if t and len(t) <= 100]
def truth(caller):
    """the ids the caller may see, from the links alone (no closure, no index), with their bodies' words"""
    links = su.execute("SELECT src::text, dst::text, kind, until FROM link").fetchall()
    up = {1: {}, 5: {}}
    for s, d, k, u in links:
        if k in up: up[k].setdefault(s, set()).add(d)
    def reach(k, n):
        seen, st = set(), [n]
        while st:
            for m in up[k].get(st.pop(), ()):
                if m not in seen: seen.add(m); st.append(m)
        return seen
    side = {caller, ALL} | reach(1, caller)
    live = {d for s, d, k, u in links if k in (2, 3) and (u is None or u > NOW) and s in side}
    body = dict(su.execute("SELECT id::text, body FROM node").fetchall())
    vis = [n for n in body if ({n} | reach(5, n)) & live]
    return {n: set(terms(body[n])) for n in vis}

SEQ = dict(su.execute("SELECT id::text, seq FROM node").fetchall())     # newest first is by seq (step 36), not by id
QUERIES = ["page", "document", "zzmany", "zzboxed", "department", "the", "member 10", "Page, OF", "folder department", "nosuchword", "zzmany page", "boxed zzmany"]
wrong = []; rows = 0; per = {}
for name, me in callers.items():
    t = truth(me)
    for q in QUERIES:
        qt = terms(q); want = sorted((n for n, ws in t.items() if all(x in ws for x in qt)), key=SEQ.get, reverse=True)
        for lim in (500, 5):
            got = [x[0] for x in w.run(me, "SELECT x::text FROM core_search(%s, %s) x", (q, lim))]
            rows += len(got); per[(name, q, lim)] = len(got)
            if got != want[:lim]: wrong.append((name, q, lim, len(got), len(want)))
C.add("every caller (17 people, the 200-group caller, «all») x %d queries x lim 500 and 5: core_search equals the independent answer, in order" % len(QUERIES),
      not wrong, "%d calls, %d rows; wrong: %s" % (len(callers) * len(QUERIES) * 2, rows, wrong[:4]))
C.add("...the 200-group caller finds pages through 200 groups and through nesting, and documents through the shared box at two levels",
      per[("many_200", "zzmany", 500)] == 210 and per[("many_200", "zzboxed", 500)] == 30,
      "zzmany %d (want 200 group pages + 10 boxed), zzboxed %d" % (per[("many_200", "zzmany", 500)], per[("many_200", "zzboxed", 500)]))
C.add("...a caller who does not hold the box finds none of it, and members find their folders' documents", per[("member_14", "zzboxed", 500)] == 0 and per[("member_10", "document", 500)] == 2,
      "member_14 zzboxed %d; member_10 document %d" % (per[("member_14", "zzboxed", 500)], per[("member_10", "document", 500)]))

# ---------- 2. stale rows never leak
O = cast["outsider"]; X = cast["page_10_0"]
su.execute("INSERT INTO search_idx (key, term, seq, node) SELECT v.k::uuid, v.t, n.seq, n.id FROM node n, (VALUES (%s, 'zzleak'), (%s, 'zzleak'), (%s, 'page')) v(k, t) WHERE n.id = %s",
           (O, ALL, O, X))                                                   # each entry carries its node's seq (step 36)
C.add("planted rows (under the outsider's own key and under «all») for a page the outsider may not see: not returned",
      w.run(O, "SELECT count(*) FROM core_search('zzleak', 500)")[0][0] == 0 and X not in [x[0] for x in w.run(O, "SELECT x::text FROM core_search('page', 500) x")])
su.execute("DELETE FROM search_idx WHERE term = 'zzleak' OR (key = %s AND node = %s)", (O, X))
su.execute("ALTER TABLE link DISABLE TRIGGER link_search_d")
pg = cast["page_11_0"]; w.must(cast["member_11"], "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (O, pg))
seen_before = pg in [x[0] for x in w.run(O, "SELECT x::text FROM core_search('page', 500) x")]
w.must(cast["member_11"], "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (O, pg))
su.execute("ALTER TABLE link ENABLE TRIGGER link_search_d")
stale = w.one("SELECT count(*) FROM search_idx WHERE key = %s AND node = %s", (O, pg))
C.add("a grant removed while its index rows stay (trigger off): the rows are there, the page is not returned; the check sees it and the repair removes them",
      seen_before and stale > 0 and pg not in [x[0] for x in w.run(O, "SELECT x::text FROM core_search('page', 500) x")] and w.one("SELECT core_search_check()") == stale
      and w.one("SELECT core_search_repair()") == stale, "%d stale rows" % stale)
w.must(cast["member_11"], "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 second')", (O, pg))
import time; time.sleep(1.2)
C.add("a grant whose end time has passed: its rows stay (nothing is written when time passes) and the page is not returned",
      w.one("SELECT count(*) FROM search_idx WHERE key = %s AND node = %s", (O, pg)) > 0 and pg not in [x[0] for x in w.run(O, "SELECT x::text FROM core_search('page', 500) x")])
C.add("contractor: the engineering page whose grant ended in 2000 is not found; the handbook (until 2099) is",
      w.run(cast["contractor"], "SELECT count(*) FROM core_search('handbook', 50)")[0][0] == 1 and
      not set(x[0] for x in w.run(cast["contractor"], "SELECT x::text FROM core_search('department', 500) x")))

# ---------- 3. nothing given away
def fn(name, caller, sql, want, params=None):
    try: got = w.run(caller, sql, params)
    except psycopg.Error as e: got = "refused: " + str(e).split("\n")[0]
    C.add("function: " + name, got == want, got)
fn("no caller: no rows", None, "SELECT count(*) FROM core_search('page', 50)", [(0,)])
fn("NULL query, empty query, punctuation only: no rows", cast["member_10"], "SELECT (SELECT count(*) FROM core_search(NULL, 50)), (SELECT count(*) FROM core_search('', 50)), (SELECT count(*) FROM core_search(' ,.;', 50))", [(0, 0, 0)])
fn("lim 0 or negative: no rows; NULL: 20; a huge lim is capped at 500", big,
   "SELECT (SELECT count(*) FROM core_search('page', 0)), (SELECT count(*) FROM core_search('page', -3)), (SELECT count(*) FROM core_search('page', NULL)), (SELECT count(*) FROM core_search('page', 100000)) <= 500", [(0, 0, 20, True)])
fn("it returns ids only (one uuid column)", cast["member_10"], "SELECT pg_typeof(x)::text FROM core_search('page', 1) x", [("uuid",)])
src = w.one("SELECT prosrc FROM pg_proc WHERE proname = 'core_search'")
fsrc = w.one("SELECT prosrc FROM pg_proc WHERE proname = 'core_find'")
C.add("it takes no caller id: it answers core_find (which reads core.caller and ends with core_access), and is the only search the application may call",
      "public.core_find(" in src and "current_setting('core.caller'" in fsrc and "public.core_access(" in fsrc and
      w.one("SELECT has_function_privilege('core_app', 'core_search(text, int)', 'execute')") and not w.one("SELECT has_table_privilege('core_app', 'search_idx', 'select')"))
C.refused("the application role cannot read the index directly", lambda: w.run(big, "SELECT count(*) FROM search_idx"), "permission denied")
C.add("end: the index equals its rebuild", w.one("SELECT core_search_check()") == 0 and w.one("SELECT core_cgrant_check()") == 0)
numbers["calls"] = len(callers) * len(QUERIES) * 2; numbers["rows_returned"] = rows; numbers["search_idx_rows"] = w.one("SELECT count(*) FROM search_idx")
finish("11_search", C, "search: %d calls by %d callers (one in 205 groups, one reaching 30 documents through a shared box) equal the independent answer; stale rows never leak"
       % (numbers["calls"], len(callers)), numbers,
       "core-company plus a caller in 200 joined + 10 nested groups with 400 pages and a box of 30 documents at two levels; independent answer = a walk over the links in this test "
       "(no closure, no index, end times honoured) and the same word split as core_terms; role core_app; stale rows planted by the stand's superuser")
