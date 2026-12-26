"""core_node_links (core/sql/reading/links.sql): the node read's links from one window of the node's link index,
compared with the plain statement (server.NODE_LINKS: every link through the walls, then core_may_see_any), both read from
core/api/server.py as served: the same rows in the same order for every caller, kind filter, kind-of-the-other-side filter, limit and
cursor, over direct grants, group grants (nested), collection grants, an expired grant, a hidden node, a node never seen. Then the
cost: on a node with 3,000 links, links_limit=1 reads a small fraction of the buffers the plain statement reads."""
import ast, json, os
from lib import *
from api_text import api_text

K = {n.targets[0].id: n.value.value for n in ast.parse(api_text("request", "records")).body if isinstance(n, ast.Assign) and len(n.targets) == 1
     and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
OLD, NEW = K["NODE_LINKS"], K["NODE_LINKS_WINDOW"]

su, app = fresh_db("core_node_links"); w = World("core_node_links", su, app); C = Checks()
A = w.person(9501, "owner"); B = w.person(9502, "member"); X = w.person(9503, "outsider"); D = w.person(9504, "expired holder")
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (body,))[0][0]
G = mk(A, json.dumps({"kind": "Group"})); G2 = mk(A, json.dumps({"kind": "Group"}))
w.join(A, B, G2); w.link(A, G2, G, MEMBER)                                       # B is in G2, G2 is in G
H = mk(A, json.dumps({"kind": "Hub"})); w.link(A, G, H, SEE)                     # B sees the hub through G2 -> G
COL = mk(A, json.dumps({"kind": "Collection"})); w.link(A, G, COL, SEE)
kinds = ("Card", "Note", "Meeting")
ns = [mk(A, json.dumps({"kind": kinds[i % 3], "i": i})) for i in range(60)]
for i, n in enumerate(ns):
    if i % 4 == 0: w.link(A, G, n, SEE)                                          # B sees through the nested group
    elif i % 4 == 1: w.link(A, n, COL, IN)                                       # B sees through the collection
    elif i % 8 == 2: w.link(A, D, n, SEE, "2100-01-01T00:00:00Z")                 # D's grants; the one on ns[2] is ended below
    for k in (100 + i % 3, 103):
        w.link(A, H, n, k) if i % 2 else w.link(A, n, H, k)
w.link(A, H, H, 100)                                                              # a link to itself: listed out and in
w.link(A, D, H, SEE)
w.must(A, "UPDATE link SET until = now() + interval '1 second' WHERE src = %s AND dst = %s AND kind = 2", (D, ns[2]))
import time; time.sleep(1.2)                                                      # D's grant on ns[2] has ended

def read(sql, caller, a):
    with As(app, caller) as c: return [{k: x[k] for k in ("id", "kind", "dir")} for x in c.execute(sql, a).fetchone()[0]]   # the window also carries until, by, at, readable

pages = rows = bad = 0
for caller in (A, B, X, D):
    for nid in (H, ns[0], ns[1], COL):
        for lk in (None, 100, 103, 999):
            for ek in (None, ["Card"], ["Hub", "Note"]):
                for llim in (1, 2, 7, 1000):
                    la = (None, None, None)
                    while True:
                        a = {"n": nid, "lk": lk, "ek": ek, "la": la[0] and "x", "la_dir": la[0], "la_kind": la[1], "la_id": la[2], "llim": llim, "lend": False}
                        o, n = read(OLD, caller, a), read(NEW, caller, a); pages += 1; rows += len(o)
                        if o != n:
                            bad += 1
                            if bad <= 3: print("DIFF", caller, nid, lk, ek, llim, la, o[:3], n[:3], flush=True)
                        if len(o) < llim: break
                        la = (o[-1]["dir"], o[-1]["kind"], o[-1]["id"])
C.add("every window of every node, caller, filter, limit and cursor: the same rows in the same order as the walls' statement", bad == 0,
      "%d windows, %d rows, %d different" % (pages, rows, bad))
