"""The day a record was last used costs one write a record a day (decision 12): the first opening of the day marks it, every later
opening that day writes nothing, and an opening of a record the caller may not see marks nothing. 100 records of one person, last
used yesterday; opened as the application opens them (core_used), by a stranger, then by their owner twice."""
from lib import *


def many(w, caller, n, body):
    """n records made by the caller in one act, as one import through the application; body is a format() text of i"""
    with As(w.app, caller) as x:
        x.execute("SELECT core_node_new(format(%s, i)) FROM generate_series(1, %s) i", (body.replace("%(i)s", "%s"), n))
    w.su.execute("VACUUM ANALYZE")


w = World("core_speed_used"); C = Checks()
A, B = w.person(1, "owner"), w.person(2, "stranger")
many(w, A, 100, '{"kind":"Note","n":%(i)s}')
ids = [r[0] for r in w.rows("SELECT id FROM node WHERE by = %s AND body LIKE '%%Note%%'", (A,))]
w.su.execute("UPDATE node_now SET used_on = current_date - 1 WHERE node = ANY(%s)", (ids,))     # setup: last used yesterday
opened = lambda caller: w.run(caller, "SELECT core_used(%s::uuid[])", (ids,))[0][0]

C.add("a stranger's opening marks nothing", opened(B) == 0)
C.add("the owner's first opening of the day marks each record once", opened(A) == 100)
versions = lambda: w.rows("SELECT node, xmin::text FROM node_now WHERE node = ANY(%s) ORDER BY node", (ids,))
before = versions()
C.add("a second opening the same day marks none", opened(A) == 0)
C.add("and writes no row", versions() == before)
finish("speed_used", C, "100 records opened: one mark each, a day")
