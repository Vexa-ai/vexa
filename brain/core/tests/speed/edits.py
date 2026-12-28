"""An earlier text of a record, and the confirm of an edit, cost the same after 2,000 edits as after 200 (decision 7: node_rev keeps
each earlier text once, whole). One record of about 1 KB, edited by its owner as the application edits it."""
import json
import psycopg
from lib import *


def pages(w, caller, sql, args=None, before=None):
    """shared pages (hit + read) of one statement as the caller, through the application's login, jit off, rolled back;
    before: statements run first in the same act, as the product would"""
    with w.app.transaction():
        w.app.execute("SELECT set_config('core.caller', %s, true)", (str(caller),)); w.app.execute("SET LOCAL jit = off")
        for s in before or []: w.app.execute(*s)
        plan = w.app.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, args).fetchone()[0][0]["Plan"]
        raise psycopg.Rollback()
    return plan.get("Shared Hit Blocks", 0) + plan.get("Shared Read Blocks", 0)


def holds(C, name, small, large, axis):
    """the line of every growth test: the large size reads no more than 1.25 x the small + 50 pages"""
    C.add("%s reads no more at %s" % (name, axis), large <= 1.25 * small + 50, "%d -> %d pages" % (small, large))


w = World("core_speed_edits"); C = Checks()
A = w.person(1, "owner")
new = lambda body: w.run(A, "SELECT core_node_new(%s)::text", (body,))[0][0]
TYPE = new(json.dumps({"kind": "Type", "name": "Answer"}))
REC = new(json.dumps({"kind": "Note", "n": 0, "pad": "x" * 1000}))


def edit_to(n):
    """the owner edits the record until its revision is n + 1, each edit its own act"""
    c = w.session(A)
    while c.execute("SELECT rev FROM node WHERE id = %s", (REC,)).fetchone()[0] <= n:
        c.execute("UPDATE node SET body = (body::jsonb || jsonb_build_object('n', rev))::text, rev = rev + 1 WHERE id = %s", (REC,))
    c.close(); w.su.execute("VACUUM ANALYZE")


def count():
    rev = w.one("SELECT rev FROM node WHERE id = %s", (REC,))
    edit = [("SELECT set_config('core.via', 'confirm', true)",), ("UPDATE node SET body = body, rev = rev + 1 WHERE id = %s", (REC,))]
    return {"the confirm of an edit": pages(w, A, "SELECT core_confirm_record(%s, 'yes', %s, NULL, NULL, NULL, %s, 1)", (REC, rev, TYPE), edit),
            "revision 3": pages(w, A, "SELECT * FROM core_body_at(%s, 3)", (REC,)),
            "the revision before the last": pages(w, A, "SELECT * FROM core_body_at(%s, %s)", (REC, rev - 1))}


edit_to(200); small = count()
third = w.run(A, "SELECT b FROM core_body_at(%s, 3)", (REC,))[0][0]
edit_to(2000); large = count()
for k in small: holds(C, k, small[k], large[k], "2,000 edits than at 200")
C.add("revision 3 reads the same text after 1,800 edits more", w.run(A, "SELECT b FROM core_body_at(%s, 3)", (REC,))[0][0] == third)
C.add("node_rev keeps each earlier text once: one row an edit", w.one("SELECT count(*) = max(rev) - 1 FROM node_rev WHERE node = %s", (REC,)))
finish("speed_edits", C, "pages at 200 -> 2,000 edits: " + "; ".join("%s %d -> %d" % (k, small[k], large[k]) for k in small))
