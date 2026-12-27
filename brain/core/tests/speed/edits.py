"""The price of a record's earlier texts does not follow the number of its edits (core/sql/records/history.sql).
One record, its body about 1 KB, is edited 200 times, then 2,000 times. Each time three operations are counted by EXPLAIN (ANALYZE,
BUFFERS) as the application runs them:
  1 confirm an edit: the edit and its confirm in one act (core_confirm_record);
  2 read revision 3 (core_body_at);
  3 read the revision before the last (core_body_at).
An operation passes when the second count is within 1.25 x the first + 50 pages, the margin of plan_budget.py."""
import json
import psycopg
from lib import *

su, app = fresh_db("core_edits"); w = World("core_edits", su, app); C = Checks()
A = w.person(9601, "owner")
mk = lambda body: w.run(A, "SELECT core_node_new(%s)::text", (body,))[0][0]
TYPE = mk(json.dumps({"kind": "Type", "name": "Answer"}))
REC = mk(json.dumps({"kind": "Note", "n": 0, "pad": "x" * 1000}))


def edit_to(n):
    """the record edited until its revision is n + 1, each edit by the owner, as the application writes one"""
    su.execute("SELECT set_config('core.caller', %s, false)", (A,))
    su.execute("""DO $$BEGIN WHILE (SELECT rev FROM public.node WHERE id = '%s') <= %d LOOP
                    UPDATE public.node SET body = (body::jsonb || jsonb_build_object('n', rev))::text, rev = rev + 1 WHERE id = '%s';
                  END LOOP; END$$""" % (REC, n, REC))
    su.execute("SELECT set_config('core.caller', '', false)"); su.execute("VACUUM ANALYZE")


def pages(sql, a, edit=False):
    """pages read by the statement, as the owner, in an act that is rolled back; with edit, the act edits the record first"""
    with app.transaction():
        app.execute("SELECT set_config('core.caller', %s, true), set_config('core.via', 'confirm', true)", (A,)); app.execute("SET LOCAL jit = off")
        if edit: app.execute("UPDATE node SET body = body, rev = rev + 1 WHERE id = %s", (REC,))
        p = app.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, a).fetchone()[0][0]["Plan"]
        raise psycopg.Rollback()
    return p.get("Shared Hit Blocks", 0) + p.get("Shared Read Blocks", 0)


def count():
    rev = w.one("SELECT rev FROM node WHERE id = %s", (REC,))
    return {"confirm an edit": pages("SELECT core_confirm_record(%s, 'yes', %s, NULL, NULL, NULL, %s, 1)", (REC, rev, TYPE), edit=True),
            "read revision 3": pages("SELECT * FROM core_body_at(%s, 3)", (REC,)),
            "read the revision before the last": pages("SELECT * FROM core_body_at(%s, %s)", (REC, rev - 1))}


edit_to(200); small = count()
edit_to(2000); large = count()
for name in small:
    C.add("%s: 2,000 edits read no more than 200 (within 1.25 x + 50)" % name, large[name] <= 1.25 * small[name] + 50,
          "%d -> %d pages" % (small[name], large[name]))
su.close(); app.close()
finish("edits", C, "pages at 200 -> 2,000 edits: " + "; ".join("%s %d -> %d" % (k, small[k], large[k]) for k in small),
       {"pages_200": small, "pages_2000": large}, "one record of about 1 KB edited by its owner; EXPLAIN as core_app, jit off")
