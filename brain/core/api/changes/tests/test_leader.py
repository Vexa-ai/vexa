"""Never two that lead: only on a connection of one's own, and no longer than the database was heard from."""

import time
import types
import unittest
from unittest import mock

from core.api.changes import leader, listener
from core.api.request.refusal import Refusal

NUMBERED = leader._numbered     # the real one


class StandInConnection:
    """A connection to a database where one lock may be free. `lent`: a pooler gives the next question to somebody else's connection."""

    def __init__(self, free=True): self.free, self.lent, self.numbered = free, False, 0

    def execute(self, sql, values):
        if "set_config" in sql: return None
        ours = not self.lent
        answer = (self.free if "pg_try_advisory_lock" in sql else True) if ours else None
        return types.SimpleNamespace(fetchall=lambda: [(ours, answer)])


class Leader(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(listener, "listen"))
        self.enterContext(mock.patch.object(leader, "_numbered", self.numbered))
        self.enterContext(mock.patch.dict(leader.STATE, marked=None, leads=False, sure=0.0, tried=0.0, lent=False, no_room=0.0))

    def numbered(self, connection):
        connection.numbered += 1
        return 0

    def test_it_leads_while_it_holds_the_lock(self):
        connection = StandInConnection()
        self.assertFalse(leader.lead())
        leader._hold(connection)
        self.assertTrue(leader.lead())
        leader._hold(connection)
        self.assertEqual(connection.numbered, 1)
        leader._hold(None)
        self.assertFalse(leader.lead())

    def test_another_has_it(self):
        connection = StandInConnection(free=False)
        leader._hold(connection)
        leader._hold(connection)
        self.assertEqual((leader.lead(), connection.numbered), (False, 0))

    def test_silence_is_no_lead(self):
        leader._hold(StandInConnection())
        with mock.patch.object(leader, "SURE_FOR", 0.01):
            time.sleep(0.02)
            self.assertFalse(leader.lead())

    def test_a_lent_connection_never_leads_again(self):
        connection = StandInConnection()
        leader._hold(connection)
        connection.lent = True
        leader._hold(connection)
        connection.lent = False
        leader._hold(connection)
        self.assertFalse(leader.lead())

    def test_a_full_disk_ends_no_listening(self):
        """What was seen: the listener broke at each look, so each copy said that it was not ready, and nobody could read either."""
        for code, goes_on in (("53100", True), ("57P01", False)):
            cause = Exception()
            cause.sqlstate = code
            no = Refusal(503, "busy")
            no.__cause__ = cause
            with self.subTest(code), mock.patch.object(leader, "_numbered", NUMBERED), mock.patch.object(leader, "on_connection", side_effect=no):
                leader.STATE.update(marked=None, leads=False, no_room=0.0)
                connection = StandInConnection()
                leader._hold(connection)
                if goes_on:
                    leader._hold(connection)
                    self.assertTrue(leader.lead())
                else:
                    with self.assertRaises(Refusal): leader._hold(connection)


if __name__ == "__main__": unittest.main()
