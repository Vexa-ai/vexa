"""Opening a record marks the day it was last used, only for one who may see it; the Brain's own work marks nothing (decision 12).
As core_app, a person as the caller; the owner only sets the day back to prepare the case."""
import _here, json
from lib import *

USED = "SELECT used_on = current_date FROM node_now WHERE node = %s"

w = World("doors_used_day"); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
ann, ben = w.person(2, "Ann"), w.person(3, "Ben")
r = w.node(ann, 100, json.dumps({"kind": "Note", "text": "kept for later"}))
def set_back(): w.su.execute("UPDATE node_now SET used_on = current_date - 100 WHERE node = %s", (r,))

set_back()
w.run(ben, "SELECT core_used(%s::uuid[])", ([r],))
C.add("a stranger's opening does not mark it", w.one(USED, (r,)) is False)
w.run(ann, "SELECT core_used(%s::uuid[])", ([r],))
C.add("its maker's opening marks today", w.one(USED, (r,)) is True)
set_back()
w.su.execute("SET ROLE core_owner"); w.su.execute("INSERT INTO fact (node, body, source, by) VALUES (%s, '{}', 'worker', %s)", (r, ann)); w.su.execute("RESET ROLE")
C.add("the worker's own fact marks nothing", w.one(USED, (r,)) is False)
w.must(ann, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"said\": 1}', 'note')", (r,))
C.add("a person's statement marks today", w.one(USED, (r,)) is True)

finish("doors_read_marks_used_day", C, "opening or a person's statement marks the used day; the Brain's own work does not")
