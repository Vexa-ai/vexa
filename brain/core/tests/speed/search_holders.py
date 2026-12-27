"""The search table a find reads stays about the size of the records it serves, however many hold each record.
Axis: holders of each record, 2 then 20, on 500 records of about 1.2 KB. Measured: the bytes of the search table and its indexes over the
bytes of the bodies, and the pages one body edit reads and writes. The table is search_doc where the core has it, else search_idx.
A first round under one holder is not counted: it pays for the indexes' first pages.
Line: at 20 holders the ratio is at most 5 (the old index: over 600), and at most 1.5 times the ratio at 2 holders.
At this small size a GIN entry costs more than it does at 100,000 records; search_same.py gives the size there."""
import time
from lib import *

DB = "core_search_holders"; N = 500
w = World(DB); su = w.su; C = Checks(); numbers = {}
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
NEW = w.one("SELECT to_regclass('search_doc') IS NOT NULL")
TABLE = "search_doc" if NEW else "search_idx"
O = w.person(1, "owner"); holders = [w.person(10 + i, "holder") for i in range(19)]
su.execute("SET stats_fetch_consistency = none")

def size():
    if NEW: su.execute("SELECT gin_clean_pending_list('search_doc_find'::regclass)")
    return w.one("SELECT pg_total_relation_size(%s::regclass)", (TABLE,))
def blocks():
    su.execute("SELECT pg_stat_force_next_flush()")
    return w.one("SELECT blks_hit + blks_read FROM pg_stat_database WHERE datname = current_database()")

def round_of(k, tag):
    """N new records of about 1.2 KB under k holders (the owner and k - 1 others): the bytes they add, and one edit's pages"""
    s0, b0 = size(), w.one("SELECT coalesce(sum(octet_length(body)), 0) FROM node")
    with As(su, O) as x:
        x.execute("""INSERT INTO node (body) SELECT json_build_object('kind', 'Note', 'tag', %s::text, 'text',
                       (SELECT string_agg('word' || ((g * 31 + i * 17) %% 5000), ' ') FROM generate_series(1, 120) i))::text
                     FROM generate_series(1, %s) g""", (tag, N))
        ids = [r[0] for r in x.execute("SELECT id FROM node WHERE body LIKE %s", ('%"' + tag + '"%',)).fetchall()]
        x.execute("INSERT INTO link (src, dst, kind) SELECT h, d, 2 FROM unnest(%s::uuid[]) h, unnest(%s::uuid[]) d",
                  (holders[:k - 1], ids))
    su.execute("ANALYZE")
    ratio = round((size() - s0) / (w.one("SELECT sum(octet_length(body)) FROM node") - b0), 2)
    p0 = blocks()
    with As(su, O) as x: x.execute("UPDATE node SET body = body || ' edited', rev = rev + 1 WHERE id = %s", (ids[0],))
    return ratio, blocks() - p0

round_of(1, "warm")   # a first round, not counted: the indexes' first pages
for k in (2, 20):
    numbers["ratio_%d" % k], numbers["edit_pages_%d" % k] = round_of(k, "holders%d" % k)
numbers["table"] = TABLE
C.add("at 20 holders the search table is at most 5 times the bodies it serves (%s)" % TABLE, numbers["ratio_20"] <= 5, numbers["ratio_20"])
C.add("from 2 to 20 holders the ratio grows at most 1.5 times", numbers["ratio_20"] <= 1.5 * numbers["ratio_2"],
      "%s then %s" % (numbers["ratio_2"], numbers["ratio_20"]))
if NEW: C.add("the search table equals its rebuild", w.one("SELECT core_search_doc_check()") == 0)
finish("search_holders", C, "%s over the bodies: %.2f at 2 holders, %.2f at 20; one edit %d then %d pages" %
       (TABLE, numbers["ratio_2"], numbers["ratio_20"], numbers["edit_pages_2"], numbers["edit_pages_20"]), numbers,
       "%d records of about 1.2 KB a round" % N)
