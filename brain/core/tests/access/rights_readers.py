"""rights_readers.py · each reader of a right's end and of sight marks answers the same from the rows of rights in force (access/rights-now.sql,
read only while the setting rights_read_rows is on and the fill has ended) as from the change record: over every shape the record takes, for
the operator, an owner, a member, a former member and a stranger; with the fill done, not done, and raced by twelve writers. And, for a row
missing while the fill has ended, which way each reader fails."""
import threading, time
from lc import *

C = Checks(); numbers = {}
w, op = world("core_rights_readers")
WK = w.one("SELECT id::text FROM core_worker_id")
SET = "INSERT INTO core_setting (key, value) VALUES ('rights_read_rows', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"

P, M, F, Z, Y, Q, S = (person(w, 2 + i, n) for i, n in enumerate("PMFZYQS"))
g = group(w, P, "team")
for x in (M, F, Z): w.join(P, x, g)
w.unlink(F, F, g, MEMBER)                                      # a former member
w.unlink(Z, Z, g, MEMBER); w.join(P, Z, g)                     # a member who left and came back
note, other = new(w, P, {"kind": "Note", "text": "shared"}), new(w, P, {"kind": "Note", "text": "other"})
w.link(P, Z, note, SEE); w.unlink(P, Z, note, SEE)             # a grant taken away
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, clock_timestamp() + interval '1 second')", (Y, note))   # ended by the clock
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, clock_timestamp() + interval '1 hour')", (Q, other))
late = app_conn(w.db); late.execute("BEGIN"); late.execute("SELECT set_config('core.caller', %s, true)", (P,))
late.execute("UPDATE link SET until = clock_timestamp() + interval '1 second' WHERE src = %s AND dst = %s AND kind = 3", (Q, other))
time.sleep(1.5); w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")
late.execute("COMMIT"); late.close()                           # an end moved back, committed after the clock passed it
time.sleep(1.2); w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")
E = person(w, 20, "E"); eg = group(w, E, "E's"); w.join(E, Y, eg); w.unlink(Y, Y, eg, MEMBER)
C.add("a group's maker erased", erase(w, E)[0] == "done")

live, over = new(w, P, {"kind": "Grant", "name": "live"}), new(w, P, {"kind": "Grant", "name": "over"})
for n in (note, other): w.link(P, g, n, SEE)
mark = lambda who, n, body: w.run_owner(who, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'grant-sight')", (n, J(body)))
mark(P, note, {"kind": "grant-sight", "group": g, "grant": over})
mark(P, other, {"kind": "grant-sight", "group": g, "grant": live})
mark(P, other, {"kind": "grant-sight", "group": g, "grant": live, "dropped": True})       # a mark dropped
mark(op, other, {"kind": "grant-sight", "group": g, "grant": over})                       # another writer's newer mark
w.run_owner(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'connections')", (over, J({"kind": "grant", "state": "revoked"})))
w.run_owner(P, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Note", "text": "was a grant"}), live))   # an earlier text is a permission

onote = new(w, op, {"kind": "Note", "text": "for everybody"})
w.must(op, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, clock_timestamp() + interval '1 second')", (ALL, onote))   # everybody's
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, clock_timestamp() + interval '1 second')", (g, note))     # a group's change
time.sleep(1.2); w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, clock_timestamp() + interval '1 second')", (M, other))   # due, not yet lapsed
h2 = group(w, P, "editors"); w.join(P, F, h2); w.link(P, h2, note, CHANGE); w.unlink(F, F, h2, MEMBER)   # F left a group that changes note
LAST = w.one("SELECT max(id) FROM fact")
time.sleep(1.2)
CALLERS = {"operator": op, "owner": P, "member": M, "former member": F, "stranger": S}
NODES, GROUPS, PERMS = [note, other, onote, g, eg, live, over], [g, eg], [live, over]
HOLDERS = [op, P, M, F, Z, Y, Q, S, E, g, ALL]


