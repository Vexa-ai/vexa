"""Every fill of older records beside an erase: none puts back a row of what the erase took.

For each fill: its place and its rows are set back to the beginning; a person X with records and ties is erased in a transaction
held open for HOLD seconds while the fill runs from its beginning beside it; the erase commits; the fill runs to its end and the drain
until nothing is queued. Then every uuid column of every table is asked for X's records: there must be none. Each fill is a check of
its own, by name. Also printed: the longest call of each fill while the erase was open."""
import os, threading, time
import psycopg
from lc import *

HOLD = float(os.environ.get("HOLD", "3"))
C = Checks(); numbers = {}
w, op = world("core_fills_erase")
WK = w.one("SELECT id::text FROM core_worker_id")
if w.one("SELECT to_regproc('core_fills_on')"):   # the fills run only with the switch on
    w.su.execute("INSERT INTO core_setting (key, value) VALUES ('fills_on', 'true') ON CONFLICT (key) DO UPDATE SET value = 'true'")
UUIDS = w.rows("""SELECT c.table_schema, c.table_name, c.column_name, c.data_type FROM information_schema.columns c
                   JOIN information_schema.tables t USING (table_schema, table_name)
                  WHERE t.table_type = 'BASE TABLE' AND c.table_schema NOT IN ('pg_catalog', 'information_schema')
                    AND (c.data_type = 'uuid' OR c.udt_name = '_uuid')""")
mark = lambda *keys: "DELETE FROM core_setting WHERE key IN (%s)" % ", ".join("'%s'" % k for k in keys)
# name, how its place is set back, one call, who calls it
FILLS = [
    ("heads", "DELETE FROM node_head; DELETE FROM head_fill_made; " + mark("node_head_fill", "node_head_filled") + "; SELECT core_head_fill_start()", "SELECT core_head_fill_more(200)", None),
    ("lists", "DELETE FROM sort_key_fill", "SELECT core_order_fill_more(200)", None),
    ("consent", mark("consent_fill"), "SELECT core_consent_fill_more(200)", None),
    ("names", "DELETE FROM node_key; " + mark("node_key_fill", "node_key_filled"), "SELECT core_names_fill_more(200)", None),
    ("earlier_texts", "DELETE FROM node_rev; " + mark("node_rev_fill", "node_rev_filled"), "SELECT core_node_rev_fill_more(200)", None),
    ("record_state", mark("node_now_fill", "node_now_filled"), "SELECT core_now_fill_more(200)", None),
    ("stream", mark("change_fill"), "SELECT core_change_fill_more(2000)", None),
    ("events", mark("events_fill"), "SELECT core_events_fill_more(200)", "worker"),
    ("kind_counts", mark("life_count_fill", "life_count_filled", "life_count_folded"), "SELECT core_life_fill_more(200)", None),
    ("answers", "DELETE FROM receipt_fill", "SELECT core_receipt_fill_more(200)", "worker"),
    ("search", "TRUNCATE search_doc, search_doc_fill", "SELECT core_search_doc_fill(500)", None),
    ("last_use", mark("used_on_fill", "used_on_filled"), "SELECT core_used_fill_more(200)", None),
    ("rights", "DELETE FROM sight_mark; DELETE FROM right_end; DELETE FROM clock_place; DELETE FROM rights_fill", "SELECT core_rights_fill_more(1000)", None),
    ("ties", "DELETE FROM link_log; DELETE FROM link_log_fill", "SELECT core_link_log_fill_more(1000)", None),
]
present = {r[0] for r in w.rows("SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace")}


def call(sql, who):
    c = connect(w.db)
    try:
        c.execute("SET statement_timeout = '20s'")
        if who: c.execute("SELECT set_config('core.caller', %s, false)", (WK,))
        c.execute(sql)
    finally: c.close()


def left_of(ids):
    out = []
    for s, t, col, typ in UUIDS:
        n = w.one("SELECT count(*) FROM %s.%s WHERE %s %s" % (s, t, col, "= ANY (%s::uuid[])" if typ == "uuid" else "&& %s::uuid[]"), (ids,))
        if n: out.append("%s.%s: %d" % (t, col, n))
    return out


