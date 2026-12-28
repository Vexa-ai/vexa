"""Chat's own rules: what the model is shown of a record, and that a change is proposed, never made."""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.api.agent.chat import Dialogue
from core.api.agent.model_door import AgentRefused
from core.api.agent.model_loop import Proposal, model_loop, public_result
from core.api.agent.written import Written


class ChatTest(unittest.TestCase):
    def test_operational_fields_are_left_out(self):
        value = {"id": 1, "submission": "x", "body": json.dumps({"title": "t", "api_key": "x"}), "list": [{"token": "x", "a": 2}]}
        self.assertEqual(public_result(value), {"id": 1, "body": {"title": "t"}, "list": [{"a": 2}]})

    def loop(self, calls, rpc, proposal=lambda action: {"proposed": action}, consent=lambda: None):
        sent, steps = [], []
        def respond(*identity, **kw):
            sent.append(json.loads(json.dumps(kw["messages"])))
            if not calls:
                return {"stop_reason": "end_turn"}
            return {"stop_reason": "tool_use", "content": [dict(id="x", name="brain_mcp", input=calls.pop(0))]}
        core = SimpleNamespace(Fail=PermissionError, mcp=SimpleNamespace(unwrap=lambda name, args: (name, args)))
        with patch("core.api.agent.model_loop.signed", respond):
            answer = model_loop(core, (), {}, "prompt", lambda: None, consent, rpc, None, lambda data: None, steps,
                                proposal=proposal)
        return answer, steps, sent

    def test_a_change_is_proposed(self):
        def rpc(name=None, args=None):
            if name is None:
                return [{"name": "edit"}]
            raise Proposal({"name": name})
        answer, steps, sent = self.loop([dict(method="tools/call", name="edit", arguments={})], rpc)
        self.assertEqual((answer, steps, len(sent)), ({"proposed": {"name": "edit"}}, [], 1))

    def test_a_refused_read_goes_on(self):
        def rpc(name=None, args=None):
            if name is None:
                return [{"name": "read"}]
            raise PermissionError()
        answer, steps, sent = self.loop([dict(method="tools/call", name="read", arguments={})], rpc)
        self.assertEqual((answer, steps), ({"stop_reason": "end_turn"}, ["Unavailable"]))
        self.assertIn("Unavailable", sent[-1][-1]["content"][0]["content"])

    def test_a_long_result_is_cut(self):
        _, _, sent = self.loop([dict(method="tools/call", name="read", arguments={})],
                               lambda name=None, args=None: [{"name": "read"}] if name is None else {"text": "x" * 20000})
        content = sent[-1][-1]["content"][0]["content"]
        self.assertTrue(content.startswith("{") and content.endswith("]") and len(content) < 16300)
        self.assertIn("[truncated at 16000 characters: request fewer fields;", content)
        self.assertTrue(all(w in content[16000:] for w in ("get_node", "max_bytes", "body_from", "body_next", "one field in fields")), content[16000:])

    def test_a_refused_request_is_read_once(self):
        calls, tool = [], ["tool"]
        job = dict(id="request", by="me", rev=1, body=dict(kind="ChatRequest", stage="waiting", thread="t", prompt="p",
                                                           request="r", submission="100.forged"))
        def call_tool(person, tool, args, session):
            calls.append(tool)
            if tool == "find":
                return {"results": [{"id": "request"}]}
            if tool == "get_node":
                return job
            self.fail("a refused request was claimed")
        core = SimpleNamespace(
            AGENT=SimpleNamespace(), mcpauth=SimpleNamespace(AGENT="agent"), take_thread_state=lambda state: None,
            not_ended=lambda person: None, core_setting=lambda key: True,
            mcp=SimpleNamespace(call_tool=call_tool, declared=lambda person: calls.append("declared") or {"request_chat": ({"id": tool[0]},)}),
            session_submission=lambda person, tool, args, at: "expected",
            toolsession=SimpleNamespace(input_key_text=lambda tool, values: "key"),
            seedkeys=SimpleNamespace(key_id=lambda person, key: "request"))
        class Stop(Exception):
            pass
        looks = iter((None, "tool-2", Stop()))
        def sleep(seconds):
            look = next(looks)
            if isinstance(look, Exception):
                raise look
            if look:
                tool[0] = look
        with patch("core.api.agent.chat.time.sleep", sleep), self.assertRaises(Stop):
            Dialogue(core, "me").poll(Written(SimpleNamespace(subscribe=lambda fn: None, up=lambda: False), "me"))   # nothing names a change: the tools read at every turn
        self.assertEqual(calls, ["find", "get_node", "declared", "declared",   # refused, under the tools read then
                                 "declared",                                  # not read again: at most one look every SLOW_S while the listener is down
                                 "declared", "find", "get_node", "declared", "declared"])   # read again once the request tool changed

    def test_a_submission_without_its_proof(self):
        core = SimpleNamespace(mcp=SimpleNamespace(declared=lambda person: {"request_chat": ({"id": "tool"},)}),
                               session_submission=lambda person, tool, args, at: "expected")
        b = dict(kind="ChatRequest", stage="waiting", thread="t", prompt="p", request="r", submission="100")
        for body in (b, dict(b, submission="100.\u00e9"), {k: v for k, v in dict(b, submission="100.x").items() if k != "prompt"}):
            with self.subTest(body=body):
                self.assertFalse(Dialogue(core, "me").valid(dict(id="request", by="me", rev=1, body=body)))

    def test_consent_is_read_before_each_tool(self):
        def consent():
            raise AgentRefused("changed")
        with self.assertRaises(AgentRefused):
            self.loop([dict(method="tools/list")], lambda *a: self.fail("a tool ran without consent"), consent=consent)


if __name__ == "__main__":
    unittest.main()
