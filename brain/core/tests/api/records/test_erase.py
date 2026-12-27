"""One erase of a person at a time: only the erase that made the stop takes it back, a stop left by an erase that died ends by itself, and an
erase that lost its stop erases nothing. The database's facts and the broker are stand-ins; with BRAIN_DSN set, the reading of the stop also
runs on a fact table of its own there.
  python3 core/tests/api/records/test_erase.py"""

import contextlib
import io
import os
import sys
import types

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import erase
from core.tests import client

C = client.Checks()
ME = "11111111-1111-4111-8111-111111111111"
NOW, FACTS, DID, BROKEN, LOGS = [0.0], [], [], set(), []      # FACTS: (op, when), a fact's id is its place


class Db:
    """what the person's stop does in the database (core/sql/records/erase.sql core_erase_stop), and how it is read"""
    def execute(s, sql, args=None):
        stands = bool(FACTS) and FACTS[-1][0] == "begin"
        if "pg_advisory_xact_lock" in sql: s.r = None
        elif sql == erase.LAST_STOP: s.r = (len(FACTS), stands, NOW[0] - FACTS[-1][1], False) if FACTS else None   # never held here
        elif "core_erase_stop(true)" in sql:
            s.r = (not stands and "erased" not in DID,)
            if s.r[0]: FACTS.append(("begin", NOW[0]))
        elif "core_erase_stop(false)" in sql:
            if "take back" in BROKEN: raise RuntimeError("the database went away")
            s.r = (stands,)
            if stands: FACTS.append(("resume", NOW[0]))
        else: raise AssertionError(sql)
        return s
    def fetchone(s): return s.r


def told(name, then=None):
    def f(person):
        DID.append(name)
        if name in BROKEN: raise RuntimeError("the broker refused")
        if then: then()
    return f


def run(): DID.append("erased"); return "receipt"


def fresh(*broken, hooks=None):
    FACTS.clear(); DID.clear(); BROKEN.clear(); BROKEN.update(broken); NOW[0] = 0.0
    erase.above = types.SimpleNamespace(hooks=types.SimpleNamespace(erase_hooks=told("hooks", hooks), erase_connections=told("connections")), hold=None)


def tried():
    """(the answer or the refusal's name, the log)"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try: r = erase.stopped_first(ME, run)
        except Exception as e: r = type(e).__name__
    LOGS.append(out.getvalue()); return r, LOGS[-1]


erase.transaction = types.SimpleNamespace(tx=lambda person: contextlib.nullcontext(Db()))
OLD = erase.STOP_MINUTES * 60 + 1

fresh(); r, log = tried()
C.add("an erase stops the person, ends what is theirs outside, then erases", r == "receipt" and FACTS == [("begin", 0.0)] and DID == ["hooks", "connections", "erased"], (r, FACTS, DID))
C.add("... and the log has its begin and its end", "stop 1 began" in log and "stop 1 done" in log, log)
DID[:] = ["erased"]; FACTS.clear(); r, _ = tried()
C.add("an erase of an erased person asks the broker nothing", DID == ["erased", "erased"], DID)

fresh("connections"); r, log = tried()
C.add("an erase that fails lets the person in again and says so", r == "RuntimeError" and FACTS[-1][0] == "resume" and "erased" not in DID and "failed" in log, (r, FACTS, log))
fresh("connections", "take back"); r, log = tried()
C.add("a stop that is not taken back is logged, and the first error goes on", r == "RuntimeError" and FACTS[-1][0] == "begin" and "stop 1 was not taken back" in log, (r, log))

fresh(); FACTS.append(("begin", 0.0)); NOW[0] = 60.0; r, _ = tried()
C.add("beside another erase nothing is done, and its stop stays", r == "UnderWay" and DID == [] and FACTS == [("begin", 0.0)], (r, DID, FACTS))
fresh(); FACTS.append(("begin", 0.0)); NOW[0] = OLD; r, log = tried()
C.add("the stop of an erase that died is made anew, logged, and the erase runs", r == "receipt" and [f[0] for f in FACTS] == ["begin", "resume", "begin"] and "stop 1 began and its erase did not end" in log and "stop 3 done" in log, (r, FACTS, log))

def slow(): NOW[0] = OLD
fresh(hooks=slow); r, _ = tried()
C.add("an erase whose stop has grown too old erases nothing and takes it back", r == "Outlasted" and "erased" not in DID and FACTS[-1][0] == "resume", (r, FACTS))
for left, want in ((erase.ERASE_MOST_S, "Outlasted"), (erase.ERASE_MOST_S + 1, "receipt")):
    def until(left=left): NOW[0] = erase.STOP_MINUTES * 60 - left
    fresh(hooks=until); r, _ = tried()
    C.add("with %d s left to its stop an erase %s" % (left, "runs" if want == "receipt" else "erases nothing"), r == want and ("erased" in DID) == (want == "receipt"), (r, DID))
C.add("an erase has longer than its transaction and the database's bound of one statement", erase.ERASE_MOST_S >= erase.time_bound.TX_MAX_S + 30, erase.ERASE_MOST_S)
def overtaken(): NOW[0] = OLD; FACTS.extend([("resume", OLD), ("begin", OLD)])
fresh(hooks=overtaken); r, _ = tried()
C.add("an erase whose stop another made anew erases nothing and leaves that stop", r == "Outlasted" and "erased" not in DID and FACTS[-1] == ("begin", OLD) and len(FACTS) == 3, (r, FACTS))
C.add("no line of the log names the person", len(LOGS) > 5 and not any(ME in x for x in LOGS), LOGS)

if os.environ.get("BRAIN_DSN"):
    import psycopg
    with psycopg.connect(os.environ["BRAIN_DSN"], autocommit=True) as db:
        db.execute("CREATE TEMP TABLE fact (node uuid, id bigserial, body jsonb, source text, at timestamptz NOT NULL DEFAULT now())")
        def read(*ops):
            """(whether the doors refuse the person, the latest stop) after these stops, each some minutes ago"""
            db.execute("DELETE FROM pg_temp.fact")
            for op, ago in ops:
                db.execute("INSERT INTO pg_temp.fact (node, body, source, at) VALUES (%s, jsonb_build_object('op', %s::text), 'erase', now() - make_interval(mins => %s))", (ME, op, ago))
            return db.execute("SELECT " + erase.STOPPED, (ME,)).fetchone()[0], db.execute(erase.LAST_STOP, (ME,)).fetchone()
        C.add("database: nobody stopped the person", read() == (False, None), read())
        s, last = read(("begin", 1))
        C.add("database: a fresh stop refuses, and is a minute old", s is True and last[1] is True and 59 < last[2] < 90, (s, last))
        s, last = read(("begin", 2), ("resume", 1))
        C.add("database: a stop taken back does not", s is False and last[1] is False, (s, last))
        s, last = read(("begin", erase.STOP_MINUTES + 1))
        C.add("database: a stop too old does not", s is False and last[1] is True and last[2] > erase.STOP_MINUTES * 60, (s, last))
        read(("begin", 1))
        with db.transaction():
            db.execute("SELECT pg_sleep(2)"); age = db.execute(erase.LAST_STOP, (ME,)).fetchone()[2]
            began = db.execute("SELECT extract(epoch FROM now() - at)::float8 FROM pg_temp.fact").fetchone()[0]
        C.add("database: the time a transaction waited counts in the stop's age", age - began >= 1.9, (age, began))
        db.execute("DROP TABLE pg_temp.fact")
else:
    print("no BRAIN_DSN: the reading of the stop on a database is not run")
C.done("erase")
