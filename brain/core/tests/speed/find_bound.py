"""What a find with words costs on the search table as the caller's own records grow, and that its plan can never read the whole table.
100,000 invented records of 1,000 accounts; three callers hold 500, 5,000 and 50,000 records. Each caller has its own words: one in all
its records, one in a tenth, one in a thousandth; every record holds "common", and one in ten is shared with "all". Pages (shared hit +
read) and milliseconds of core_find for the caller, newest 20, and of the page after it; the same for a caller who holds nothing of
its own and reaches the records shared with "all". Then the plan for the heaviest caller with the commonest word, and for that
caller: the GIN index only, no scan of the table and no walk of it in seq order. The read is the caller's matches whole, so its pages
follow the matches: this test records them and holds the plan, not a bound on pages."""
import json
from lib import *

DB = "core_find_bound"; w = World(DB); su = w.su; C = Checks(); numbers = {}
OP = bootstrap(DB, "operator@find-bound.example")
heavy = {500: w.person(1, "a"), 5000: w.person(2, "b"), 50000: w.person(3, "c")}
others = [w.person(100 + i, "other %d" % i) for i in range(1000)]
lone = w.person(5, "lone")

# SETUP ONLY: records, their owners' links and their rows of the search table, written directly as a filled table would hold them
su.execute("SET session_replication_role = replica"); su.execute("SELECT set_config('core.caller', %s, false)", (ALL,))
owners = [p for m, p in heavy.items() for _ in range(m)]
owners += [others[i % 1000] for i in range(100000 - len(owners))]
su.execute("""CREATE TEMP TABLE r AS SELECT core_new_id() AS id, o.by, o.g FROM unnest(%s::uuid[]) WITH ORDINALITY o(by, g)""", (owners,))
su.execute("UPDATE r SET g = (g * 7919) % 100000")   # the callers' records spread through the order of writing
su.execute("""INSERT INTO node (id, body, by) SELECT id, json_build_object('kind', 'Note', 'text', 'common ' ||
                CASE WHEN by = ANY (%s::uuid[]) THEN 'all' || left(md5(by::text), 6) || ' ' ||
                  CASE WHEN g %% 10 = 0 THEN 'tenth' || left(md5(by::text), 6) || ' ' ELSE '' END ||
                  CASE WHEN g %% 1000 = 0 THEN 'kth' || left(md5(by::text), 6) || ' ' ELSE '' END ELSE 'theirs ' END || 'w' || (g %% 977))::text, by FROM r ORDER BY g""", (list(heavy.values()),))
su.execute("INSERT INTO link (src, dst, kind) SELECT by, id, 3 FROM r")
su.execute("INSERT INTO link (src, dst, kind) SELECT %s, id, 2 FROM r WHERE g %% 10 = 0", (ALL,))
su.execute("SET session_replication_role = DEFAULT")
su.execute("""INSERT INTO search_doc (node, seq, keys, words) SELECT n.id, n.seq,
                ARRAY(SELECT k FROM unnest(ARRAY[n.by] || CASE WHEN r.g %% 10 = 0 THEN ARRAY[%s::uuid] ELSE '{}' END) k ORDER BY k),
                core_search_words(core_kept_terms(n.body, n.by))
              FROM node n JOIN r ON r.id = n.id ON CONFLICT (node) DO NOTHING""", (ALL,))
su.execute("INSERT INTO search_doc_fill (one, done) VALUES (true, true) ON CONFLICT (one) DO UPDATE SET done = true")
su.execute("INSERT INTO core_setting (key, value) VALUES ('find_reads_search_doc', 'true') ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value")
su.execute("VACUUM ANALYZE search_doc"); su.execute("ANALYZE")
numbers["rows"] = w.one("SELECT count(*) FROM search_doc")

def pages(sql, p):
    su.execute(sql, p).fetchall()                                       # warm
    x = su.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, p).fetchone()[0]
    x = (x if isinstance(x, list) else json.loads(x))[0]
    return x["Plan"].get("Shared Hit Blocks", 0) + x["Plan"].get("Shared Read Blocks", 0), round(x["Execution Time"], 2)
FIND = "SELECT * FROM core_find(NULL, %s, NULL, NULL, NULL, NULL, false, %s, false, 20, 2000)"
def find(p, word):
    """pages and ms of the first page and of the page after it"""
    out = []
    with As(w.app, p) as x:
        first = x.execute(FIND, (word, None)).fetchall()
        for below in (None, first[-1][1] if first else None):
            if out and below is None: out.append(None); break
            x.execute(FIND, (word, below)).fetchall()
            e = x.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + FIND, (word, below)).fetchone()[0]
            e = (e if isinstance(e, list) else json.loads(e))[0]
            out.append((e["Plan"].get("Shared Hit Blocks", 0) + e["Plan"].get("Shared Read Blocks", 0), round(e["Execution Time"], 2)))
    return out
for m, p in heavy.items():
    tag = w.one("SELECT left(md5(%s::text), 6)", (p,))
    for name in ("all", "tenth", "kth"): numbers["%s_%d" % (name, m)] = find(p, name + tag)
    numbers["common_%d" % m] = find(p, "common")
numbers["common_via_all"] = find(lone, "common")

# the plan of one window, under the settings the function holds
def plan(p, word):
    with su.transaction():
        for k in ("enable_seqscan", "enable_indexscan", "enable_indexonlyscan", "enable_tidscan"): su.execute("SET LOCAL %s = off" % k)
        return [r[0] for r in su.execute("""EXPLAIN SELECT d.seq, d.node FROM search_doc d WHERE d.keys && core_find_keys(%s, false)
                  AND d.words @> core_search_words(ARRAY[%s]) ORDER BY d.seq DESC""", (p, word)).fetchall()]
for name, p in (("heaviest_common", heavy[50000]), ("all_common", lone)):
    numbers["plan_" + name] = plan(p, "common")
    C.add("the plan for %s reads by the GIN index only, never the whole table" % name,
          any("search_doc_find" in l for l in numbers["plan_" + name])
          and not any("Seq Scan" in l or "search_doc_seq" in l or ("Index Scan" in l and "Bitmap" not in l) for l in numbers["plan_" + name]),
          numbers["plan_" + name])
finish("find_bound", C, "a page of a word in all a caller's records: %s pages at 500, %s at 50,000" % (numbers["all_500"][0][0], numbers["all_50000"][0][0]), numbers,
       "100,000 records of 1,000 accounts, rows of the search table written directly")
