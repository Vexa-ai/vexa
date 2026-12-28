"""core/sql/access/rules.sql: the cost of one link with a class set and no rule, and with one rule, beside no class (a number, no pass
line). What the rules decide is rules_shadow.py."""
import time
from lib import *

C = Checks()
w = World("core_write_rules_cost")
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
A = w.person(2, "A"); TARGET = w.node(A, 11, "A's collection")
def rules(*rows):
    w.su.execute("DELETE FROM core_write_row")
    for r in rows: w.su.execute("INSERT INTO core_write_row (class, kind, op, holder) VALUES (%s, %s, %s, %s)", r)

N = 1000                                                                          # a number for 1,000 links; the cost a link stays the same
w.su.execute("CREATE TABLE cost_ids AS SELECT gen_random_uuid() AS id FROM generate_series(1, %d)" % N)
w.mk(A, "INSERT INTO node (id, body) SELECT id, 'x' FROM cost_ids")
w.su.execute("GRANT SELECT ON cost_ids TO core_app")
def cost(cls, kind=100):
    t = time.perf_counter()
    try:
        with w.app.transaction():
            w.app.execute("SELECT set_config('core.caller', %s, true), set_config('core.class', %s, true)", (A, "%s:%s" % (cls, A) if cls else ""))
            w.app.execute("SET LOCAL statement_timeout = 0")            # a busy machine makes the number bigger, not the test red
            t = time.perf_counter(); w.app.execute("INSERT INTO link (src, dst, kind) SELECT id, %s, %s FROM cost_ids", (TARGET, kind)); t = time.perf_counter() - t
            raise psycopg.Rollback()
    except psycopg.Rollback: pass
    return t * 1e6 / N
rules(); cost(None); runs = {c: sorted(cost(c) for _ in range(3)) for c in (None, "open")}
num = {"links": N, "us_per_link_no_class": round(runs[None][1], 1), "us_per_link_open_no_rule": round(runs["open"][1], 1)}
rules(("open", 100, "add", "any")); num["us_per_link_open_one_rule"] = round(sorted(cost("open") for _ in range(3))[1], 1); rules()
C.add("7 the cost was measured", all(v > 0 for v in num.values()), num)
print(num)
finish("rules_cost", C, "the declared rules are a shadow, nothing changes; %(us_per_link_no_class)s -> %(us_per_link_open_no_rule)s us a link with no rule" % num, num)
