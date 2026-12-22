"""A grant written on a node with no content must not scan every `in` link (core/sql/11-cgrant.sql, cgrant_keep).
The shape that broke core/tests/13_queue.py on PostgreSQL 17: one box (a queue, a big collection) holds almost every `in` link,
link_other has statistics, and a long-lived session runs the trigger's cached plan. Every new node gets its creator's `change`
link, and the trigger asks "does this node hold content". Asked with "dst = d", the cached plan is a sequential scan of
link_other, the whole partition for each new node. Here: fill one box, ANALYZE, then in a session that uses cached (generic)
plans from its first statement (plan_cache_mode = force_generic_plan: what a session reaches by itself after five runs) write a
batch of nodes, grants on existing nodes, and take items out of the box.
Line: that work starts no sequential scan of link_other (the server's own counter), and the batch costs at most 3 times the same
batch before the box was filled. With the equality this fails on PostgreSQL 17 always (2 scans a node, 13 times slower),
and on 16 whenever link_other has statistics but is not yet vacuumed (as here); 16 escapes once it is vacuumed, 17 does not."""
import time
from lib import *

DB = "core_plan_skew"; BOX = 40000; BATCH = 1500
w = World(DB); su = w.su; C = Checks(); numbers = {}
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
F = w.person(2, "filler"); P = w.person(3, "writer")
Q = w.node(F, 200, "the box")
numbers["server"] = su.execute("SHOW server_version").fetchone()[0]

def generic(caller):
    c = w.session(caller); c.execute("SET plan_cache_mode = force_generic_plan"); return c
def batch(c, n):
    # step 12: core_app names no id; the column default mints them (the statement under test is the same bulk insert)
    t = time.time(); c.execute("INSERT INTO node (body) SELECT 'x' FROM generate_series(1, %s)", (n,)); dt = round(time.time() - t, 3)
    ids = [r[0] for r in c.execute("SELECT id::text FROM node WHERE body = 'x' ORDER BY id DESC LIMIT %s", (n,)).fetchall()]   # the caller's own, now visible
    return dt, ids
def seq(): return w.one("SELECT coalesce(sum(seq_scan), 0) FROM pg_stat_user_tables WHERE relname = 'link_other'")

c = generic(P); before, _ = batch(c, BATCH); c.close(); numbers["batch_before_s"] = before
items = []
for k in range(0, BOX, 5000):
    with As(w.su, F) as x:   # SETUP at test-chosen ids, as the owner with the caller set (step 12)
        ids = x.execute("SELECT array_agg(core_new_id()::text ORDER BY g) FROM generate_series(1, 5000) g").fetchone()[0]
        x.execute("INSERT INTO node (id, body) SELECT unnest(%s::uuid[]), 'i'", (ids,))
        x.execute("INSERT INTO link (src, dst, kind) SELECT unnest(%s::uuid[]), %s, 5", (ids, Q))
    items += ids
su.execute("ANALYZE"); time.sleep(1.5)
est = su.execute("SELECT n_distinct FROM pg_stats WHERE tablename = 'link_other' AND attname = 'dst'").fetchone()
C.add("the shape is there: %d `in` links, almost all into one box, with statistics" % BOX, est is not None and 0 < est[0] <= 5, est)
s0 = seq()
c = generic(P); after, mine = batch(c, BATCH); numbers["batch_after_s"] = after
c.execute("INSERT INTO link (src, dst, kind) SELECT %s, unnest(%s::uuid[]), 2", (F, mine[:300]))      # `see` for the filler on 300 of the new nodes (no content)
c.close()
c = generic(F); c.execute("DELETE FROM link WHERE dst = %s AND kind = 5 AND src = ANY (%s::uuid[])", (Q, items[:300])); c.close()
time.sleep(1.5); s1 = seq(); numbers["link_other_seq_scans"] = int(s1 - s0)
C.add("no sequential scan of link_other for %d new nodes, 300 grants and 300 items taken out (was 2 a node)" % BATCH, s1 - s0 == 0, int(s1 - s0))
numbers["ratio"] = round(after / max(before, 0.001), 2)
C.add("the batch of %d nodes costs at most 3 times what it cost before the box was filled" % BATCH, after <= 3 * before, "%.3f s then %.3f s" % (before, after))
C.add("cgrant equals its rebuild", w.one("SELECT core_cgrant_check()") == 0)
# step 25 (core/sql/35-db-cpu.sql): the change listener's poll reads its window through fact_tx, whatever the size of fact. Before,
# the top of the window was no index key and the poll walked fact_pkey over every fact (18 ms a call at 1,000 people, 4 a second
# per API process; load test). Here: the poll of a window with nothing new in it, [hi, hi), the case of
# every idle tick; the old plan read the whole of fact_pkey for it. Line: a few index pages, not a share of the table's pages.
nf = w.one("SELECT count(*) FROM fact"); pages = w.one("SELECT pg_relation_size('fact') / 8192"); hi = w.one("SELECT hi FROM core_stream_changes(NULL, 1)")
pl = su.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT * FROM core_stream_changes(%s, 1000)", (hi,)).fetchone()[0][0]["Plan"]
blocks = pl.get("Shared Hit Blocks", 0) + pl.get("Shared Read Blocks", 0); numbers["changes_poll_blocks"] = blocks; numbers["facts"] = nf
C.add("the listener's poll (core_stream_changes) of an empty window reads at most 20 blocks with %d facts (%d pages) in the table" % (nf, pages),
      nf > 20000 and pages > 200 and blocks <= 20, blocks)
finish("14_plan_skew", C, "a grant on a node with no content: %d sequential scans of link_other; a batch of %d nodes %.2f s before the box, %.2f s after (%.2fx)" %
       (numbers["link_other_seq_scans"], BATCH, before, after, numbers["ratio"]), numbers,
       "one box of %d items, ANALYZE, sessions on cached plans (plan_cache_mode = force_generic_plan); PostgreSQL %s" % (BOX, numbers["server"]))