C.add("...and the comparison saw rows hidden from some callers (not all empty, not all equal across callers)",
      len(read(OLD, A, {"n": H, "lk": None, "ek": None, "la": None, "la_dir": None, "la_kind": None, "la_id": None, "llim": 1000, "lend": False})) >
      len(read(OLD, B, {"n": H, "lk": None, "ek": None, "la": None, "la_dir": None, "la_kind": None, "la_id": None, "llim": 1000, "lend": False})) > 0)
C.add("a node the caller may not see lists nothing", read(NEW, X, {"n": H, "lk": None, "ek": None, "la": None, "la_dir": None, "la_kind": None, "la_id": None, "llim": 1000, "lend": False}) == [])
same = diff = 0
for caller in (A, B, X, D):
    for nid in (H, ns[0], ns[1], COL):
        for ek in (None, ["Card"], ["Hub", "Note"]):
            for llim in (1, 7, 1000):
                o = w.run_owner(caller, "SELECT id, kind, dir FROM core_node_links(%s, NULL, %s, NULL, NULL, NULL, %s)", (nid, ek, llim))
                with As(app, caller) as c:
                    n = c.execute("SELECT id, kind, dir FROM core_link_list(%s, NULL, %s, NULL, NULL, NULL, %s, false)", (nid, ek, llim)).fetchall()
                same += o == n; diff += o != n
C.add("core_link_list with no kind and ended false answers core_node_links' rows in its order", diff == 0 and same > 0, "%d same, %d different" % (same, diff))
C.add("without a caller it answers no rows", w.run_owner(None, "SELECT count(*) FROM core_node_links(%s, NULL, NULL, NULL, NULL, NULL, 10)", (H,))[0][0] == 0)
C.add("neither PUBLIC nor core_app may execute it; core_app may execute core_link_list",
      w.one("SELECT has_function_privilege('public', 'core_node_links(uuid,int,text[],text,smallint,uuid,int)', 'EXECUTE')") is False
      and w.one("SELECT has_function_privilege('core_app', 'core_node_links(uuid,int,text[],text,smallint,uuid,int)', 'EXECUTE')") is False
      and w.one("SELECT has_function_privilege('core_app', 'core_link_list(uuid,int,text[],text,smallint,uuid,int,boolean)', 'EXECUTE')") is True)

# cost: a node with 3,000 links, links_limit=1, the owner (who holds a grant on every node it made)
H2 = mk(A, json.dumps({"kind": "Hub"}))
w.run(A, "SELECT count(*) FROM (SELECT core_node_new('{\"kind\":\"Card\"}') FROM generate_series(1, 3000)) s")
w.run(A, "INSERT INTO link (src, dst, kind) SELECT n.id, %s, 120 FROM node n WHERE n.body = '{\"kind\":\"Card\"}' AND n.id <> %s", (H2, H2))
w.su.execute("ANALYZE")
def hits(sql):
    a = {"n": H2, "lk": None, "ek": None, "la": None, "la_dir": None, "la_kind": None, "la_id": None, "llim": 1, "lend": False}
    with As(app, A) as c:
        plan = c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, a).fetchone()[0][0]
    return plan["Plan"].get("Shared Hit Blocks", 0) + plan["Plan"].get("Shared Read Blocks", 0), plan["Execution Time"]
(ho, to), (hn, tn) = hits(OLD), hits(NEW)
C.add("links_limit=1 on a 3,000-link node reads under a tenth of the plain statement's buffers", hn * 10 < ho, "plain statement %d buffers %.1f ms, core_node_links %d buffers %.1f ms" % (ho, to, hn, tn))
su.close(); app.close()
finish("links_of_a_record", C, "node links: core_node_links lists exactly what the walls' statement listed, in order, for every window; links_limit=1 on 3,000 links: %d -> %d buffers (%.1f -> %.1f ms)" % (ho, hn, to, tn),
       {"windows": pages, "rows": rows, "old_buffers": ho, "new_buffers": hn, "old_ms": round(to, 2), "new_ms": round(tn, 2)},
       "four callers (owner, nested-group member, outsider, holder of an ended grant); core_app through rules and walls")
