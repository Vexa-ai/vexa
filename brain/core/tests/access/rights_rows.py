"""Rights in force as rows (access/right-ends.sql) agree with the change record after every act that ends a right: a member who leaves, a
grant taken away, a grant that runs out, a permission ended or changed, a group erased; several acts in one transaction, a transaction
rolled back. Each table made again from the facts is what the triggers wrote; a row deleted by hand is counted, and no reader takes
the facts in its place."""
import time
from lc import *

C = Checks(); numbers = {}
w, op = world("core_rights_rows")
WK = w.one("SELECT id::text FROM core_worker_id")
agree = lambda: w.one("SELECT core_right_end_check() + core_hand_check()")
row = lambda h, n, k: w.rows("SELECT removed_at IS NOT NULL, lapsed_until FROM right_end WHERE holder = %s AND node = %s AND kind = %s", (h, n, k))

P, Z, Y = person(w, 2, "P"), person(w, 3, "Z"), person(w, 4, "Y")
g = group(w, P, "team")
w.join(P, Z, g)
w.unlink(Z, Z, g, MEMBER)
C.add("a member who leaves: one row, and rows and history agree", row(Z, g, MEMBER) == [(True, None)] and agree() == 0, row(Z, g, MEMBER))
w.join(P, Z, g)
C.add("a member who comes back: the row still says the right was taken away once", row(Z, g, MEMBER) == [(True, None)] and agree() == 0
      and w.one("SELECT core_right_ended(%s, %s, 1::smallint)", (Z, g)))

note = new(w, P, {"kind": "Note", "text": "shared"})
w.link(P, Z, note, SEE); w.unlink(P, Z, note, SEE)
C.add("a grant taken away", row(Z, note, SEE) == [(True, None)] and agree() == 0)

w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() - interval '1 second')", (Y, note))
C.add("a grant written already past its end is lapsed at once", len(row(Y, note, SEE)) == 1 and row(Y, note, SEE)[0][1] is not None and agree() == 0)
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, clock_timestamp() + interval '1 second')", (Z, note))
opnote = new(w, op, {"kind": "Note", "text": "for everybody"})
w.must(op, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, clock_timestamp() + interval '1 second')", (ALL, opnote))
time.sleep(1.5)
n = w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")[0][0]
C.add("the clock's lapses and its place; everybody's lapse, marked so by the clock, is everybody's row", n == 2 and len(row(Z, note, CHANGE)) == 1
      and len(row(ALL, opnote, SEE)) == 1
      and w.one("SELECT count(*) FROM clock_place") == 1 and agree() == 0, [n, row(ALL, opnote, SEE)])

# a lapse whose holder is erased: the node's half is left alone, and is no lapse of everybody, in the rows and when they are made again
H = person(w, 8, "H"); hnote = new(w, P, {"kind": "Note", "text": "for H"})
w.must(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, clock_timestamp() + interval '1 second')", (H, hnote))
time.sleep(1.5); w.run(WK, "SELECT lapsed FROM core_lapse_due(500)")
r = erase(w, H)
C.add("a holder erased after a lapse: no row says everybody lost it, rows or rebuilt", r[0] == "done" and row(ALL, hnote, SEE) == []
      and w.one("SELECT count(*) FROM core_right_end_from_facts() WHERE node = %s", (hnote,)) == 0 and agree() == 0, [r[0], row(ALL, hnote, SEE)])

# the two halves of one end, written node's half first in one statement: paired by their number, not by their order
R = person(w, 9, "R")
with As(w.su, P) as c:
    c.execute("SET LOCAL ROLE core_rec")
    c.execute("""INSERT INTO fact (node, body, source) VALUES
                 (%s, '{"op": "link.remove", "lid": 900000001, "kind": 2, "side": "dst"}', 'core'),
                 (%s, '{"op": "link.remove", "lid": 900000001, "kind": 2, "side": "src"}', 'core')""", (hnote, R))
C.add("halves in either order pair by their number", row(R, hnote, SEE) == [(True, None)] and agree() == 0, row(R, hnote, SEE))

# a permission's sight: the see link names the permission, and the permission's end takes the link, and that end is a row
perm = new(w, P, {"kind": "Grant", "name": "connection"})
w.must(P, "INSERT INTO link (src, dst, kind, via) VALUES (%s, %s, 2, %s)", (g, note, perm))
w.run_owner(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'connections')", (perm, J({"kind": "grant", "state": "revoked"})))
C.add("a permission ended takes its sight, and the end is a row", row(g, note, SEE) == [(True, None)] and agree() == 0, row(g, note, SEE))

