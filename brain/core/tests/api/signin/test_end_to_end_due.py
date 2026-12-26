"""The hour's sweep of end-to-end test people: 20 people whose erase keeps failing do not hold back a 21st that is due.
Runs end_to_end_person.DUE through sweep_once on a temporary fact table of the same columns, in any Postgres (nothing is kept), with
an erase that fails before it writes anything:
  BRAIN_DSN="host=127.0.0.1 port=<pg> dbname=<any> user=<any>" python3 core/tests/api/signin/test_end_to_end_due.py"""

import json
import os
import sys
import uuid

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import psycopg

from core.api.request import transaction
from core.api.signin import accounts_for_tests
from core.api.signin import end_to_end_person as e2e
from core.tests import client

C = client.Checks()
if not os.environ.get("BRAIN_DSN"):
    print("no BRAIN_DSN: not run")
    sys.exit(2)

ME = str(uuid.uuid4())
SRC = accounts_for_tests.TEST_SOURCE
people = [str(uuid.uuid4()) for _ in range(21)]
TRIED = []


class Tx:
    def __init__(s, c): s.c = c
    def __enter__(s): return s.c
    def __exit__(s, *a): return False


with psycopg.connect(os.environ["BRAIN_DSN"]) as db:
    c = db.cursor()
    c.execute("CREATE TEMP TABLE fact (node uuid NOT NULL, id bigserial, body jsonb NOT NULL, source text NOT NULL, by uuid NOT NULL,"
              " at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (node, id))")
    for i, p in enumerate(people):
        c.execute("INSERT INTO fact (node, body, source, by, at) VALUES (%s, %s, %s, %s, now() - interval '2 hours')",
                  (p, json.dumps({"kind": e2e.MARK, "by": ME, "n": "n%d" % i}), SRC, ME))
    transaction.tx = lambda who: Tx(c)

    def erase(me, tp, door):   # the first 20 fail before anything is written: 10 answer 503, 10 raise; the 21st is erased
        TRIED.append(tp)
        if tp in people[:20:2]: raise RuntimeError("the database went away")
        if tp in people[:20]: return 503, {"error": "the delete could not be recorded"}
        c.execute("INSERT INTO fact (node, body, source, by) VALUES (%s, %s, 'erase', %s)", (tp, json.dumps({"op": "erase"}), ME))
        return 200, {}
    accounts_for_tests.erase_test = erase
    FAILED = getattr(e2e, "FAILED", {})
    FAILED.clear()
    C.add("the first pass takes 20, the oldest marker first, and erases none", e2e.sweep_once(ME) == 0 and TRIED == people[:20], TRIED)
    del TRIED[:]
    C.add("the next pass leaves the 20 failed ones out and erases the 21st", e2e.sweep_once(ME) == 1 and TRIED == people[20:], TRIED)
    del TRIED[:]
    for k in FAILED: FAILED[k] = 0
    C.add("after RETRY_S the failed ones are tried again, and the erased one is not", e2e.sweep_once(ME) == 0 and TRIED == people[:20], TRIED)
    db.rollback()
C.done("test_e2e due")
