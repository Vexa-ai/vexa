"""Whoever waits hears of a change that came at any moment, is answered once, holds no thread, and is let go at the end."""

import contextlib
import threading
import time
import unittest
from unittest import mock

from core.api.changes import wait
from core.api.request import time_limit
from core.api.request.refusal import Refusal

NODE, OTHER = "00000000-0000-0000-0000-0000000000e1", "00000000-0000-0000-0000-0000000000e2"


def answer_of(waits):
    """What the server would be given; the test stands still for it."""
    done, came = threading.Event(), []
    waits.hand_over(lambda value: (came.append(value), done.set()))
    if not done.wait(30): raise AssertionError("nobody answered")
    if isinstance(came[0], Refusal): raise came[0]
    return came[0]


class Wait(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(wait, "_follow"))               # no listener: the test says what changed
        self.enterContext(mock.patch.object(wait, "TURN", 0.01))
        self.there, self.looked = None, 0
        self.addCleanup(lambda: self.assertEqual((wait.WAITING, wait.BY_NODE), (set(), {})))

    def look(self):
        self.looked += 1
        if isinstance(self.there, Exception): raise self.there
        return self.there

    def until_looked(self):
        while not self.looked: time.sleep(0.001)
        time.sleep(0.02)

    def test_what_is_there_already_is_answered_at_once(self):
        self.there = "new"
        self.assertEqual(answer_of(wait.wait_for_change([NODE], 20, self.look)), "new")

    def test_a_change_wakes_only_whoever_waits_for_it(self):
        answers = []
        wait.wait_for_change([NODE], 20, self.look).then(str.upper).hand_over(answers.append)
        self.until_looked()
        self.there = "new"
        wait._wake({OTHER})
        time.sleep(0.05)
        self.assertEqual((answers, self.looked), ([], 1))
        wait._wake({NODE})
        time.sleep(0.1)
        self.assertEqual((answers, self.looked), (["NEW"], 2))

    def test_a_change_during_the_look_is_not_lost(self):
        """It came after the look read the database and before it was over."""
        def look():
            self.looked += 1
            if self.looked == 1:
                wait._wake(None)
                return None
            return "new"
        self.assertEqual(answer_of(wait.wait_for_change(None, 20, look)), "new")

    def test_the_end_looks_once_more_and_says_what_was_agreed(self):
        ended = []
        waits = wait.wait_for_change([NODE], 0.1, self.look).otherwise("nothing").then(lambda value: [value]).at_end(lambda: ended.append(1))
        self.assertEqual((answer_of(waits), self.looked), (["nothing"], 2))
        time.sleep(0.02)
        self.assertEqual(ended, [1])

    def test_a_refusal_is_an_answer_and_a_fault_tells_nothing(self):
        self.there = Refusal(404, "not_found")
        with self.assertRaises(Refusal) as said: answer_of(wait.wait_for(self.look, 5))
        self.assertEqual(said.exception.why, "not_found")
        self.assertEqual(answer_of(wait.wait_for(self.look, 5).then(None, lambda no: no.why)), "not_found")
        refused_later = wait.wait_for(lambda: "new", 5).then(lambda value: self.look(), lambda no: "not its own")
        self.assertEqual(answer_of(refused_later.then(None, lambda no: no.why)), "not_found")
        self.there = KeyError("Anna")
        with self.assertRaises(Refusal) as said: answer_of(wait.wait_for(self.look, 5))
        self.assertNotIn("Anna", str(said.exception.answer()))

    def test_many_wait_on_few_threads_and_no_more_than_may(self):
        answers, before = [], threading.active_count()
        for _ in range(50): wait.wait_for_change([NODE], 20, self.look).hand_over(answers.append)
        with mock.patch.object(wait, "MOST", 50), self.assertRaises(Refusal): wait.wait_for_change([NODE], 20, self.look)
        self.assertLessEqual(threading.active_count() - before, 1 + wait.AT_ONCE)
        while self.looked < 50: time.sleep(0.001)
        self.there = "new"
        wait._wake(None)
        time.sleep(0.3)
        self.assertEqual(answers, ["new"] * 50)

    def test_a_thread_that_cannot_begin_leaves_nobody_waiting(self):
        """Not whoever came at that moment, and nobody after them."""
        for name in ("waits", "look"):
            with self.subTest(name): self.nobody_is_left_when_it_fails_once(name)

    def nobody_is_left_when_it_fails_once(self, name):
        wait._few.cache_clear()
        wait.LOOKS_ROUND.clear()
        begin, failed = threading.Thread.start, []

        def fails_once(thread):
            if thread.name.startswith(name) and not failed:
                failed.append(name)
                raise RuntimeError("can't start new thread")
            begin(thread)

        with mock.patch.object(threading.Thread, "start", fails_once):
            with contextlib.suppress(Refusal): self.assertEqual(answer_of(wait.wait_for(self.look, 0.05).otherwise("nothing")), "nothing")
            self.assertEqual((answer_of(wait.wait_for(self.look, 0.05).otherwise("nothing")), failed), ("nothing", [name]))

    def test_a_process_that_stops_answers_everybody(self):
        answers = []
        wait.wait_for_change([NODE], 20, self.look).otherwise("nothing").hand_over(answers.append)
        self.until_looked()
        with mock.patch.object(time_limit, "STOPPING", True): time.sleep(0.1)
        self.assertEqual(answers, ["nothing"])


if __name__ == "__main__": unittest.main()
