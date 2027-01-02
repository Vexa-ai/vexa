"""A place that is lost, or somebody who waits behind all who came later, would stop people."""

import contextlib
import threading
import time
import unittest
from unittest.mock import Mock

from core.api.request import outside, pool, time_limit
from core.api.request.pool import Pool
from core.api.request.refusal import Refusal
from shared import postgres


class Places(unittest.TestCase):
    def setUp(self): self.made, self.whole = [], True

    def make(self, seconds):
        if not self.whole: raise postgres.NoConnection("nobody there")
        self.made.append(Mock(idle=lambda: self.whole))
        return self.made[-1]

    def test_no_place_is_lost_when_the_database_goes_and_comes_back(self):
        pool = Pool(self.make, 1)
        with pool.connection(1): self.whole = False
        for _ in range(3):
            with self.assertRaises(postgres.NoConnection), pool.connection(1): pass
        self.whole = True
        for _ in range(3):
            with pool.connection(1) as one: self.assertIs(one, self.made[1])

    def test_a_database_that_started_anew_refuses_one_and_not_one_for_each_place(self):
        """It ended all its connections, and nobody notices before they ask. Whoever meets the first one that broke must not leave the others for those who come after."""
        pool, held = Pool(self.make, 4), []
        with contextlib.ExitStack() as all_at_once: held += [all_at_once.enter_context(pool.connection(1)) for _ in range(4)]
        for one in held: one.idle = lambda: False                       # all of them broke
        with pool.connection(1) as one: self.assertIn(one, held)
        with pool.connection(1) as one: self.assertNotIn(one, held)

    def test_who_asked_first_is_served_first_and_nobody_waits_past_their_time(self):
        pool, served = Pool(self.make, 1), []

        def ask(number):
            with pool.connection(5): served.append(number)
        with pool.connection(1):
            with self.assertRaises(Refusal), pool.connection(0.05): pass
            asking = [threading.Thread(target=ask, args=(number,)) for number in range(8)]
            for one in asking:
                one.start()
                time.sleep(0.02)
        for one in asking: one.join()
        self.assertEqual((served, len(self.made)), (list(range(8)), 1))

    def test_work_of_many_small_writes_waits_once_and_gives_its_place_back(self):
        places = Pool(self.make, 1)
        outside.use(outside.Outside(database=places))
        time_limit.begin()
        for fails in (True, False):
            with contextlib.suppress(KeyError), pool.keep_connection():
                with pool.keep_connection(): pass                       # one inside another lets go of nothing
                for _ in range(3):
                    with pool.take_connection() as one: self.assertIs(one, self.made[0])
                if fails: raise KeyError
        with pool.take_connection() as one, self.assertRaises(Refusal), places.connection(0.05): self.assertIs(one, self.made[0])


class Queue(unittest.TestCase):
    """Two hundred people on a small machine: a page that hangs for a minute is closed, and opened anew, and asks again."""

    def setUp(self):
        self.pool = Pool(lambda seconds: Mock(idle=lambda: True), 1)
        self.addCleanup(time_limit.in_the_queue, None)
        self.enterContext(self.pool.connection(1))                     # the one place is held all the while

    def waits(self, seconds, **how):
        """-> (what they hear, after how long)"""
        time_limit.in_the_queue(seconds, **how)
        began = time.monotonic()
        with self.assertRaises(Refusal) as no, self.pool.connection(1): pass
        return no.exception, time.monotonic() - began

    def test_all_waits_of_one_request_together_have_an_end(self):
        no, after = self.waits(0.2)
        self.assertEqual((no.why, 0.2 <= after < 0.9), ("busy", True))
        began = time.monotonic()                                        # the same request once more: it has nothing left
        with self.assertRaises(Refusal), self.pool.connection(1): pass
        self.assertLess(time.monotonic() - began, 0.1)
        self.assertGreaterEqual(self.waits(None)[1], 1)                 # the Worker waits as long as it has time

    def test_only_who_would_surely_wait_too_long_is_sent_away_at_once(self):
        for held, at_once in ((14, False), (16, True)):
            self.pool._held = held
            no, after = self.waits(0.3)
            self.assertEqual((after < 0.1, held <= no.again <= held * 4 / 3 + 1), (at_once, True), held)
            self.assertIn("in %d seconds" % no.again, no.say)

    def test_who_may_have_written_is_not_sent_away_between_two_writes(self):
        free = Pool(lambda seconds: Mock(idle=lambda: True), 1)
        time_limit.in_the_queue(0.1, first=True)
        with free.connection(1): pass
        self.pool._held = 100
        began = time.monotonic()
        with self.assertRaises(Refusal), self.pool.connection(0.5): pass
        self.assertGreaterEqual(time.monotonic() - began, 0.5)


if __name__ == "__main__": unittest.main()
