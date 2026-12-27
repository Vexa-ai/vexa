"""A running worker reads its automations again after a release that changes only what the Setup holds, whether the package keeps its
Setup (the core setting one_setup on) or makes a new one (off): the live Setups it compares (loading.live_ids) differ before and after.
A release that changes nothing leaves them as they were."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.request import postgres
from core.api.runs import loading
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json
from psycopg_pool import ConnectionPool
from lib import *

C = Checks(); J = json.dumps


def release(v, holds):
    s = "setup:h/%d" % v; see = [{"kind": "see", "holder": ALL}]
    return [{"package": "H", "scope": "all", "version": "%d.0.0" % v, "records": [
        {"key": s, "body": {"kind": "Setup", "name": "H", "version": v, "shape": "Setup/1", "holds": holds}, "grants": see},
        {"key": "page:h/p", "body": {"kind": "Page", "name": "p"}, "links": [{"kind": "in", "dst_key": s}], "grants": see}]}]


for on in (False, True):
    db = "core_one_setup_reload_%s" % ("on" if on else "off")
    su, app = fresh_db(db); w = World(db, su, app)
    w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
    su.execute("INSERT INTO core_setting (key, value) VALUES ('one_setup', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (J(on),))
    OP = w.person(9941, J({"kind": "Person", "name": "operator"}))
    su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
    postgres.pool = ConnectionPool(dsn(db, "core_app", APP_PW), min_size=1, max_size=2, open=True, kwargs={"prepare_threshold": 0})

    def put(rel):
        d = w.run(OP, "SELECT core_apply(%s::json, only_try => true)", (J(rel),))[0][0]
        if d.get("changes"): w.run(OP, "SELECT core_apply(%s::json, looked_at => %s)", (J(rel), d["digest"]))

    put(release(1, [])); first = loading.live_ids(OP)
    put(release(1, [])); same = loading.live_ids(OP)
    put(release(2, [str(w.one("SELECT core_key_id_of(%s, %s)", (OP, "page:h/p")))])); held = loading.live_ids(OP)
    tag = "on" if on else "off"
    C.add("%s: one live Setup" % tag, len(first) == 1 and len(held) == 1, (first, held))
    C.add("%s: a release that changes nothing leaves the live Setups as they were" % tag, same == first)
    C.add("%s: a release that changes only what the Setup holds is seen" % tag, held != first)
    C.add("%s: ... %s" % (tag, "on the same Setup" if on else "on a new Setup"), (sorted(map(str, held)) == sorted(map(str, first))) == on, (sorted(map(str, first)), sorted(map(str, held))))
    postgres.pool.close()
finish("one_setup_reload", C, "the worker sees a release that changes only what the Setup holds, on and off")
