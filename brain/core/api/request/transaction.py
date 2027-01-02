"""The road to the database. There is no other."""

import contextlib
import threading

from core.api.request import pool, refusal, time_limit
from core.api.request.forms import Caller
from shared import postgres

HERE = threading.local()    # .open: a write is open on this thread

# Two settings of PostgreSQL go with it, in the same question, so they cost no time. lock_timeout: whoever waits for the write of
# another hears "busy" before the time of the request is over. jit: to compile a statement takes longer than any of ours runs.
BEGIN = """
SELECT core_act_as(account => %s, through => %s, at_group => %s, until => %s, fresh => %s, session => %s, automation => %s,
                   acts_for => %s, by_grant => %s, program => %s, tool => %s, only_look => %s, site => %s),
       set_config('lock_timeout', %s, true) AS lock_timeout, set_config('jit', 'off', true) AS jit"""


def must_have_none():
    """Said by whoever opens a write, or waits for that of another thread: one that is open here holds the connection the other may need."""
    if getattr(HERE, "open", False): raise RuntimeError("one write inside another: hand the open one on")


@contextlib.contextmanager
def as_caller(caller: Caller):
    """Opens a write as this Account. All inside it sees with that Account's eyes; at the end all of it is written, or nothing."""
    must_have_none()
    HERE.open = True
    try:
        with pool.take_connection() as connection, on_connection(connection, caller) as base: yield base
    except postgres.Error as error: raise _also(caller, refusal.from_database(error)) from error
    except refusal.Refusal as no: raise _also(caller, no)
    finally: HERE.open = False


@contextlib.contextmanager
def on_connection(connection, caller: Caller):
    """The same on a connection that is not of the pool: changes/listener.py has one of its own."""
    with connection.transaction():
        base = Base(connection)
        base.execute(BEGIN, (*caller, "%dms" % max(1, (time_limit.time_left() - 1) * 1000)))    # Caller has its fields in this order
        yield base


class Base:
    """The open write."""

    def __init__(self, connection): self._connection = connection

    def execute(self, sql: str, values: tuple = ()) -> list:
        """The rows, each read by place or by name, so no two columns may have one name. After a refusal nothing more can be done in this write."""
        try: return self._connection.execute(sql, values).fetchall()
        except postgres.Error as error: raise refusal.from_database(error) from error


def _also(caller, no):
    """A program sees less than its person, so "not there" may mean that it was not let see it."""
    if no.why == "not_found" and caller.through in ("program", "job"):
        no.say = "%s Or it was not given to you: ask the person." % no.say
    return no
