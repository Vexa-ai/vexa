"""What a node read costs when it names a kind the node holds many facts of: its newest 200 are a short walk, newest first, not a read of
the whole kind (schema step 69, core/sql/43-page-path.sql). The same node of 40,000 facts as 91_kind_probe.py, which checks the answers
and the cost of a rare kind."""
from lib import *
from kind_node import kind_node, buffers

su, app, w, A, R, N = kind_node("core_kind_dense"); C = Checks()
dense, plan = buffers(su, A, N, ["run"], 200)
C.add("a dense kind's newest 200 stay a short walk of fact_pkey", dense is not None and dense < 80, (dense, plan[:400]))
su.close(); app.close()
finish("91_kind_dense", C, "kind dense: a node read naming a kind of 20,000 facts, its newest 200: %s buffers (the limit is 80)" % dense,
       {"dense_buffers": dense}, "core/sql at step 69; one node of 40,000 facts")
