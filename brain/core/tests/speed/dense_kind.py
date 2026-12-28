"""What a node read costs when it names a kind the node holds many facts of: its newest 200 are a short walk, newest first, not a read of
the whole kind (core/sql/reading/one-record.sql, core_nodes_read). The same node of 40,000 facts as reading/kind_probe.py, which checks the answers
and the cost of a rare kind."""
from lib import *
from kind_node import kind_node, buffers

su, app, w, A, R, N = kind_node("core_kind_dense"); C = Checks()
dense, plan = buffers(su, A, N, ["run"], 200)
C.add("a dense kind's newest 200 stay a short walk of fact_pkey", dense is not None and dense < 80, (dense, plan[:400]))
su.close(); app.close()
finish("dense_kind", C, "kind dense: a node read naming a kind of 20,000 facts, its newest 200: %s buffers (the limit is 80)" % dense,
       {"dense_buffers": dense}, "one node of 40,000 facts")
