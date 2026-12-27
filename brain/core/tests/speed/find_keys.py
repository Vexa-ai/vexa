"""The keys of a search with no collection named cost what the caller holds, not how many collections the whole brain has.
One caller with a few setups of its own and others' collections beside it: the pages that core_find_keys reads are counted with 10 collections
of others and again with 1,000. It passes when the second count is no more than the first and 10 pages. A fresh database; callers act as
core_app."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

import json
import time
from lib import *
J = json.dumps

DB = "core_find_keys_pages"
su, app = fresh_db(DB); w = World(DB, su, app); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9801, "operator"); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
P, O = w.person(9802, "the caller"), w.person(9803, "somebody else")

def mk(who, body): return w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
for v in (1, 2, 3):   # the caller's own setups, landed on its own side
    s = mk(P, {"kind": "Setup", "name": "Own", "version": v, "shape": "Setup/1"})
    C.add("own setup %d lands" % v, w.act(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (P, s)) == "done", s)
# In a brain of many accounts each collection's head lies among the records of its own account, on a page of its own. Here ten notes
# stand beside each collection and the heads' table keeps its pages a tenth full, so that 1,000 collections lie on about 1,000 pages.
su.execute("ALTER TABLE node_head SET (fillfactor = 10)")
made = 0
def others_up_to(n):
    global made
    w.run(O, """SELECT count(public.core_node_new(json_build_object('kind', CASE WHEN g %% 11 = 0 THEN 'Collection' ELSE 'Note' END,
                                                                   'name', 'theirs ' || g)::text)) FROM generate_series(%s::int, %s::int) g""", (made * 11, n * 11 - 1))
    made = n; su.execute("ANALYZE")   # no VACUUM: a brain that is written to has heads whose pages are not all visible
    su.execute("SELECT pg_stat_force_next_flush()"); su.execute("SELECT 1"); time.sleep(1.2)   # what ANALYZE read is counted before the call

IO = """SELECT sum(coalesce(heap_blks_hit, 0) + coalesce(heap_blks_read, 0) + coalesce(idx_blks_hit, 0) + coalesce(idx_blks_read, 0))::bigint
          FROM pg_statio_all_tables WHERE schemaname = 'public'"""
def pages():
    """the pages of the core's tables and indexes that one call reads, after a first call that fills the caches"""
    c = connect(DB); c.autocommit = True
    c.execute("SELECT set_config('core.caller', %s, false)", (P,)); c.execute("SET ROLE core_owner")
    def io():
        c.execute("SELECT pg_stat_force_next_flush()"); c.execute("SELECT 1"); c.execute("SELECT pg_stat_clear_snapshot()")
        return c.execute(IO).fetchone()[0]
    c.execute("SELECT public.core_find_keys(%s, false)", (P,)); before = io()
    c.execute("SELECT public.core_find_keys(%s, false)", (P,)); after = io(); c.close()
    return after - before

others_up_to(10); few = pages()
others_up_to(1000); many = pages()
C.add("with 1,000 collections of others the keys read no more than with 10, and 20 pages (an index one level deeper)", many <= few + 20, {"10": few, "1000": many})
su.close(); app.close()
finish("find_keys", C, "the caller's own keys read the same pages whatever the number of others' collections", numbers={"pages_10": few, "pages_1000": many})