def answers(c):
    a = {"ended": c.execute("SELECT h, n, k, core_right_ended(h::uuid, n::uuid, k::smallint) FROM unnest(%s::text[]) h, unnest(%s::text[]) n,"
                            " unnest('{1,2,3,6}'::int[]) k ORDER BY 1, 2, 3", (HOLDERS, NODES)).fetchall(),
         "permission": c.execute("SELECT n, core_is_permission(n::uuid) FROM unnest(%s::text[]) n ORDER BY 1", (NODES,)).fetchall(),
         "left": sorted(c.execute("SELECT permission::text FROM core_sight_left()").fetchall())}
    for name, who in CALLERS.items():
        c.execute("SELECT set_config('core.caller', %s, true)", (who,))     # the changes readers call it as the owner, for the caller
        a["lapse seen, " + name] = c.execute("SELECT f.id, core_lapse_seen(f.node, f.body) FROM fact f WHERE f.source = 'core' AND f.body ? 'lapsed'"
                                             " AND f.id <= %s ORDER BY 1", (LAST,)).fetchall()
        c.execute("SET LOCAL ROLE core_app")
        a["grant ended, " + name] = c.execute("SELECT n, core_grant_ended(n::uuid)::text FROM unnest(%s::text[]) n ORDER BY 1", (NODES,)).fetchall()
        a["mark now, " + name] = c.execute("SELECT n, g, core_sight_mark_now(n::uuid, g::uuid)::text FROM unnest(%s::text[]) n,"
                                           " unnest(%s::text[]) g ORDER BY 1, 2", (NODES, GROUPS)).fetchall()
        a["gone, " + name] = c.execute("SELECT n, g, core_sight_gone(n::uuid, g::uuid, 'grant-sight')::text FROM unnest(%s::text[]) n,"
                                       " unnest(%s::text[]) g ORDER BY 1, 2", (NODES, GROUPS)).fetchall()
        c.execute("RESET ROLE")
    return a


def clock(on):
    """what the clock lapses now, undone after"""
    with w.su.transaction(force_rollback=True):
        w.su.execute(SET, (J({"on": on}),)); w.su.execute("SELECT set_config('core.caller', %s, true)", (WK,))
        n = w.su.execute("SELECT lapsed FROM core_lapse_due(500)").fetchone()[0]
        return {"clock": (n, w.su.execute("SELECT node::text, body - 'lid' FROM fact WHERE tx = pg_current_xact_id() AND source = 'core' ORDER BY 1, 2::text").fetchall())}


def ends(on):
    """what ending each permission takes, undone after: links are written at read committed only, so each in a transaction of its own"""
    a = {}
    for p in PERMS:
        with w.su.transaction(force_rollback=True):
            w.su.execute(SET, (J({"on": on}),)); w.su.execute("SELECT set_config('core.caller', %s, true)", (op,))
            a["end " + p] = (w.su.execute("SELECT core_sight_end(%s)", (p,)).fetchone()[0],
                             w.su.execute("SELECT src::text, dst::text FROM link WHERE kind = 2 AND dst = ANY (%s::uuid[]) ORDER BY 1, 2", (NODES,)).fetchall())
    return a


def compare():
    """the readers' answers with the setting off and on, in one snapshot -> the readers that differ"""
    with w.su.transaction(force_rollback=True):
        w.su.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        w.su.execute(SET, (J({"on": False}),)); off = answers(w.su)
        w.su.execute(SET, (J({"on": True}),)); on = answers(w.su)
        took = w.su.execute("SELECT core_rights_read_rows()").fetchone()[0]
    off.update(ends(False)); on.update(ends(True)); off.update(clock(False)); on.update(clock(True))
    return [k for k in off if off[k] != on[k]], took

diff, took = compare()
C.add("the fill done: every reader, every caller, the same from rows as from the record", took and not diff and w.one("SELECT core_rights_now_check()") == 0, diff)
w.su.execute("INSERT INTO core_reserved_source (source) VALUES ('grant-sight')")
diff, _ = compare()
C.add("marks read only by who may change the record: the same", not diff, diff)
w.su.execute("DELETE FROM core_reserved_source WHERE source = 'grant-sight'")

