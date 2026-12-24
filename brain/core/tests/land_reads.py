"""land_reads.py · shared by 84_land_one_read.py and 84_land_no_heads.py: a setup of kinds, and how often a landing of them reads node whole."""
import itertools, json
from lib import *

J = json.dumps
NEXT = itertools.count(1)
K2 = lambda name, mode, fields, **kw: dict({"kind": "Kind", "name": name, "shape": "Kind/2", "mode": mode, "fields": fields}, **kw)


def land_setup(w, A, name, v, *decls):
    """the id of a Setup of A's that carries these declarations"""
    mk = lambda body: str(w.run(A, "SELECT core_node_new(%s)", (J(body),))[0][0])
    s = mk({"kind": "Setup", "name": name, "version": v, "shape": "Setup/1"})
    for d in decls: w.link(A, mk(d), s, IN)
    return s


def passes(w, A, mode, kinds, heads=True):
    """how often node was read whole by a landing of that many kinds, undone. heads False: as if no node had its node_head row yet"""
    st = land_setup(w, A, "many %s %d %s" % (mode, kinds, heads), next(NEXT), *[K2("Q%d" % i, mode, {}) for i in range(kinds)])
    with w.su.transaction(force_rollback=True):
        w.su.execute("SELECT set_config('core.caller', %s, true)", (A,))
        if not heads: w.su.execute("DELETE FROM node_head")
        q = "SELECT coalesce(sum(seq_scan), 0) FROM pg_stat_xact_user_tables WHERE relid = 'public.node'::regclass"
        a = w.su.execute(q).fetchone()[0]
        w.su.execute("SELECT b2_land_kinds(%s, %s, NULL, 'five')", (ALL, st))
        return int(w.su.execute(q).fetchone()[0] - a)
