"""A harness turn: events pass on, `done` comes last, and the harness's stream is closed when nobody reads on."""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import unittest

from core.api.agent.model_loop import run_harness_turn


class Harness:
    def __init__(self):
        self.closed = False

    def run_turn(self, work, prompt, **kw):
        self.asked = (prompt, kw["model"])
        try:
            yield {"type": "done", "ok": True, "reply": "end"}
            yield {"type": "message-delta", "text": "late"}
        finally:
            self.closed = True


class TurnTest(unittest.TestCase):
    def test_done_is_last(self):
        harness = Harness()
        events = list(run_harness_turn(".", "prompt", harness, model="model"))
        self.assertEqual([e["type"] for e in events], ["message-delta", "done"])
        self.assertEqual(harness.asked, ("prompt", "model"))

    def test_stream_is_closed_early(self):
        harness = Harness()
        turn = run_harness_turn(".", "prompt", harness, model="model")
        next(turn)
        self.assertFalse(harness.closed)
        turn.close()
        self.assertTrue(harness.closed)


if __name__ == "__main__":
    unittest.main()
