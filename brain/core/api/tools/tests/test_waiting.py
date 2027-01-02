"""A part that could not be read says so. Nobody is told «nothing waits» when it is not known."""

import unittest
from unittest import mock

from core.api.request.forms import Caller
from core.api.request.refusal import Refusal
from core.api.tools import waiting

ANNA = Caller("00000000-0000-4000-8000-0000000000a1", "browser")
PLANS = {"waiting:plans": {"title": "Plans", "kind": "Plan", "where": {"op": "eq", "args": [{"op": "get", "args": ["record.state"]}, "open"]}},
         "waiting:odd": {}}


class Waiting(unittest.TestCase):
    def test_one_that_fails_does_not_hold_up_the_others(self):
        def busy(caller, me): raise Refusal(503, "busy")
        def nothing(caller, me): return [], False
        with mock.patch.multiple(waiting, _in_person=lambda caller: True, _failed=nothing, _invited=busy, _stopped=nothing, _going=nothing, _described=lambda *a: ([{"id": "p"}], False)), \
                mock.patch.object(waiting.whoami, "who_am_i", lambda caller: {"groups": [], "keeps_all": False}), \
                mock.patch.object(waiting.in_force, "declared", lambda: PLANS):
            parts = {part["name"]: part for part in waiting.waiting_for(ANNA)}
        self.assertTrue(parts["invited"]["unread"])
        self.assertNotIn("nodes", parts["invited"])
        self.assertEqual((parts["failed"]["nodes"], parts["plans"]["nodes"]), ([], [{"id": "p"}]))
        self.assertEqual(parts["odd"]["title"], "odd")


if __name__ == "__main__": unittest.main()
