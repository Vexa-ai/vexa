"""Work that was promised to somebody is tried until it is done, and when it cannot be done, the log says so."""

import threading
import time
import unittest
from unittest import mock

from core.api.request import again, fault, outside


class Again(unittest.TestCase):
    def setUp(self):
        self.said, self.tried, self.over = [], 0, threading.Event()
        self.enterContext(mock.patch.object(again, "FIRST", 0.01))
        self.enterContext(mock.patch.object(fault, "say_fault", lambda part, error, request: self.said.append(type(error).__name__)))
        outside.use(outside.Outside(clock=time.time))

    def later(self, do, seconds=20): again.do_later({"part": "test", "key": "anna", "do": do, "until": time.time() + seconds})

    def test_it_is_tried_until_it_is_done(self):
        def do():
            self.tried += 1
            if self.tried == 1: raise KeyError
            if self.tried == 3: self.over.set()
            return self.tried == 3
        self.later(do)
        self.assertTrue(self.over.wait(5))
        time.sleep(0.1)
        self.assertEqual((self.tried, self.said, again.KEPT), (3, ["KeyError"], {}))

    def test_the_log_says_that_it_was_given_up(self):
        self.later(lambda: False, seconds=0.03)
        until = time.time() + 5
        while again.KEPT and time.time() < until: time.sleep(0.01)
        self.assertEqual((self.said, again.KEPT), (["TimeoutError"], {}))


if __name__ == "__main__": unittest.main()
