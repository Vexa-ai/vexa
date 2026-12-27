"""A running worker reads its automations again after a release that changes only what the Setup holds, whether the package keeps its
Setup (the core setting one_setup on) or makes a new one (off). Its window reads the facts on "all" and on each live Setup
(api/runs/triggers.py); the live Setups are those of loading.live_ids. Checked, after each release: is there such a fact since the one
before, and which Setups are live. A release that changes nothing writes none, so at rest nothing is loaded."""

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
        """the release written; whether the worker's window would see it: a fact since then on "all" or on a Setup live before or after"""
        before, at = loading.live_ids(OP), w.one("SELECT coalesce(max(id), 0) FROM fact")
        d = w.run(OP, "SELECT core_apply(%s::json, only_try => true)", (J(rel),))[0][0]
        if d.get("changes"): w.run(OP, "SELECT core_apply(%s::json, looked_at => %s)", (J(rel), d["digest"]))
        live = loading.live_ids(OP); nodes = [ALL] + sorted(before | live)
        return live, w.one("SELECT EXISTS (SELECT 1 FROM fact WHERE id > %s AND node = ANY (%s::uuid[]))", (at, nodes))

    first, _ = put(release(1, [])); same, seen_same = put(release(1, []))
    held, seen_held = put(release(2, [str(w.one("SELECT core_key_id_of(%s, %s)", (OP, "page:h/p")))]))
    tag = "on" if on else "off"
    C.add("%s: one live Setup, a plain id" % tag, len(first) == 1 and len(held) == 1 and all(type(x) is str for x in first | held), (first, held))
    C.add("%s: a release that changes nothing is not seen, so nothing is loaded at rest" % tag, same == first and not seen_same)
    C.add("%s: a release that changes only what the Setup holds is seen" % tag, seen_held)
    C.add("%s: ... %s" % (tag, "on the same Setup" if on else "on a new Setup"), (held == first) == on, (sorted(first), sorted(held)))
    postgres.pool.close()
finish("one_setup_reload", C, "the worker sees a release that changes only what the Setup holds, on and off, and nothing at rest")
