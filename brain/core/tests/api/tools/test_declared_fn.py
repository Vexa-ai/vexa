"""Which query tools/list sends: core_declared once the database has it, even when a call before found it missing. No database:
a fake transaction that records each statement.
  python3 core/tests/api/tools/test_declared_fn.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.request import transaction
from core.api.tools import declared_tools
from core.tests import client

C = client.Checks()
HAS, SENT = {"fn": False}, []


class Tx:
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, q, a=None):
        SENT.append(q)
        s.rows = [(HAS["fn"],)] if "to_regprocedure" in q else []
        return s
    def fetchone(s): return s.rows[0]
    def fetchall(s): return s.rows


transaction.tx = lambda who: Tx()
ME = "11111111-1111-4111-8111-111111111111"
declared_tools.DECLARED_FN = None
declared_tools.declared(ME)
C.add("without core_declared the joined query is sent", declared_tools.DECLARED in SENT and declared_tools.DECLARED_CALL not in SENT, SENT)
HAS["fn"] = True
del SENT[:]
declared_tools.declared(ME)
C.add("once core_declared is there, the next call sends it", declared_tools.DECLARED_CALL in SENT and declared_tools.DECLARED not in SENT, SENT)
del SENT[:]
declared_tools.declared(ME)
C.add("and it is not looked for again", not any("to_regprocedure" in q for q in SENT), SENT)
C.done("declared_fn")
