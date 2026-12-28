"""What sign-in keeps in the base, as the brain calls it, on a fresh base: a sign-out is seen by every other connection and lives no
longer than the longest session; what is used once is used once, from anywhere; an own delete is looked at when due and not after it
is closed; a person reaches none of the three. Invented people only.
  core/tests/run --only core/tests/api/signin/test_signin_rows.py"""

import datetime
import hashlib
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))   # core/tests: lib

import psycopg
from lib import As, Checks, app_conn, bootstrap, fid, finish, fresh_db

DB = "signin_rows"
su, here = fresh_db(DB)
there = app_conn(DB)                                  # another replica: its own connection
OP = bootstrap(DB, "operator@example.test")           # the brain's own identity
PERSON = fid(9701)
C = Checks()
now = datetime.datetime.now(datetime.timezone.utc)


def call(c, caller, sql, *args):
    with As(c, caller) as x: return x.execute(sql, args).fetchone()[0]


def refused(c, caller, sql, *args):
    try: call(c, caller, sql, *args)
    except psycopg.errors.InsufficientPrivilege: return True
    return False


def sha(v): return hashlib.sha256(v.encode()).hexdigest()


# ---- a sign-out ---------------------------------------------------------------------------------------------------------------
C.add("a sign-out ends the session", call(here, OP, "SELECT core_session_end(%s, %s)", "s-1", now + datetime.timedelta(hours=1)) is True)
C.add("another replica reads it as ended", call(there, OP, "SELECT core_session_ended(%s)", "s-1") is True)
C.add("...and a session not signed out as live", call(there, OP, "SELECT core_session_ended(%s)", "s-2") is False)
C.add("signing out again says it was ended already", call(there, OP, "SELECT core_session_end(%s, %s)", "s-1", now + datetime.timedelta(hours=1)) is False)
call(here, OP, "SELECT core_session_end(%s, %s)", "s-long", now + datetime.timedelta(days=400))
ends = su.execute("SELECT ends FROM session_end WHERE session = 's-long'").fetchone()[0]
C.add("no sign-out is kept past the longest session (90 days)", ends <= now + datetime.timedelta(days=90, minutes=5), ends)
C.add("a person can neither sign another out nor read who is", refused(here, PERSON, "SELECT core_session_end(%s, %s)", "s-3", now)
      and refused(here, PERSON, "SELECT core_session_ended(%s)", "s-1"))

# ---- used once ----------------------------------------------------------------------------------------------------------------
k = sha("a state that came back")
C.add("a state is used the first time", call(here, OP, "SELECT core_use_once(%s, %s)", k, now + datetime.timedelta(minutes=10)) is True)
C.add("...and never again, from any replica", call(there, OP, "SELECT core_use_once(%s, %s)", k, now + datetime.timedelta(minutes=10)) is False)
try: call(here, OP, "SELECT core_use_once(%s, %s)", "the value itself", now); raw = False
except psycopg.errors.CheckViolation: raw = True
C.add("only a hash is kept, never the value", raw)
C.add("a person cannot use one up", refused(here, PERSON, "SELECT core_use_once(%s, %s)", sha("x"), now))

# ---- an own delete ------------------------------------------------------------------------------------------------------------
start, later = sha("start-1"), sha("start-2")
call(here, OP, "SELECT core_own_delete_due(%s, %s, %s, NULL)::text", start, PERSON, now - datetime.timedelta(seconds=1))
call(here, OP, "SELECT core_own_delete_due(%s, %s, %s, NULL)::text", later, PERSON, now + datetime.timedelta(days=7))
with As(there, OP) as x: due = [r[0] for r in x.execute("SELECT start FROM core_own_deletes_due(10)")]
C.add("a delete whose days are over is looked at; one still waiting is not", due == [start], due)
C.add("the person's starts of the day are counted", call(here, OP, "SELECT n FROM core_own_delete_starts(%s)", PERSON) == 2)
call(here, OP, "SELECT core_own_delete_close(%s)::text", start)
with As(there, OP) as x: due = [r[0] for r in x.execute("SELECT start FROM core_own_deletes_due(10)")]
C.add("a closed delete is not looked at again", due == [], due)
call(here, OP, "SELECT core_own_delete_due(%s, %s, %s, NULL)::text", start, PERSON, now - datetime.timedelta(days=1))
with As(there, OP) as x: due = [r[0] for r in x.execute("SELECT start FROM core_own_deletes_due(10)")]
C.add("...even when its start comes again", due == [], due)
C.add("a person cannot read the queue of deletes", refused(here, PERSON, "SELECT core_own_delete_next()::text"))
finish("signin_rows", C, "sign-out, used once and own delete rows, as the brain and as a person")
