"""The change record: does every change leave a record of who and when, written by the database, that cannot be skipped or forged?
Ported from A7 on the promoted schema (uuid ids, rules and walls on; A7 had neither rules nor walls and used bigint).
A7's cost comparison (record on against off) is not ported: switching the record off is not something the core allows."""
import random, threading, time
import psycopg
from lib import *

w = World("core_record"); su = w.su; app = w.app; C = Checks()
run, one, rows, I = w.run, w.one, w.rows, fid
ref = lambda name, caller, sql, expect, params=None: C.refused(name, lambda: run(caller, sql, params), expect)
NODE = "INSERT INTO node (id, body) VALUES (%s, %s)"
w.mk(ALL, NODE, (ALL, "all")); P2, P3, P4 = w.person(2), w.person(3), w.person(4); PEOPLE = [P2, P3, P4]

# ---------- 1. node create and edits
N10 = I(10); w.mk(P2, NODE, (N10, "body v1"))
for p in (P3, P4): run(P2, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (p, N10))      # three editors
f = rows("SELECT body, source, by::text, at = (SELECT at FROM node WHERE id = %s) FROM fact WHERE node = %s AND body->>'op' = 'node.create' ORDER BY id", (N10, N10))
C.add("1 node create leaves a record with who and when", len(f) == 1 and f[0][0] == {"op": "node.create", "rev": 1} and f[0][1:] == ("core", P2, True), f[0] if f else f)
bodies = ["body v1"]; who = [P2]
for i in range(2, 8):
    b = "body v%d " % i + "x" * (i * 7); caller = PEOPLE[i % 3]
    run(caller, "UPDATE node SET body = %s, rev = %s WHERE id = %s", (b, i, N10)); bodies.append(b); who.append(caller)
ed = rows("SELECT (body->>'rev')::int, body->>'prev', by::text, at FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'node.edit' ORDER BY id", (N10,))
C.add("1 each of 6 edits leaves a record with who and when", len(ed) == 6 and [e[2] for e in ed] == who[1:] and all(e[3] is not None for e in ed), [(e[0], e[2][-4:]) for e in ed])
hist = {e[0] - 1: e[1] for e in ed}; hist[7] = one("SELECT body FROM node WHERE id = %s", (N10,))
C.add("4 every previous body is rebuilt from the facts (7 revisions)", [hist.get(k) for k in range(1, 8)] == bodies, "stored: the whole previous body on each edit")
writers = {r[0]: r[1] for r in rows("SELECT (body->>'rev')::int, by::text FROM fact WHERE node = %s AND source = 'core' AND body ? 'rev'", (N10,))}
C.add("4 who wrote each revision is in the facts", [writers.get(k) for k in range(1, 8)] == who)

