"""Live notes against stand-ins: which profile is used, when a job is claimed, what one meeting sends and says."""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.api.runs.agent.live_notes import Listener, LiveHarness
from core.api.runs.agent_answers import selection

MODEL = "claude-sonnet-4-6"


def profile(role, model=MODEL, person="me"):
    return {"by":person,"body":{"kind":"ModelProfile","role":role,"model":model,"connection":"key"}}


class LiveTest(unittest.TestCase):
    def test_select(self):
        default, role = profile("default", "other"), profile("meetings")
        self.assertEqual(selection([default, role], "me", "meetings"), ("key", MODEL))
        self.assertEqual(selection([default, profile("meetings", person="else")], "me", "meetings"), ("key", "other"))
        self.assertIsNone(selection([default, role, role], "me", "meetings"))

    @patch("core.api.runs.agent.live_notes.signed")
    def test_auto_claim(self, send):
        keys = SimpleNamespace(sid=lambda name: "group", space_key_id=lambda g,k: k)
        session = SimpleNamespace(new_session=lambda me: "new")
        core = SimpleNamespace(seedkeys=keys, toolsession=session, worker=object())
        listener = Listener(core, "me")
        listener.bind = lambda *args: None
        listener.get = lambda mid: {"body":{"kind":"Meeting","status":"active"}}
        listener.owns = lambda tid: True
        claimed = []
        listener.call = lambda tool, **kw: claimed.append(tool) or {"rev": 2}
        job = {"id":"vexa_follow:7", "at":"2026-01-01T10:00:00Z", "rev":1,
               "body":{"kind":"AgentJob","role":"meetings","intent":"listen","stage":"waiting","vexa_id":7}}
        listener.start_job(dict(job, id="other"), ("key", MODEL))
        send.assert_not_called()
        send.return_value = {"ready":False}
        listener.start_job(job, ("key", MODEL))
        self.assertEqual(claimed, [])
        send.return_value = {"ready":True,"model":MODEL}
        with patch("core.api.runs.agent.live_notes.threading.Thread") as thread:
            listener.start_job(job, ("key", MODEL))
            self.assertEqual(claimed, ["claim_agent_job"])
            self.assertEqual(thread.call_args.kwargs["args"][5].model, MODEL)
            thread.return_value.start.assert_called_once()

    @patch("core.api.runs.agent.live_notes.time.sleep")
    def test_live(self, sleep):
        sent, beats, end = [], [], []
        def send(**args):
            sent.append(args)
            return {"usage":{"model": MODEL, "input_tokens":42, "output_tokens":5, "micro_usd":201},
                    "content":[{"text":"Decision recorded"}]}
        h = LiveHarness(send, MODEL)
        statuses = iter(["active"] * 4 + ["ended"])
        pages = iter([[], ["one"], ["one"], ["one corrected", "two"]])
        listener = Listener(SimpleNamespace(core_setting=lambda k: True), "me")
        listener.bind = lambda session: None
        listener.get = lambda mid: {"body":{"status":next(statuses)}}
        listener.profile = lambda: ("key", MODEL)
        listener.owns = lambda tid: True
        def call(tool, **kw):
            if tool == "read_transcript":
                return {"items":[{"text":t} for t in next(pages)], "after":0}
            if tool == "job_beat":
                beats.append(kw["said"])
                return {"rev":kw["rev"]+1}
            end.append(tool)
        listener.call = call
        listener.listen("session","job","meeting","transcript",1,h,("key", MODEL))
        self.assertEqual(end, ["finish_agent_job"])
        self.assertEqual(len(sent), 2)
        self.assertIn("Waiting for speech", beats[0])
        self.assertIn(MODEL, beats[-1])
        self.assertIn("84 in / 10 out", beats[-1])
        self.assertIn("Decision recorded", beats[-1])
        self.assertIn("one corrected", sent[-1]["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
