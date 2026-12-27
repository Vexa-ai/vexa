"""With the switch fills_on off, as shipped, no fill of the new tables writes a row anywhere, and /readyz says held for each.

A brain with people, records, ties and edits; every fill of the new tables is set back to its beginning and called again and again,
as the worker and the drain would call it. Before and after, the content of every table of the core's schemas is summed: nothing may
differ. Then the switch is turned on, and the same calls must write rows: the switch, not something else, held them.
The lists' fill is the one fills_on does not hold: with lists_fill_on false it writes nothing and /readyz says stopped; with it true,
the switch still off, it runs and ends."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_fills_held")
WK = w.one("SELECT id::text FROM core_worker_id")
mark = lambda *keys: "DELETE FROM core_setting WHERE key IN (%s)" % ", ".join("'%s'" % k for k in keys)
FILLS = [   # name, how its place and rows are set back, one call, who calls it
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
TABLES = [r[0] for r in w.rows("""SELECT format('%I.%I', table_schema, table_name) FROM information_schema.tables
                                   WHERE table_type = 'BASE TABLE' AND table_schema NOT IN ('pg_catalog', 'information_schema')""")]


def summed():
    """each table's rows, summed: {table: (count, sum of the hashes of the rows' text)}"""
    return {t: tuple(w.rows("SELECT count(*), coalesce(sum(hashtextextended(x::text, 0)), 0) FROM %s x" % t)[0]) for t in TABLES}


def call(sql, who):
    c = connect(w.db)
    try:
        if who: c.execute("SELECT set_config('core.caller', %s, false)", (WK,))
        c.execute(sql)
    finally: c.close()


def calls(rounds):
    errors = []
    for _ in range(rounds):
        for name, _, one, who in FILLS:
            try: call(one, who)
            except Exception as e: errors.append("%s: %s" % (name, str(e).split("\n")[0][:100]))
    return errors


P, Y = person(w, 2, "P"), person(w, 3, "Y")
g = group(w, P, "team"); w.join(P, Y, g)
notes = [new(w, P, {"kind": "Note", "text": "note %d" % i}) for i in range(40)]
for n in notes[:10]: w.link(P, Y, n, SEE)
w.unlink(P, Y, notes[0], SEE)
w.su.execute("DELETE FROM core_setting WHERE key = 'fills_on'")   # as shipped: the default
LISTS = ("DELETE FROM sort_key_fill", "SELECT core_order_fill_more(200)")
w.su.execute("INSERT INTO core_setting (key, value) VALUES ('lists_fill_on', 'false')"); w.su.execute(LISTS[0])
for _, back, _, _ in FILLS:
    w.su.execute(back)
before = summed()
errors = calls(5)
for _ in range(5): call(LISTS[1], None)
after = summed()
moved = sorted("%s %s -> %s" % (t, before[t], after[t]) for t in TABLES if before[t] != after[t])
numbers["errors_off"] = errors[:3]
C.add("with the switch off no fill writes a row anywhere, its marks included", not moved and not errors, moved[:8] or errors[:3])
shown = w.one("SELECT core_fills()::text") if w.one("SELECT to_regproc('core_fills')") else None
C.add("with the switch off /readyz says held for every fill of the new tables", shown is not None
      and all('"%s": "held"' % n in shown for n, _, _, _ in FILLS), shown)
C.add("with lists_fill_on false the lists' fill is stopped and /readyz says so", shown is not None and '"lists": "stopped"' in shown, shown)
w.su.execute("DELETE FROM core_setting WHERE key = 'lists_fill_on'")
for _ in range(20): call(LISTS[1], None)
lists = w.one("SELECT core_fills()->>'lists'")
C.add("the switch off, the lists' fill runs by default and ends", lists == "true" and w.one("SELECT count(*) FROM sort_key_fill") == 1, lists)
held = w.one("SELECT to_regproc('core_fills_on')") is not None
if held: w.su.execute("INSERT INTO core_setting (key, value) VALUES ('fills_on', 'true') ON CONFLICT (key) DO UPDATE SET value = 'true'")
calls(3)
on = summed()
wrote = sorted(t.split(".")[1] for t in TABLES if on[t] != after[t])
numbers["tables_written_on"] = wrote
C.add("with the switch on the same calls write rows", held and len(wrote) >= 5, wrote)
finish("fills_held", C, "with fills_on off no fill of the new tables writes a row; on, they do", numbers)
