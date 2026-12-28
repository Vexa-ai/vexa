"""The broker's sight of one of a person's own records, given for a connect and taken back when the connect fails.

A key or an OAuth app is connected through the broker, which must read the person's record of it: the person's `see` link from the
broker's identity onto that record. When the connect fails, the link this try added is taken back. A taking back that fails is
never swallowed: the person is told the broker may still see the record, a row is left in sight_due (sql/work/broker-sight.sql),
and the worker's withdraw_pass takes it back, across restarts, until the link is gone."""

from core.api.connections import calls
from core.api.records import batch
from core.api.request import errors
from core.api.request import transaction

PASS_MOST = 100         # rows one pass takes; the rest wait for the next connections pass
MAY_STILL_SEE = "We couldn't yet take back the broker's access to this record; we'll keep trying."   # told when withdraw failed
SEES_SQL = "SELECT EXISTS (SELECT 1 FROM link WHERE src = %s AND dst = %s AND kind = 2 AND (until IS NULL OR until > now()))"


def give(me, broker_id, rid):
    """the broker may read this one record from here on, and nothing more; errors.Fail when it could not be written"""
    batch.write(me, [{"op": "link", "src": broker_id, "dst": rid, "kind": "see"}])


def withdraw(me, broker_id, rid):
    """take the broker's sight of the record back now -> True when gone; False when it failed, and a row asks the worker to try
    again (when even that row could not be written, the log says so: the person is told either way)"""
    try:
        batch.write(me, [{"op": "unlink", "src": broker_id, "dst": rid, "kind": "see"}])
        return True
    except errors.Fail as e:
        why = type(e).__name__
    try:
        with transaction.tx(me) as c: c.execute("SELECT core_sight_due_add(%s, %s)", (broker_id, rid))
        print("broker sight: a record's sight not taken back (%s); the worker tries again" % why, flush=True)
    except Exception as e:
        print("broker sight: a record's sight not taken back (%s), and not kept for the worker (%s)" % (why, type(e).__name__), flush=True)
    return False


def after_failure(me, broker_id, rid, had):
    """a connect try failed: the sight it gave is taken back (one given before the try stays) -> what the person is told besides"""
    return "" if had or withdraw(me, broker_id, rid) else " " + MAY_STILL_SEE


def keep(me, broker_id, rid):
    """a connect went through: the broker keeps its sight, and a taking back still waiting for this record is dropped. A fault is
    logged: the worker would then take back the sight of a connected record, and the person connects again"""
    try:
        with transaction.tx(me) as c: c.execute("SELECT core_sight_due_keep(%s, %s)", (broker_id, rid))
    except Exception as e:
        print("broker sight: a waiting taking back not dropped after a connect (%s)" % type(e).__name__, flush=True)


def withdraw_pass():
    """the worker's pass: each kept sight whose time came is taken back as its person; a link already gone (taken back, or gone with
    its record) ends its row too. One that fails again waits a minute in its row. -> {"done": n, "left": n}"""
    op = calls._operator()
    if not op: return {"done": 0, "left": 0}
    with transaction.tx(str(op)) as c:
        rows = [tuple(str(x) for x in r) for r in c.execute("SELECT person, broker, record FROM core_sight_due_take(%s)", (PASS_MOST,)).fetchall()]
    done = 0
    for person, broker_id, rid in rows:
        try:
            if sees(person, broker_id, rid): batch.write(person, [{"op": "unlink", "src": broker_id, "dst": rid, "kind": "see"}])
            with transaction.tx(str(op)) as c: c.execute("SELECT core_sight_due_done(%s, %s, %s)", (person, broker_id, rid))
            done += 1
        except Exception as e:
            print("broker sight: a kept sight not taken back (%s); tried again in a minute" % type(e).__name__, flush=True)
    return {"done": done, "left": len(rows) - done}


def sees(me, broker_id, rid):
    """the broker holds a live `see` on this record of the person's (it was connected before, or a taking back waits)"""
    with transaction.tx(me) as c: return bool(c.execute(SEES_SQL, (broker_id, rid)).fetchone()[0])
