"""A web update runs only for the exact request the person's browser signed, and saves only findings with sources."""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.api.runs.agent.research import Research
from core.api.runs.agent_answers import selection

MODEL = "claude-sonnet-4-6"


class WebTest(unittest.TestCase):
    @patch("core.api.runs.agent.research.signed")
    def test_browser_only(self, send):
        core = SimpleNamespace(
            mcp=SimpleNamespace(declared=lambda p: {"request_web_update": ({"id":"tool"},)}),
            seedkeys=SimpleNamespace(key_id=lambda person, k: k),
            toolsession=SimpleNamespace(input_key_text=lambda t, r: ":".join(r["args"]),
                                        new_session=lambda me: "session"),
            session_submission=lambda me, name, args, at: args["prompt"] + str(at),
            core_setting=lambda k: True, worker=object())
        r = Research(core, "me")
        r.bind = lambda *a: None
        r.get = lambda node: {"can_change":True}
        r.profile = lambda: ("connection", MODEL)
        tools = []
        r.call = lambda tool, **kw: tools.append((tool, kw)) or {"rev":kw["rev"]+1}
        b = dict(kind="AgentJob", role="web_research", stage="waiting", intent="update",
                 about="page", request="request", how="prompt", submission="100.prompt100")
        job = dict(id="page:request", by="me", rev=1, body=b)
        for changes in (dict(id="copy"), dict(by="other"), dict(rev=2), dict(body=dict(b, how="changed"))):
            r.update(dict(job, **changes))
        self.assertFalse(tools)
        send.return_value = {"usage":dict(model=MODEL, searches=1, input_tokens=20, output_tokens=5,
                                           micro_usd=10135),
                             "content":[dict(text="Evidence", sources=["https://example.org"])]}
        r.update(job)
        self.assertEqual(send.call_args.kwargs["messages"], [{"role":"user","content":"prompt"}])
        self.assertEqual([x[0] for x in tools], ["claim_agent_job","job_beat","save_web_update","finish_agent_job"])
        self.assertEqual(tools[2][1]["findings"], "Evidence\nhttps://example.org")
        tools.clear()
        send.return_value["content"] = []
        r.update(job)
        self.assertEqual(tools[-1][0], "fail_agent_job")
        self.assertNotIn("save_web_update", [x[0] for x in tools])

    def test_a_half_filled_profile_of_another_role(self):
        def profile(role, model):
            return dict(by="me", body=dict(kind="ModelProfile", role=role, connection="connection", model=model))
        self.assertEqual(selection([profile("research", MODEL), profile("default", "")], "me", "research"), ("connection", MODEL))
        self.assertIsNone(selection([profile("research", ""), profile("default", MODEL)], "me", "research"))

    def test_a_submission_without_its_proof(self):
        core = SimpleNamespace(mcp=SimpleNamespace(declared=lambda p: {"request_web_update": ({"id":"tool"},)}),
                               session_submission=lambda me, name, args, at: "expected")
        b = dict(kind="AgentJob", role="web_research", stage="waiting", intent="update",
                 about="page", request="request", how="prompt", submission="100")
        for body in (b, dict(b, submission="100.\u00e9"), {k: v for k, v in dict(b, submission="100.x").items() if k != "about"}):
            with self.subTest(body=body), self.assertNoLogs(level="WARNING"):
                self.assertFalse(Research(core, "me").valid(dict(id="page:request", by="me", rev=1, body=body)))



if __name__ == "__main__":
    unittest.main()
