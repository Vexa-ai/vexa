"""What we say to the Broker is of the contract's form, and what it says is taken as the contract has it. shared/contracts/broker.

Whether a Connection or a kept field is well described, the Broker judges, not this folder. The examples of questions to a model lie apart, in
golden/model, and the Broker runs them."""

import json
from unittest import mock

from core.api.connections import ask, broker, broker_stream, events, grant, live, model
from core.api.connections.described import Connection
from core.api.connections.tests.stand_in import ANNA, CALENDAR, KEYED, NOTES, Connections, by_hand, tomorrow
from core.api.keys.token import Token
from core.api.request import time_limit
from core.api.request.forms import THE_WORKER, Caller
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from shared.contracts import examples

NUMBER = "66666666-6666-4666-8666-666666666666"
MODEL = {"connection": CALENDAR, "name": "example-model", "consent": 1, "asked_at": tomorrow()}
FOUND = Connection(CALENDAR, "sign_in", "calendar", "A calendar", "calendar.example", ANNA, {})


class TheContract(Connections):
    def of_the_form(self, form, value, file="broker.schema.json"): self.assertIsNone(examples.fits("broker", "%s#/$defs/%s" % (file, form), value))

    def ask(self, answers, person=ANNA, given=CALENDAR, caller=None):
        self.broker.says["/request"] = (200, answers)
        return broker.ask_broker(FOUND, "events.list", {}, NUMBER, person, given, caller)

    def test_an_event(self):
        def take(value):
            try: return events._in_its_form({"node": CALENDAR, "source": "broker:%s" % value.get("connection"), "body": value})
            except Refusal: return None
        self.assertGreater(examples.run("broker", "core/api/connections", take, "event"), 0)

    def test_an_answer(self):
        """Taken one by one: `failed` and what is of no form are the same to us, an answer that did not come."""
        for example in examples.of("broker", "answer"):
            said = example.value
            with self.subTest(example.name):
                if said.get("status") == "ok" and example.taken: self.assertEqual(self.ask(said), said["answer"])
                elif said.get("status") == "refused": self.assertIn(self.no_to(said).why, ("refused", "connect_first"))
                else: self.assertEqual(self.no_to(said).why, "no_answer")

    def no_to(self, said):
        with self.assertRaises(Refusal) as no: self.ask(said)
        return no.exception

    def test_a_question(self):
        answers = {"v": 1, "request_id": NUMBER, "status": "ok", "answer": {}}
        automation = Caller(NOTES, "worker", automation={"automation": NOTES, "rev": 1, "item": CALENDAR, "event": None, "depth": 1})
        self.ask(answers)
        self.ask(answers, caller=automation)
        self.ask(answers, person=None, given=None, caller=automation)
        for _, said in self.broker.asked: self.of_the_form("request", said)

    def test_what_comes_piece_by_piece(self):
        self.broker.says |= {"/stream": (200, {}), "/bytes": (200, {})}
        asked = broker.who_asks(FOUND, "events.list", {}, ANNA, CALENDAR)
        following = live.join(asked, self, 3)
        following.begun()
        following.leave(self)
        next(broker_stream._file(by_hand(), dict(asked), 100, lambda: True))
        said = dict(self.broker.asked)
        self.of_the_form("stream", said["/stream"])
        self.of_the_form("bytes", said["/bytes"])

    def test_a_line_of_what_comes(self):
        def take(value):
            one = live.Live("what", {})
            one._take(json.dumps(value))
            return bool(one.lines)
        self.assertGreater(examples.run("broker", "core/api/connections", take, "line"), 0)

    def test_a_call_by_ones_own_key(self):
        for example in examples.of("broker", "own_answer"):
            said = example.value
            with self.subTest(example.name):
                self.broker.says["/own"] = (200, said)
                if said["status"] == "ok": self.assertEqual(ask.ask(by_hand(), KEYED, "orders", {})["answer"], said["answer"])
                else: self.assertRaises(Refusal, ask.ask, by_hand(), KEYED, "orders", {})
                self.of_the_form("own_question", self.broker.asked[-1][1])

    def test_what_a_person_does_by_hand(self):
        """What is asked there and what comes back the stand-in of the Broker holds against the form, in every test of this folder."""
        def do(asks, send):
            def answer(said): return (its := send({"path": asks["path"], "body": said}))["status"], its["body"]
            self.broker.says[asks["path"]] = answer
            broker.ask_as(ANNA, asks["path"], asks["body"])
        self.assertGreater(examples.ask("broker", "core/api/connections", do, "by_hand"), 0)

    def test_a_grant(self):
        id = grant.give(by_hand(), CALENDAR, tomorrow())["id"]
        self.of_the_form("grant", self.brain.nodes[id]["body"])

    def test_a_question_to_a_model(self):
        self.broker.says["/own"] = (200, {"status": "ok", "answer": {"content": [{"type": "text", "text": "words"}]}})
        words = [{"role": "user", "content": "What was agreed?"}]
        for use, tools, call in (("notes", (), "messages"), ("chat", (), "chat"), ("chat", ("brain_mcp",), "chat_tools"),
                                 ("task", ("brain_mcp", "public_web_search"), "chat_tools"), ("task", ("public_web_search",), "web_search")):
            with self.subTest(use, tools=tools):
                said = self.asked_of_a_model(words, tools, use=use)
                self.assertEqual(said["call"], call)
                self.of_the_form("request", said, "inference.schema.json")

    def test_what_a_model_costs_the_brain_says_and_one_no_longer_offered_is_not_asked(self):
        """By that price the Broker holds the job to its limit of money. No other model is asked in the place of one that went: it is the person's money."""
        self.broker.says["/own"] = (200, {"status": "ok", "answer": {"content": []}})
        words = [{"role": "user", "content": "What was agreed?"}]
        self.assertEqual(self.asked_of_a_model(words, (), use="notes")["args"]["model"],
                         {"name": "example-model", "window": 1000000, "effort": "medium", "prices": [{"in": 300, "out": 1500}], "search": 1})
        asked = len(self.broker.asked)
        with self.assertRaises(Refusal) as no: self.asked_of_a_model(words, (), use="notes", name="an-older-model")
        self.assertEqual((no.exception.why, len(self.broker.asked)), ("bad_model", asked))

    def test_a_job_asked_for_again_is_another_job_to_the_broker(self):
        """Else each of its questions would be one that was asked already."""
        self.broker.says["/own"] = (200, {"status": "ok", "answer": {"content": []}})
        words = [{"role": "user", "content": "What was agreed?"}]
        jobs = [self.asked_of_a_model(words, ("brain_mcp",), use="chat", asked_at=when)["args"]["job"] for when in
                ("2030-01-01T09:00:00+00:00", "2030-01-01T10:00:00+01:00", "2030-01-01T09:00:00.000001+00:00")]
        self.assertEqual(jobs[0], jobs[1])
        self.assertNotEqual(jobs[0], jobs[2])

    def test_what_an_answer_cost_stays_with_the_job(self):
        """Else whoever takes the job next would spend its whole limit of money again. A no costs nothing."""
        words, usage = [{"role": "user", "content": "What was agreed?"}], {"model": "example-model", "input_tokens": 10, "output_tokens": 2, "micro_usd": 700}
        self.broker.says["/own"] = (200, {"status": "ok", "answer": {"content": [], "usage": usage}})
        for use in ("notes", "chat"): self.asked_of_a_model(words, (), use=use)
        self.broker.says["/own"] = (409, {"status": "refused", "reason": "budget_exceeded", "needs": {"limit": "unit", "cents": 505}})
        with self.assertRaises(Refusal) as no: self.asked_of_a_model(words, (), use="notes")
        self.assertEqual(no.exception.more, {"needs": {"limit": "unit", "cents": 505}})
        self.assertEqual(self.brain.cost, 1400)

    def test_an_answer_that_comes_too_late_is_counted_and_given_to_nobody(self):
        """It was paid, though the job was taken back while the model was at it."""
        self.brain.over = True
        self.broker.says["/own"] = (200, {"status": "ok", "answer": {"content": [], "usage": {"micro_usd": 700}}})
        with self.assertRaises(Refusal): self.asked_of_a_model([{"role": "user", "content": "What was agreed?"}], (), use="notes")
        self.assertEqual(self.brain.cost, 700)

    def test_only_a_no_about_the_key_says_that_it_does_not_pay(self):
        """Else whoever asks too often is told that there is no key, while it is there and pays."""
        stands = {"provider": "A model", "today": 1, "month": 2, "full_until": None}
        for status, said, comes in ((200, {"status": "ok", "answer": stands}, stands), (404, {"status": "refused", "reason": "not_found"}, {}), (409, {"status": "refused", "reason": "changed"}, {}),
                                    (429, {"status": "failed", "reason": "too_many"}, None), (400, {"status": "refused", "reason": "bad_shape"}, None), (503, {"status": "failed"}, None)):
            with self.subTest(status), mock.patch.object(model.fault, "say_fault"), mock.patch.object(model.fault, "say_no") as no:
                self.broker.says["/own"] = (status, said)
                self.assertEqual(model.spent(KEYED), comes)
                self.assertEqual(no.call_count, status != 200)

    def test_a_model_that_thinks_longer_than_a_request_has_costs_no_more_than_once(self):
        """Without time left the cost was not written down, the answer that was paid was lost, and the same question again was one asked already."""
        left, words = [], [{"role": "user", "content": "What was agreed?"}]
        self.addCleanup(time_limit.begin)
        def late(said):
            time_limit.begin(0)
            return 200, {"status": "ok", "answer": {"content": [], "usage": {"micro_usd": 700}}}
        def write(caller):
            left.append(time_limit.time_left())
            return as_caller(caller)
        self.broker.says["/own"] = late
        with mock.patch.object(model, "as_caller", write):
            for use in ("notes", "chat"): self.asked_of_a_model(words, (), use=use)
        self.assertEqual((len(left), min(left) > 20), (6, True))

    def test_a_cost_that_cannot_be_written_is_said_aloud_and_the_answer_is_still_given(self):
        self.broker.says["/own"] = (200, {"status": "ok", "answer": {"content": [], "usage": {"micro_usd": 700}}})
        asked = []
        def write(caller):
            asked.append(caller)
            if caller == THE_WORKER: raise Refusal(503, "busy")
            return as_caller(caller)
        with mock.patch.object(model, "as_caller", write), mock.patch.object(model.fault, "say_fault") as said:
            self.asked_of_a_model([{"role": "user", "content": "What was agreed?"}], (), use="notes")
        self.assertEqual((len(asked), said.call_count), (3, 1))

    def asked_of_a_model(self, words, tools, **terms):
        """-> what went to the Broker"""
        key = Token("a-key", "job", ANNA, 0, job=CALENDAR, session=NOTES, model={**MODEL, **terms})
        model.ask_model(by_hand(), key, words, tools, "0" * 32)
        return self.broker.asked[-1][1]
