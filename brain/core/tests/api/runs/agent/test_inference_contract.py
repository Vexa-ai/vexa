"""The agent's side of inference.v1 (shared/contracts/inference.v1), held to the contract's own examples: what it sends fits
the schema, and each answer is read as what it is. No broker, no model."""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import io
import json
from types import SimpleNamespace
import unittest
import urllib.error

from core.api.runs.agent.live_notes import LiveHarness
from core.api.runs.agent.model_door import ListenerRefused, ResearchError, signed
from core.api.runs.agent.model_loop import model_loop
from core.tests.api.runs.agent.contract_examples import Contract

CONTRACT = Contract("inference.v1")
OK = {"status": "ok", "answer": {"ready": True, "model": "example-model"}}


class Broker:
    """Stands in for the core's worker module: keeps each request and answers with the examples it was given."""
    def __init__(self, *answers):
        self.sent, self.answers = [], list(answers)
        self.OPENER = SimpleNamespace(open=self.open)

    def signed(self, path, message):
        self.sent.append((path, json.loads(json.dumps(message))))

    def open(self, request, timeout):
        answer = self.answers.pop(0)
        if "last" in answer:
            return io.BytesIO(b"".join(json.dumps(e).encode() + b"\n" for e in [*answer["drafts"], answer["last"]]))
        raw = io.BytesIO(json.dumps(answer["body"]).encode())
        if answer["http"] != 200:
            raise urllib.error.HTTPError("http://broker", answer["http"], "", {}, raw)
        return raw


def ask(broker, request, progress=None):
    args = dict(request["args"])
    if args.pop("stream", False):
        progress = progress or (lambda text: None)
    return signed(broker, request["as"], request["record"], args.pop("job"), args.pop("created"), args.pop("model"),
                  operation=request["call"], progress=progress, **args)


class InferenceContractTest(unittest.TestCase):
    def examples(self, part, verdict="accept"):
        found = CONTRACT.named(part, verdict)
        self.assertTrue(found)
        for example in found:
            with self.subTest(example["title"]):
                yield example["value"]

    def fits(self, message):
        self.assertEqual(CONTRACT.errors("request", message), [])

    def test_each_request_is_sent_as_the_example_says(self):
        for value in self.examples("request"):
            stream = value["args"].get("stream")
            done = CONTRACT.named("stream")[0]["value"]
            broker = Broker(done if stream else {"http": 200, "body": OK})
            ask(broker, value)
            (path, message), = broker.sent
            self.assertEqual(path, "/own")
            self.fits(message)
            own = ("sent_at", "nonce")          # made anew for each request
            self.assertEqual({k: v for k, v in message.items() if k not in own}, {k: v for k, v in value.items() if k not in own})
            self.assertRegex(message["nonce"], "^[0-9a-f]{32}$")

    def test_each_answer_is_read(self):
        request = CONTRACT.named("request")[2]["value"]
        for value in self.examples("response"):
            if value["http"] == 200:
                self.assertEqual(ask(Broker(value), request), value["body"]["answer"])
            else:
                with self.assertRaises((ListenerRefused, RuntimeError, urllib.error.HTTPError)):
                    ask(Broker(value), request)

    def test_each_reason_is_an_error_whatever_the_call(self):
        reasons = CONTRACT.schema["$defs"]
        for call in reasons["request"]["properties"]["call"]["enum"]:
            request = next(e["value"] for e in CONTRACT.named("request") if e["value"]["call"] == call)
            for reason in reasons["refused_reason"]["enum"] + reasons["failed_reason"]["enum"]:
                body = {"status": "refused", "reason": reason}
                with self.subTest(call=call, reason=reason), self.assertRaises((ListenerRefused, ResearchError, RuntimeError)):
                    ask(Broker({"http": 409, "body": body}), request)

    def test_each_stream_is_read(self):
        request = next(e["value"] for e in CONTRACT.named("request") if e["value"]["args"].get("task") and "messages" in e["value"]["args"])
        for value in self.examples("stream"):
            drafts = []
            if value["last"]["status"] == "ok":
                self.assertEqual(ask(Broker(value), request, drafts.append), value["last"]["answer"])
            else:
                with self.assertRaises(ListenerRefused) as raised:
                    ask(Broker(value), request, drafts.append)
                self.assertEqual(raised.exception.args, (value["last"]["reason"],))
            self.assertEqual(drafts, [d["draft"] for d in value["drafts"]])

    def test_a_refused_stream_is_refused(self):
        request = next(e["value"] for e in CONTRACT.named("request") if e["value"]["args"].get("task") and "messages" in e["value"]["args"])
        for value in self.examples("stream", "refuse"):
            with self.assertRaises((ValueError, ListenerRefused)):
                ask(Broker(value), request)

    def test_rounds_with_tools(self):
        streams = {e["title"]: e["value"] for e in CONTRACT.named("stream")}
        listed, text = streams["a streamed tool call"], streams["a streamed reply: each draft holds the one before it"]
        broker = Broker(listed, listed, text)
        first = next(e["value"] for e in CONTRACT.named("request") if e["value"]["args"].get("round") == 0)
        identity = (broker, first["as"], first["record"], first["args"]["job"], first["args"]["created"], first["args"]["model"])
        core = SimpleNamespace(Fail=PermissionError)
        model_loop(core, identity, dict(operation="chat_tools", consent_revision=7), "What did we agree?", lambda: None,
                   lambda: None, lambda *a: [{"name": "find"}], lambda text: None, lambda data: None, [], proposal=print)
        self.assertEqual([m["args"]["round"] for _, m in broker.sent], [0, 1, 2])
        for _, message in broker.sent:
            self.fits(message)

    def test_live_notes(self):
        answer = next(e["value"] for e in CONTRACT.named("response") if e["title"] == "text with its cost")
        broker = Broker(answer)
        value = CONTRACT.named("request")[2]["value"]
        identity = (value["as"], value["record"], value["args"]["job"], value["args"]["created"], value["args"]["model"])
        notes = LiveHarness(lambda **turn: signed(broker, *identity, **turn), "example-model")
        self.assertEqual(notes.update(["Hello"]), answer["body"]["answer"]["content"][0]["text"])
        self.fits(broker.sent[0][1])


if __name__ == "__main__":
    unittest.main()
