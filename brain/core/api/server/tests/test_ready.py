"""When is a process taken out: one that should be, or one that should not, and people are stopped."""

import contextlib
import threading
import time
import types
import unittest
from unittest import mock

from core.api.request import time_limit
from core.api.request.refusal import Refusal
from core.api.server import ready
from core.api.server.tests.stand_in import Server

FORM = ready._form


class Ready(Server):
    def setUp(self):
        super().setUp()
        self.heard, self.form = {"on": True, "heard": 0.1}, {"name": ready.FORM, "step": 5, "oldest_api": 3}
        for name, value in (("THIS_STEP", 4), ("listen", lambda: self.heard), ("_form", self.asked)): self.enterContext(mock.patch.object(ready, name, value))

    def asked(self):
        if self.form is None: raise Refusal(503, "busy")
        return types.SimpleNamespace(**self.form)

    def status(self): return self.ask("GET", "/readyz")[0]

    def test_ready(self):
        self.assertEqual(self.status(), 200)
        self.form["oldest_api"] = 4                             # the last one it still runs with
        self.assertEqual(self.status(), 200)

    def test_not_ready(self):
        good = dict(self.form)
        for form in (None, {**good, "name": "another"}, {**good, "step": 3}, {**good, "oldest_api": 5}):
            with self.subTest(form): self.form = form; self.assertEqual(self.status(), 503)
        self.form = good
        self.heard = {"on": False, "heard": None}
        self.assertEqual(self.status(), 503)

    def test_the_disk_is_slow(self):
        """The listener writes too and waits for the disk, for a minute at times. Whoever reads is answered all the while: so the process stays."""
        ready.FORM_KEPT.keep("form", "what was known before")
        self.heard = {"on": True, "heard": 9.0}
        self.assertEqual((self.status(), ready.FORM_KEPT.get("form")), (200, None))     # and that came from the database now, not from what was known
        self.form = None                                        # it does not answer a reader either
        self.assertEqual(self.status(), 503)

    def test_two_hundred_people_at_once_take_nobody_out(self):
        """The cluster waits a second for the answer. The question for the form stands in the same queue as everybody, and takes longer than that."""
        free, news = threading.Event(), types.SimpleNamespace(**{**self.form, "step": 6})
        def queue(_):
            free.wait(5)
            return contextlib.nullcontext(types.SimpleNamespace(execute=lambda sql: [news]))
        ready.FORM_KEPT.keep("form", self.asked())
        with mock.patch.object(ready, "_form", FORM), mock.patch.object(ready, "as_caller", queue):
            began = time.monotonic()
            self.assertEqual((self.status(), self.status(), time.monotonic() - began < 1), (200, 200, True))
            free.set()
            until = time.monotonic() + 5
            while ready.FORM_KEPT.get("form") is not news and time.monotonic() < until: time.sleep(0.01)
            self.assertIs(ready.FORM_KEPT.get("form"), news)        # a release is seen all the same
        for kept in (ready.FORM_KEPT, ready.FORM_ASKED): kept.forget("form")

    def test_told_to_stop(self):
        with mock.patch.object(time_limit, "STOPPING", True): self.assertIsNotNone(ready.ready()["error"])


if __name__ == "__main__": unittest.main()
