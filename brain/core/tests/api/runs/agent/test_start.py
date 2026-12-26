"""Who the agent works for: nobody unless named, never the operator, and one set of threads per named person."""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.api.runs.agent import start

OPERATOR = "00000000-0000-0000-0000-0000000000aa"
PERSON = "00000000-0000-0000-0000-0000000000bb"
CORE = SimpleNamespace(seedkeys=SimpleNamespace(OPERATOR=OPERATOR), changes=SimpleNamespace(subscribe=lambda fn: None))


class StartTest(unittest.TestCase):
    def run_with(self, people):
        with patch.dict(os.environ, {"LIVE_AGENT_PEOPLE": people, "BRAIN_OPERATOR": OPERATOR}), patch("core.api.runs.agent.start.threading.Thread") as thread:
            try:
                start.start(CORE)
            finally:
                self.threads = thread.call_count
            return start.session_workers()

    def test_off_by_default(self):
        self.assertEqual((self.run_with(""), self.threads), ({}, 0))

    def test_one_person(self):
        self.assertEqual(self.run_with(PERSON), {PERSON: start.SESSION_TOOLS})
        self.assertEqual(self.threads, 4)   # live notes, web updates, chat, and the one pool for tasks

    def test_refused(self):
        for people in (OPERATOR, "someone"):
            with self.subTest(people=people), self.assertRaises(ValueError):
                self.run_with(people)
            self.assertEqual(self.threads, 0)
        with patch("core.api.runs.agent.start.set", lambda xs: list(dict.fromkeys(xs)), create=True):   # in the order given: the bad entry after PERSON
            with self.subTest(people=PERSON + " someone"), self.assertRaises(ValueError):
                self.run_with(PERSON + " someone")
            self.assertEqual(self.threads, 0)
        with patch.dict(os.environ, {"LIVE_AGENT_PEOPLE": PERSON, "BRAIN_OPERATOR": ""}), self.assertRaises(ValueError):
            start.session_workers()   # no operator, so no worker and nobody to serve


if __name__ == "__main__":
    unittest.main()