# several acts in one transaction, and one rolled back
A, B = person(w, 5, "A"), person(w, 6, "B")
for x in (A, B): w.join(P, x, g)
with As(w.app, P) as c:
    c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2), (%s, %s, 2)", (A, note, B, note))
    c.execute("DELETE FROM link WHERE dst = %s AND kind = 2 AND src IN (%s, %s)", (note, A, B))
    c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (A, note))
    c.execute("DELETE FROM link WHERE dst = %s AND kind = 2 AND src = %s", (note, A))
C.add("several acts in one transaction", len(row(A, note, SEE)) == 1 and len(row(B, note, SEE)) == 1 and agree() == 0)
before = w.one("SELECT count(*) FROM right_end")
c = app_conn(w.db); c.execute("BEGIN"); c.execute("SELECT set_config('core.caller', %s, true)", (P,))
c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (A, g)); c.execute("ROLLBACK"); c.close()
C.add("a transaction rolled back leaves no row", w.one("SELECT count(*) FROM right_end") == before and agree() == 0)
c = app_conn(w.db); c.execute("SELECT set_config('core.right_half', %s || ' 1', false)", (P,))
c.execute("BEGIN"); c.execute("SELECT set_config('core.caller', %s, true)", (A,))
c.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (A, g)); c.execute("COMMIT"); c.close()
C.add("a forged note pairs nothing", row(P, g, MEMBER) == [] and row(A, g, MEMBER) == [(True, None)] and agree() == 0)

# an erase takes the rows its facts stood for
E = person(w, 7, "E"); eg = group(w, E, "E's"); w.join(E, Y, eg); w.unlink(Y, Y, eg, MEMBER)
r = erase(w, E)
C.add("an erase: rows follow the facts that stay", r[0] == "done" and row(Y, eg, MEMBER) == [] and agree() == 0, [r[0], agree()])

# made again from the facts, from nothing: the same rows the triggers wrote
before = w.rows("SELECT * FROM right_end ORDER BY 1, 2, 3")
w.su.execute("DELETE FROM right_end; DELETE FROM hand")
emptied = agree()
made = [w.one("SELECT core_%s_rebuild()" % t) for t in ("right_end", "hand")]
C.add("emptied, each check counts every row missing; made again, the rows are the ones the triggers wrote", emptied > 0 and sum(made) == emptied
      and w.rows("SELECT * FROM right_end ORDER BY 1, 2, 3") == before and agree() == 0, [emptied, made])

# a row deleted by hand: counted, and the reader answers from the rows alone
w.su.execute("DELETE FROM right_end WHERE holder = %s AND node = %s AND kind = %s", (Z, note, SEE))
C.add("a row of right_end deleted: the check counts one, and the right reads as never taken away", w.one("SELECT core_right_end_check()") == 1
      and not w.one("SELECT core_right_ended(%s, %s, 2::smallint)", (Z, note)), agree())
w.one("SELECT core_right_end_rebuild()")

# a sweep reads only the writer's hand on others' records: hand holds them, its maker's own records left out
R = person(w, 11, "R"); rn = new(w, P, {"kind": "Note", "text": "R may change"}); own = new(w, R, {"kind": "Note", "text": "R's own"})
w.link(P, R, rn, CHANGE); w.link(R, Y, rn, SEE); w.link(R, Y, own, SEE)
C.add("a writer's grant on another's record is its row; on its own record, none", w.rows("SELECT node::text FROM hand WHERE writer = %s", (R,)) == [(rn,)]
      and agree() == 0)
w.unlink(P, R, rn, CHANGE)
C.add("its right gone, the sweep ends the grant it gave there, and keeps the one on its own record",
      not w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 2", (Y, rn))
      and w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 2", (Y, own)) == 1
      and w.rows("SELECT node FROM hand WHERE writer = %s", (R,)) == [] and agree() == 0)

C.add("closed to the application", w.act(P, "SELECT count(*) FROM right_end").startswith("refused")
      and w.act(P, "SELECT count(*) FROM hand").startswith("refused")
      and w.act(P, "SELECT core_right_end_rebuild()").startswith("refused"))
finish("rights_rows", C, "rights in force as rows agree with the change record after every act that ends one", numbers)