def drained():
    for _ in range(100):
        if w.one("SELECT queued FROM core_search_drain(200, 150)") == 0: return


Y = person(w, 2, "Y")
for i, (name, back, one, who) in enumerate(FILLS):
    fn = one.split("SELECT ")[1].split("(")[0]
    if fn not in present: C.add("%s: no row of the erased comes back" % name, False, "no function " + fn); continue
    X = person(w, 100 + i, "X%d" % i); g = group(w, X, "X's %d" % i); w.join(X, Y, g)
    mine = [new(w, X, {"kind": "Note", "text": "note %d of X" % k}) for k in range(30)]
    for n in mine[:10]: w.link(X, Y, n, SEE)
    w.unlink(X, Y, mine[0], SEE)
    w.su.execute(back)                                           # set back: its first call comes beside the open erase
    e = app_conn(w.db); e.execute("BEGIN"); e.execute("SELECT set_config('core.caller', %s, true)", (X,))
    e.execute("SELECT core_erase_self(%s)", ("fills-erase:%d" % i,))
    stop, calls, errors = threading.Event(), [], []
    def beside():
        while not stop.is_set():
            t = time.time()
            try: call(one, who)
            except psycopg.Error as x: errors.append(str(x).split("\n")[0][:100])
            calls.append(time.time() - t)
    f = threading.Thread(target=beside); f.start()
    e.execute("SELECT pg_sleep(%s)", (HOLD,)); e.execute("COMMIT"); e.close()   # busy while held, so the server does not end it
    stop.set(); f.join()
    longest = max(calls or [0.0])
    t0, ended = time.time(), False
    while time.time() - t0 < 60 and not ended:
        call(one, who)
        ended = w.one("SELECT (core_fills()->>%s)::boolean", (name,)) is not False
    drained()
    taken = [n for n in mine if w.one("SELECT count(*) FROM node WHERE id = %s", (n,)) == 0]   # what others still see stays
    gone = left_of(taken)
    numbers[name] = {"taken": len(taken), "longest_call_s": round(longest, 3), "ended": ended, "errors": errors[:2]}
    C.add("%s: no row of the erased comes back" % name, taken and not gone and ended, [gone, numbers[name]])
# rows written beside the fills: an erased person's automation keeps its schedule (run_due), and a use of a consent noted while its
# person is being erased (consent_used). The person's own id is asked too: only the tables in KEEP may hold it, each for its reason.
TOMB = "the erased person stays as one record, its tombstone: the rows every record has"
KEEP = {t: TOMB for t in ("node.id", "node.by", "link.src", "link.dst", "link.by", "link_grant.src", "link_grant.dst", "link_grant.by",
                          "core_creator.node", "core_creator.holder", "fact.node", "fact.by", "node_hand.node", "node_hand.by", "node_head.node",
                          "search_idx.key", "search_idx.node", "search_doc.node", "search_doc.keys", "sort_key.key", "sort_key.node",
                          "change_in.node", "node_now.node", "node_now.first_by")}
X = person(w, 900, "Xa"); auto = new(w, X, {"kind": "Automation", "name": "every hour"})
w.su.execute("INSERT INTO run_due (automation, schedule, since) VALUES (%s, '{\"every\": 3600}', now())", (auto,))
e = app_conn(w.db); e.execute("BEGIN"); e.execute("SELECT set_config('core.caller', %s, true)", (X,))
e.execute("SELECT core_erase_self('fills-erase:people')")
w.su.execute("INSERT INTO consent_used (who, consent, at) VALUES (%s, 1, now()) ON CONFLICT DO NOTHING", (X,))
e.execute("COMMIT"); e.close(); drained()
gone = left_of([auto])
C.add("an erased person's automation leaves no row, its schedule included", not gone, gone)
own = [r for r in left_of([X]) if r.split(":")[0] not in KEEP]
C.add("the erased person's own id stays only where a table keeps it by name", not own, [own, sorted(KEEP)])
finish("fills_erase", C, "every fill beside an erase held open %s s puts back no row of what it took" % HOLD, numbers)
