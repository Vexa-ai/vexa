"""Many need the Settings in one moment: one asks, the others take the answer. None of them waits for ever, and none takes what stood there before a change."""

import contextlib
import threading
import time
import unittest
from unittest import mock

from core.api.nodes import settings
from core.api.request import time_limit, transaction
from core.api.request.refusal import Refusal


class KeptSettings(unittest.TestCase):
    def setUp(self):
        settings.forget()
        self.addCleanup(settings.forget)
        self.asked, self.answers, self.set, self.goes_on = 0, [], "old", threading.Event()
        self.enterContext(mock.patch.object(settings, "as_caller", self.write))

    @contextlib.contextmanager
    def write(self, caller): yield self

    def execute(self, sql, values):
        """As the database: it reads what is set at that moment, and answers when the test lets it."""
        self.asked += 1
        value = self.set
        if not self.goes_on.wait(10): raise AssertionError("the test never let it go on")
        if value == "broken": raise Refusal(503, "busy")
        return [("page_most", value)]

    def needs(self, seconds=10):
        """One more thread that needs them."""
        def ask():
            time_limit.begin(seconds)
            try: self.answers.append(settings.values(fresh=True)["page_most"])
            except Refusal as no: self.answers.append(no.why)
        thread = threading.Thread(target=ask)
        thread.start()
        self.addCleanup(self.goes_on.set)
        return thread

    def until(self, asked):
        end = time.monotonic() + 5
        while self.asked < asked and time.monotonic() < end: time.sleep(0.001)
        time.sleep(0.05)            # so long, and whoever else would ask has asked
        self.assertEqual(self.asked, asked)

    def test_one_asks_and_all_have_the_answer(self):
        threads = [self.needs() for _ in range(20)]
        self.until(asked=1)
        self.goes_on.set()
        for thread in threads: thread.join(5)
        self.assertEqual((self.answers, self.asked), (["old"] * 20, 1))

    def test_when_the_one_who_asks_has_no_answer_the_next_one_asks(self):
        self.set = "broken"
        first = self.needs()
        self.until(asked=1)
        others = [self.needs() for _ in range(5)]
        self.set = "new"
        self.goes_on.set()
        for thread in (first, *others): thread.join(5)
        self.assertEqual((sorted(self.answers), self.asked), (["busy"] + ["new"] * 5, 2))

    def test_whoever_comes_after_a_change_never_has_what_was_asked_before_it(self):
        before = self.needs()
        self.until(asked=1)
        self.set = "new"
        settings.forget()
        after = self.needs()
        self.until(asked=2)
        self.goes_on.set()
        before.join(5), after.join(5)
        self.assertEqual((sorted(self.answers), settings.values(fresh=True), settings.values()), (["new", "old"], {"page_most": "new"}, {"page_most": "new"}))

    def test_a_write_finds_inside_what_was_asked_for_it_although_one_was_set_meanwhile(self):
        """Inside it no question may be asked: without them there the write would be a fault, and undone."""
        self.enterContext(mock.patch.object(settings, "_KEPT", settings.Memory(60)))
        before = self.needs()
        self.until(asked=1)
        settings.forget()
        self.goes_on.set()
        before.join(5)
        self.enterContext(mock.patch.object(transaction.HERE, "open", True, create=True))
        self.assertEqual(settings.values(), {"page_most": "old"})
        with self.assertRaises(RuntimeError): settings.values(fresh=True)               # and it never waits for another thread

    def test_a_change_that_is_heard_while_they_are_asked_for_the_first_time_counts(self):
        group = "00000000-0000-0000-0000-0000000000a1"
        first = threading.Thread(target=settings.values, args=(group, True))
        first.start()
        self.addCleanup(self.goes_on.set)
        self.until(asked=1)
        self.set = "new"
        settings.heard({group})
        self.goes_on.set()
        first.join(5)
        self.assertEqual(settings.values(group, fresh=True), {"page_most": "new"})

    def test_whoever_waits_does_so_no_longer_than_their_request_has_left(self):
        self.needs()
        self.until(asked=1)
        self.needs(seconds=0.1).join(5)
        self.assertEqual((self.answers, self.asked), (["busy"], 1))


if __name__ == "__main__": unittest.main()
