"""A fact that a writer commits while the worker asks whether this brain was restored is not taken for a copy's (core/sql/work/due.sql,
core_stream_restored). The worker's ask is held on the lock of run_stream after it began; a writer takes its transaction number
then and commits; the ask goes on. The brain was not restored: the ask says so, keeps nothing out, and the stream gives the fact."""
import os, sys, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *
BRAIN = os.path.join(REPO)
sys.path[:0] = [BRAIN, os.path.join(BRAIN, "shared", "stand")]
import json
from psycopg_pool import ConnectionPool
from core.api.records import batch, keys, limits
from core.api.request import postgres
from core.api.runs import loading
from core.tests.api import stand_in   # noqa: F401
from fixtures.limits import limits_record

C = Checks(); DB = "core_restored_race"
su, app = fresh_db(DB); w = World(DB, su, app); su.autocommit = True
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
OP = w.person(9983, json.dumps({"kind": "Person", "name": "olga"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
postgres.pool = ConnectionPool(dsn(DB, "core_app", APP_PW), min_size=1, max_size=3, open=True, kwargs={"prepare_threshold": 0})
keys.OPERATOR = OP; write = lambda ops: batch.write(OP, ops)
LJ = limits_record(); loading.LIMS, loading.CEILS, _ = limits.check(LJ)
write([{"op": "node", "key": "operator:limits", "as": "l", "body": LJ}, {"op": "link", "src": ALL, "dst": "l", "kind": "see"}])
w.run(None, "SELECT core_worker_ensure()"); WK = w.one("SELECT core_worker()::text")
ask = lambda c=None: w.run(WK, "SELECT core_stream_restored(%s::numeric)", (w.one("SELECT pg_current_xact_id()::text"),), c=c)[0][0]
C.add("the first ask on a brain that was not restored: not restored", ask() is False)

lock = connect(DB, autocommit=False); lock.execute("SELECT 1 FROM run_stream FOR UPDATE")   # held: the next ask waits inside, after it began
said = {}
t = threading.Thread(target=lambda: said.update(r=ask(app_conn(DB)))); t.start()
waits = lambda: w.one("SELECT count(*) FROM pg_stat_activity WHERE datname = %s AND wait_event_type = 'Lock'", (DB,))
for _ in range(100):
    if waits(): break
    time.sleep(0.05)
C.add("the ask waits on the lock, after it began", waits() == 1)
card = write([{"op": "node", "body": {"kind": "Card", "name": "written meanwhile"}}])[0]["id"]
lock.commit(); t.join(30)
f, tx = w.rows("SELECT id, tx FROM fact WHERE node = %s ORDER BY id DESC LIMIT 1", (card,))[0]
C.add("a fact committed while the ask waited: not restored", said.get("r") is False, said)
C.add("nothing is kept out of the stream", w.one("SELECT floor_id IS NULL AND lo_tx IS NULL FROM run_stream"),
      w.rows("SELECT floor_id, lo_tx::text, hi_tx::text FROM run_stream"))
C.add("the stream gives the fact", w.one("SELECT NOT core_stream_before(%s, %s)", (f, tx)))
finish("restored_race", C, "a writer between the ask's start and its read is no restore", {"fact_tx": str(tx)}, "invented cards")