w.su.execute("DELETE FROM sight_mark; DELETE FROM right_end; DELETE FROM clock_place; DELETE FROM rights_fill")
w.su.execute("SELECT core_rights_fill_more(5)")
diff, took = compare()
C.add("the fill not done: the setting on reads the record", not took and not diff, diff)
while w.one("SELECT core_rights_fill_more(5)"): pass
diff, took = compare()
C.add("filled again from the record: the same", took and not diff and w.one("SELECT core_rights_now_check()") == 0, diff)

people = [person(w, 100 + i, "w%d" % i) for i in range(12)]
for x in people: w.join(P, x, g)
stop, errors, rounds = threading.Event(), [], []
def writer(x):
    c = w.session(x); k = 0
    try:
        while not stop.is_set() and k < 30:
            n = c.execute("SELECT core_node_new(%s)::text", (J({"kind": "Note", "text": "n"}),)).fetchone()[0]
            c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (P, n)); c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (P, n))
            k += 1
        c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (x, g))
    except Exception as e: errors.append(str(e)[:120])
    finally: c.close()
ts = [threading.Thread(target=writer, args=(x,)) for x in people]; [t.start() for t in ts]
while any(t.is_alive() for t in ts) and len(rounds) < 20: rounds.append(compare()[0])
stop.set(); [t.join() for t in ts]
HOLDERS += people
numbers.update(raced_rounds=len(rounds), writer_errors=errors[:3])
C.add("raced by twelve writers: the same in every snapshot", not errors and rounds and not any(rounds) and not compare()[0]
      and w.one("SELECT core_rights_now_check()") == 0, [errors[:2], [r for r in rounds if r][:2]])

# a row missing while the fill has ended: which way each reader fails, and that the check sees it
fails = {}
with w.su.transaction(force_rollback=True):
    w.su.execute(SET, (J({"on": True}),))
    w.su.execute("DELETE FROM right_end WHERE holder = %s AND node = %s AND kind = 1", (F, g))
    fails["core_right_ended: a member who left reads as never removed"] = not w.su.execute("SELECT core_right_ended(%s, %s, 1::smallint)", (F, g)).fetchone()[0]
    w.su.execute("DELETE FROM sight_mark WHERE node = %s", (note,))
    w.su.execute("SELECT set_config('core.caller', %s, true)", (op,))
    fails["core_sight_end: a revoked permission's sight stays"] = w.su.execute("SELECT core_sight_end(%s)", (over,)).fetchone()[0] == 0
    w.su.execute("SET LOCAL ROLE core_app"); w.su.execute("SELECT set_config('core.caller', %s, true)", (P,))
    fails["core_sight_gone: an ended grant reads as live"] = w.su.execute("SELECT core_sight_gone(%s, %s, 'grant-sight')", (note, g)).fetchone()[0] is None
    w.su.execute("RESET ROLE")
    fails["the check counts each missing row"] = w.su.execute("SELECT core_rights_now_check()").fetchone()[0] >= 2
numbers["missing row"] = fails
C.add("a missing row: core_sight_gone asks the record's facts; the check sees it",
      fails["the check counts each missing row"] and not fails["core_sight_gone: an ended grant reads as live"], fails)
w.su.execute("DELETE FROM right_end WHERE holder = %s AND node = %s AND kind = 1", (F, g)); w.su.execute("DELETE FROM sight_mark WHERE node = %s", (note,))
pieces = 0
while True:
    pieces += 1; k = w.one("SELECT core_rights_check_more(1000, 0)")
    if w.one("SELECT passed_at IS NOT NULL FROM rights_check") or pieces > 500: break
numbers["compare pieces of 3"] = pieces
C.add("the compare in pieces finds the holes, makes the rows again, and counts them", w.one("SELECT last FROM rights_check") >= 2
      and w.one("SELECT core_rights_now_check()") == 0, [pieces, w.rows("SELECT * FROM rights_check")])
C.add("the setting is the owner's: the application cannot write it", w.act(P, SET, (J({"on": True}),)).startswith("refused"))
finish("rights_readers", C, "the readers of a right's end and of sight marks answer the same from rows as from the change record", numbers)
