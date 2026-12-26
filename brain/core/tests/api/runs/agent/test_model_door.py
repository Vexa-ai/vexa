"""The request the agent sends to the broker, and what it does with each kind of answer."""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import io
import json
from types import SimpleNamespace
import unittest
import urllib.error

from core.api.runs.agent.model_door import ListenerRefused, ResearchError, read_chat, signed


class Broker:
    """Stands in for the core's worker module: keeps the request, answers with bytes or a refusal."""
    def __init__(self, answer=None, refuse=None):
        self.OPENER = SimpleNamespace(open=self.open)
        self.answer, self.refuse = answer, refuse

    def signed(self, path, message):
        self.path, self.message = path, message
        return "request"

    def open(self, request, timeout):
        if self.refuse:
            code, reason = self.refuse
            raise urllib.error.HTTPError("http://broker", code, "", {}, io.BytesIO(json.dumps({"reason": reason}).encode()))
        return io.BytesIO(self.answer)


def lines(*events):
    return b"".join(json.dumps(e).encode() + b"\n" for e in events)


class ModelDoorTest(unittest.TestCase):
    def ask(self, broker, operation="messages", **kw):
        return signed(broker, "me", "connection", "job", 100, "model", operation=operation, **kw)

    def test_request(self):
        broker = Broker(b'{"status": "ok", "answer": {"ready": true}}')
        self.assertEqual(self.ask(broker, max_tokens=5), {"ready": True})
        self.assertEqual(broker.path, "/own")
        sent = broker.message
        self.assertEqual((sent["own"], sent["as"], sent["groups"], sent["record"], sent["call"]),
                         ("inference", "me", [], "connection", "messages"))
        self.assertEqual(sent["args"], dict(job="job", created=100, model="model", max_tokens=5))

    def test_refusals(self):
        for operation, code, reason, error in (
                ("messages", 409, "budget_exceeded", ListenerRefused), ("chat", 404, "not_found", ListenerRefused),
                ("chat", 503, "core_unavailable", ListenerRefused), ("chat_tools", 503, "core_unavailable", ListenerRefused),
                ("web_search", 409, "old_job", ResearchError), ("messages", 409, "unknown words", RuntimeError),
                ("messages", 500, "budget_exceeded", urllib.error.HTTPError)):
            with self.subTest(operation=operation, code=code, reason=reason), self.assertRaises(error) as raised:
                self.ask(Broker(refuse=(code, reason)), operation)
            self.assertNotIn("unknown words", str(raised.exception))

    def test_stream(self):
        done = {"status": "ok", "answer": {"content": [{"type": "text", "text": "Hello there"}]}}
        drafts = []
        self.assertEqual(read_chat(io.BytesIO(lines({"draft": "Hello"}, done)), drafts.append), done)
        self.assertEqual(drafts, ["Hello"])
        for bad in (lines({"draft": "Hello"}, {"draft": "Other"}), lines({"draft": "x" * 4001}), lines({"draft": "cut"}),
                    lines(done)[:-1], lines({"draft": "Bye"}, done)):
            with self.subTest(bad=bad[:40]), self.assertRaises(ValueError):
                read_chat(io.BytesIO(bad), lambda text: None)
        with self.assertRaisesRegex(ListenerRefused, "usage_limit"):
            read_chat(io.BytesIO(lines({"status": "refused", "reason": "usage_limit"})), drafts.append)

    def test_only_offered_tools(self):
        def call(name):
            return lines({"status": "ok", "answer": {"stop_reason": "tool_use", "content": [
                {"type": "tool_use", "name": name, "input": {}}]}})
        read_chat(io.BytesIO(call("brain_mcp")), None, tools=True)
        read_chat(io.BytesIO(call("public_web_search")), None, tools=True, task=True)
        for name, kw in (("public_web_search", dict(tools=True)), ("shell", dict(tools=True, task=True))):
            with self.subTest(name=name), self.assertRaises(ValueError):
                read_chat(io.BytesIO(call(name)), None, **kw)


if __name__ == "__main__":
    unittest.main()
