"""A find with words costs one caller the same however many other accounts are in the brain.
One caller holds 300 records; beside it 10, then 1,000 other accounts of 20 records each. Half of everybody's records hold the word
"half"; three of the caller's hold "rare". Pages (shared hit + read) of core_find for the caller, newest 20, both words and a page
further, by the old index and, where the core has it, by the search table (find_reads_search_doc). Then 16 and 64 callers at once
at 1,000 accounts: milliseconds a find. Passes when no find of the path the core reads reads more than 1.5 x its pages + 10 at 1,000."""
import json, threading, time
from lib import *

DB = "core_find_others"; w = World(DB); su = w.su; C = Checks(); numbers = {}
OP = bootstrap(DB, "operator@find-others.example")
me = w.person(1, "me")
HAS_DOC = w.one("SELECT to_regprocedure('core_find_doc_on()') IS NOT NULL")
made = [0]

def add(owners, each, tag):
    """SETUP ONLY: `each` records for every owner, held by their owner, written with the triggers off; then both indexes made again"""
    su.execute("SET session_replication_role = replica"); su.execute("SELECT set_config('core.caller', %s, false)", (ALL,))
    su.execute("""INSERT INTO node (id, body, by) SELECT core_new_id(), json_build_object('kind', 'Note', 'text',
                    CASE WHEN g %% 2 = 0 THEN 'half ' ELSE '' END || CASE WHEN g < 3 THEN 'rare ' ELSE '' END || %s || ' ' ||
                    (SELECT string_agg('word' || floor(exp(random() * ln(3000)))::int, ' ') FROM generate_series(1, 40) WHERE g > 0))::text, o
                  FROM unnest(%s::uuid[]) o, generate_series(%s, %s + %s - 1) g""", (tag, owners, made[0], made[0], each))
    made[0] += each
    su.execute("INSERT INTO link (src, dst, kind) SELECT n.by, n.id, 3 FROM node n WHERE n.by = ANY (%s::uuid[]) ON CONFLICT DO NOTHING", (owners,))
    su.execute("SET session_replication_role = DEFAULT")
    su.execute("SELECT core_search_repair()")
    if HAS_DOC:
        su.execute("SELECT set_config('core.caller', '', false)")   # the server fills, with no caller
        su.execute("TRUNCATE search_doc_fill")
        while w.one("SELECT core_search_doc_fill(5000)") is not None: pass
    su.execute("ANALYZE")

def path(on):
    if HAS_DOC: su.execute("INSERT INTO core_setting (key, value) VALUES ('find_reads_search_doc', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                           ("true" if on else "false",))

ASKS = {"half": ("half", None), "rare": ("rare", None), "half_rare": ("half rare", None), "half_page2": ("half", "below")}
def pages(name):
    words, below = ASKS[name]
    b = None
    if below: b = w.run(me, "SELECT seq FROM core_find(NULL, %s, NULL, NULL, NULL, NULL, false, NULL, false, 20, 2000)", (words,))[-1][0]
    with As(w.app, me) as x:
        x.execute("SELECT * FROM core_find(NULL, %s, NULL, NULL, NULL, NULL, false, %s, false, 20, 2000)", (words, b))   # warm
        p = x.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT * FROM core_find(NULL, %s, NULL, NULL, NULL, NULL, false, %s, false, 20, 2000)",
                      (words, b)).fetchone()[0]
    p = (p if isinstance(p, list) else json.loads(p))[0]
    return p["Plan"].get("Shared Hit Blocks", 0) + p["Plan"].get("Shared Read Blocks", 0), round(p["Execution Time"], 2)

def measure(size):
    for on in ([False, True] if HAS_DOC else [False]):
        path(on)
        for name in ASKS: numbers["%s_%s_%d" % ("doc" if on else "old", name, size)] = pages(name)

def crowd(n, on, finds=20):
    path(on); callers = [me] + list(others[:n - 1]); ms, errs = [], []
    def one(c_):
        c = w.session(c_)
        for _ in range(finds):
            t = time.time()
            try: c.execute("SELECT count(*) FROM core_find(NULL, 'half', NULL, NULL, NULL, NULL, false, NULL, false, 20, 2000)").fetchone()
            except Exception as e: errs.append(str(e)[:80])
            ms.append((time.time() - t) * 1000)
        c.close()
    th = [threading.Thread(target=one, args=(c_,)) for c_ in callers]; [t.start() for t in th]; [t.join() for t in th]
    ms.sort(); return dict(median=round(ms[len(ms) // 2], 2), p95=round(ms[int(len(ms) * 0.95)], 2), errors=len(errs))

add([me], 300, "mine")
others = [w.person(1000 + i, "other %d" % i) for i in range(1000)]
add(others[:10], 20, "theirs"); measure(10)
add(others[10:], 20, "theirs"); measure(1000)
for n in (16, 64):
    for on in ([False, True] if HAS_DOC else [False]): numbers["%s_crowd_%d_ms" % ("doc" if on else "old", n)] = crowd(n, on)
path(False)
read = "doc" if HAS_DOC else "old"
for name in ASKS:
    a, b = numbers["%s_%s_10" % (read, name)][0], numbers["%s_%s_1000" % (read, name)][0]
    C.add("%s: %s pages at 10 other accounts, %s at 1,000 (%s)" % (name, a, b, read), b <= 1.5 * a + 10)
finish("find_others", C, "pages of a find beside 10 and 1,000 other accounts, %s" % read, numbers,
       "one caller of 300 records; others of 20 records each; half of all records hold the word")