# ---------- 2. a removed link is still provable.  A page of P3's, a page of P4's; P3 lets P4 change A, so P4 can remove what P3 added
A, B, ADDER, REMOVER = I(7000001), I(8000002), P3, P4
w.mk(P3, NODE, (A, "page A")); w.mk(P4, NODE, (B, "page B")); run(P3, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (P4, A))
run(P4, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (P3, B))      # P3 may see B: a plain link needs sight of its target
run(ADDER, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 100)", (A, B)); time.sleep(0.05)
run(REMOVER, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 100", (A, B))
ev = rows("SELECT op, by::text, at FROM link_events WHERE src = %s AND dst = %s AND kind = 100 ORDER BY lid", (A, B))
C.add("2 the link row is gone", one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 100", (A, B)) == 0)
C.add("2 the facts show it existed, who added it, who removed it, and when",
      [e[:2] for e in ev] == [("link.add", ADDER), ("link.remove", REMOVER)] and ev[0][2] < ev[1][2], [(e[0], e[1][-4:], str(e[2])) for e in ev])

# ---------- 5. a reader who sees one end learns nothing that identifies the other end
def halves(seen, kind): return rows("SELECT body, by::text FROM fact WHERE node = %s AND source = 'core' AND (body->>'kind')::int = %s", (seen, kind))
ha, hb = halves(A, 100), halves(B, 100)
C.add("5 the record halves on one end do not name the other end (both directions)",
      len(ha) == 2 and len(hb) == 2 and not any(B in str(h[0]) for h in ha) and not any(A in str(h[0]) for h in hb), "2 halves on each end")
C.add("5 what a half does show: action, kind, side, pair number", all(set(h[0]) <= {"op", "lid", "kind", "side", "until"} for h in ha + hb), ha[-1][0])
C.add("5 no fact on either page names the other page anywhere", not rows("SELECT 1 FROM fact WHERE (node = %s AND body::text LIKE %s) OR (node = %s AND body::text LIKE %s)", (A, "%" + B + "%", B, "%" + A + "%")))
seen_by_p4_only = [r for r in run(P4, "SELECT body FROM fact WHERE node = %s AND source = 'core'", (B,))]
C.add("5 through the walls: a caller who sees an end reads its halves; one who does not, reads none", len(seen_by_p4_only) >= 3 and run(P2, "SELECT body FROM fact WHERE node = %s", (B,)) == [])

# ---------- 3. cannot be skipped, forged, changed
FORGE = "INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)"
ref("3 forge a core record by hand", P2, FORGE, "written by the core only", (N10, '{"op": "link.remove", "lid": 1, "kind": 2, "side": "src"}', "core"))
ref("3 forge with a core: source", P2, FORGE, "written by the core only", (N10, "{}", "core:x"))
def owner_forges():
    with su.transaction():
        su.execute("SELECT set_config('core.caller', %s, true)", (P2,)); su.execute(FORGE, (N10, "{}", "core"))
C.refused("3 forge as the stand's superuser by hand", owner_forges, "written by the core only")
C.add("3 positive: an ordinary fact is accepted", run(P2, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"t\": 1}', 'meeting:42') RETURNING by::text, source", (N10,)) == [(P2, "meeting:42")])
ref("3 change a record", P2, "UPDATE fact SET body = '{}' WHERE node = %s", "permission denied", (N10,))
ref("3 delete a record", P2, "DELETE FROM fact WHERE node = %s", "permission denied", (N10,))
ref("3 truncate the facts", P2, "TRUNCATE fact", "permission denied")
C.refused("3 change a record as the owner", lambda: su.execute("UPDATE fact SET body = '{}' WHERE node = %s", (N10,)), "append-only")
C.refused("3 become the recording role", lambda: app.execute("SET ROLE core_rec"), "permission denied")
C.refused("3 log in as the recording role", lambda: connect(w.db, "core_rec", "spike"), None)
C.refused("3 switch the record trigger off", lambda: app.execute("ALTER TABLE link DISABLE TRIGGER link_rec"), "must be owner")
C.refused("3 switch triggers off for the session", lambda: app.execute("SET session_replication_role = replica"), "permission denied")
C.refused("3 replace the record function", lambda: app.execute("CREATE OR REPLACE FUNCTION link_rec() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NULL; END'"), None)
C.refused("3 reset the pair counter", lambda: app.execute("SELECT setval('link_rec_seq', 1)"), "permission denied")
C.refused("3 read the replay views (they are the owner's)", lambda: app.execute("SELECT * FROM link_events LIMIT 1"), "permission denied")
ref("3 a link delete with no caller", None, "DELETE FROM link WHERE src = %s AND dst = %s", "no caller set", (P2, N10))
ref("3 a link with by supplied", P2, "INSERT INTO link (src, dst, kind, by) VALUES (%s, %s, 2, %s)", "permission denied", (P2, N10, P3))
before = one("SELECT count(*) FROM fact WHERE source = 'core'")
run(P3, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2), (%s, %s, 2), (%s, %s, 2)", (P2, N10, P3, N10, P4, N10))
run(one("SELECT holder::text FROM core_creator WHERE node = %s", (N10,)), "DELETE FROM link WHERE dst = %s AND kind = 2", (N10,))   # S6: ending others' grants is the creator's
C.add("3 multi-row statements: 3 adds + 3 removes leave 12 half-records", one("SELECT count(*) FROM fact WHERE source = 'core'") - before == 12)
C.add("replay == link so far", one("SELECT count(*) FROM link_replay_diff") == 0)

# ---------- 6. 2,000 random link changes by the application role, then replay.  300 nodes, each created by one of three people;
# every one of the three is then given change on all of them, so that any of them may write any link between them.
NODES = [I(n) for n in range(1000, 1300)]; KINDS = [MEMBER, SEE, CHANGE, IN, 100]
for i, n in enumerate(NODES): w.mk(PEOPLE[i % 3], NODE, (n, "n"))
for i, n in enumerate(NODES):
    run(PEOPLE[i % 3], "INSERT INTO link (src, dst, kind) SELECT p, %s, 3 FROM unnest(%s::uuid[]) p WHERE p <> %s", (n, PEOPLE, PEOPLE[i % 3]))
rnd = random.Random(20261120); live = {}; cnt = dict(add=0, remove=0, until=0); refused = {"n": 0}
base = {k: one("SELECT count(*) FROM link_events WHERE op = %s", ("link." + k,)) for k in cnt}
def one_op(r, conn, live, cnt, lo=None):
    caller = r.choice(PEOPLE); x = r.random()
    try:
        if live and x < 0.35:
            k = r.choice(sorted(live)); n = run(caller, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s", (k[0], k[2], k[1]), c=conn)
            live.pop(k); cnt["remove"] += n
        elif live and x < 0.45:
            ks = [k for k in sorted(live) if k[1] in (2, 3)]
            if not ks: return
            k = r.choice(ks); u = None if r.random() < 0.3 else "2027-01-01T00:00:00+00"
            old = live[k]
            n = run(caller, "UPDATE link SET until = %s WHERE src = %s AND dst = %s AND kind = %s", (u, k[0], k[2], k[1]), c=conn)
            live[k] = u; cnt["until"] += n if old != u else 0
        else:
            nodes = lo or NODES
            k = (r.choice(nodes), r.choice(KINDS), r.choice(nodes))
            if k in live: return
            u = "2027-06-01T00:00:00+00" if k[1] in (2, 3) and r.random() < 0.2 else None
            n = run(caller, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, %s)", (k[0], k[2], k[1], u), c=conn)
            live[k] = u; cnt["add"] += n
    except (psycopg.errors.UniqueViolation, psycopg.errors.CheckViolation, psycopg.errors.InsufficientPrivilege):
        refused["n"] += 1   # + step 15's rule refusals (R5, R6)           # a duplicate (concurrent writers) or a cycle: nothing changed, nothing to record
t0 = time.time(); done = 0
while done < 2000:
    b4 = sum(cnt.values()); one_op(rnd, app, live, cnt); done += 1 if sum(cnt.values()) > b4 else 0
rand_s = time.time() - t0
t0 = time.time(); d6 = one("SELECT count(*) FROM link_replay_diff"); replay_s = time.time() - t0
got = {k: one("SELECT count(*) FROM link_events WHERE op = %s", ("link." + k,)) - base[k] for k in cnt}
C.add("6 2,000 random link changes: replaying the facts gives the link table exactly", d6 == 0,
      "%d differences; %d links now; adds %d, removes %d, end-time changes %d; %d attempts refused (cycles)" % (d6, one("SELECT count(*) FROM link"), cnt["add"], cnt["remove"], cnt["until"], refused["n"]))
C.add("1 every change has its record (counts match)", got == cnt, "records %s, changes %s" % (got, cnt))
for k, nm in ((MEMBER, "member"), (IN, "in")):
    C.add("6 %s links are in the run and in the replay" % nm, one("SELECT count(*) FROM link WHERE kind = %s", (k,)) > 20 and
          one("SELECT count(*) FROM link_replayed WHERE kind = %s", (k,)) == one("SELECT count(*) FROM link WHERE kind = %s", (k,)), one("SELECT count(*) FROM link WHERE kind = %s", (k,)))
C.add("6 the replay is not trivially empty", one("SELECT count(*) FROM link_replayed") == one("SELECT count(*) FROM link") > 500)
C.add("1 every node has its create record", one("SELECT count(*) FROM node n WHERE NOT EXISTS (SELECT 1 FROM fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.create')") == 0)
C.add("1 every node's creator link is in the record (the database wrote it, the record still has it)",
      one("""SELECT count(*) FROM node n JOIN fact f ON f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.create'
             WHERE NOT EXISTS (SELECT 1 FROM link_events e WHERE e.dst = n.id AND e.kind = 3 AND e.op = 'link.add' AND e.by = f.by AND e.src = f.by)""") == 0)
def writer(seed):
    c = app_conn(w.db); r = random.Random(seed); mine = {}; cn = dict(add=0, remove=0, until=0)
    for _ in range(500): one_op(r, c, mine, cn, lo=NODES[:25])
    c.close()
ts = [threading.Thread(target=writer, args=(s,)) for s in (11, 12, 13, 14)]
[t.start() for t in ts]; [t.join() for t in ts]
d6c = one("SELECT count(*) FROM link_replay_diff")
C.add("6 after 4 concurrent writers (4 x 500 attempts on 25 nodes): replay == link", d6c == 0, "%d differences, %d links" % (d6c, one("SELECT count(*) FROM link")))

# ---------- numbers: bytes per change, and the replay at size
def grow(fn, n):
    su.execute("VACUUM fact"); b = one("SELECT pg_total_relation_size('fact')"); fn(n)
    return round((one("SELECT pg_total_relation_size('fact')") - b) / n)
BODY = "lorem ipsum dolor sit amet " * 8      # 216 characters
# Fixture loads go in statements of at most 5,000 rows: one 20,000-row statement sat at 17-20 s of core_app's 30 s
# cap on a loaded host and failed the check by timing. This changes how the fixture is loaded, not what is checked: the same rows,
# the same counts, the same byte figures (growth divided by rows). The "bulk insert reaches the cap" limit stays in the register.
B = 5000
def chunks(xs): return [xs[i:i + B] for i in range(0, len(xs), B)]
big = [I(2000000 + g) for g in range(1, 20001)]
for c in chunks(big): w.mk(P2, "INSERT INTO node (id, body) SELECT x, %s FROM unnest(%s::uuid[]) x", (BODY, c))
def many_links(n):
    for c in chunks(big[1:n + 1]): run(P2, "INSERT INTO link (src, dst, kind) SELECT x, %s, 100 FROM unnest(%s::uuid[]) x", (big[0], c))
def many_edits(n):
    for i in range(n // 1000): run(P2, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = ANY(%s)", (BODY + str(i), big[:1000]))
def many_nodes(n):
    for c in chunks([I(3000000 + g) for g in range(n)]): w.mk(P2, "INSERT INTO node (id, body) SELECT x, %s FROM unnest(%s::uuid[]) x", (BODY, c))
numbers = dict(bytes_per_link_change=grow(many_links, 19999), bytes_per_node_edit_216_char_body=grow(many_edits, 20000), bytes_per_node_create=grow(many_nodes, 20000),
               random_run=dict(changes=cnt, seconds=round(rand_s, 1)), replay_seconds_after_2000=round(replay_s, 3),
               spike_numbers="A7 (bigint ids): 419 bytes per link change, 401 per edit of a 216-character body, 519 per node created")
t0 = time.time(); dbig = one("SELECT count(*) FROM link_replay_diff"); numbers["replay_seconds_big"] = round(time.time() - t0, 2)
numbers["links_at_big_replay"] = one("SELECT count(*) FROM link")
C.add("replay == link after the bulk writes too", dbig == 0, "%d links, %.2f s" % (numbers["links_at_big_replay"], numbers["replay_seconds_big"]))
C.add("end: no node without a lasting change link; closure has 0 differences", unruly(su) == 0 and one("SELECT core_closure_check()") == 0)
finish("03_record", C, "record: %s; replay of the facts == links after 2,000 random + concurrent changes: %d differences; %d bytes per link change, %d per edit of a 216-character body, %d per node created" %
       ("every change recorded, none skipped or forged" if C.ok else "A CHECK FAILED", d6 + d6c, numbers["bytes_per_link_change"], numbers["bytes_per_node_edit_216_char_body"], numbers["bytes_per_node_create"]),
       numbers, "every tested write is plain SQL by role core_app with the caller in core.caller; comparisons by the stand's superuser; 300 nodes and 5 link kinds "
       "(member, see, change, in, plain) in the random run, three callers who each may change every node; rules and walls on (A7 had neither); "
       "bytes = growth of the fact table with its indexes over about 20,000 changes in bulk statements, after VACUUM; uuid ids; synchronous_commit off")
