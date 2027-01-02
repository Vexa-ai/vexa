"""Which statements of the database took the time?"""
import os
import time

from shared import postgres

SLOWEST = """SELECT round(total_exec_time::numeric, 1)::float8, calls, left(regexp_replace(query, '\\s+', ' ', 'g'), 160)
    FROM pg_stat_statements WHERE query NOT LIKE '%pg_stat_%' ORDER BY total_exec_time DESC LIMIT 6"""
# what ran less often than the writes is the Brain's own work beside them, such as its look for changes
OF_EACH = "SELECT coalesce(sum(calls), 0)::float8 FROM pg_stat_statements WHERE toplevel AND calls >= %s AND query NOT LIKE '%%pg_stat_%%'"


class Statements:
    def __init__(self):
        self.c = postgres.connect(os.environ["MIGRATE_DSN"])
        self.c.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")

    def of(self, act, times):
        """Does `act`, which is `times` writes -> (what it gave, how many statements each write took, the slowest ones, with those inside functions)"""
        self.c.execute("SELECT pg_stat_statements_reset()")
        gave = act()
        time.sleep(1.5)                         # a session hands its counts over about once a second
        each = self.c.execute(OF_EACH, (times,)).fetchone()[0] / times
        return gave, round(each, 1), [{"ms": ms, "calls": calls, "statement": text} for ms, calls, text in self.c.execute(SLOWEST).fetchall()]
