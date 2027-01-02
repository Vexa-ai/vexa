"""The stand-in Broker keeps the contract broker: it takes a question of its form and no other, and the same one is paid once."""

import json
import unittest
import urllib.error
import urllib.request

from shared.contracts import examples
from shared.stand.model import StandInModel
from shared.stand.service import StandInBroker, StandInService


def ask(broker, said):
    path = "/own" if "own" in said or "nonce" in said else "/request"
    try: answer = broker.open(urllib.request.Request("http://broker.example" + path, json.dumps(said).encode()), 10)
    except urllib.error.HTTPError as no: answer = no
    return answer.status, json.loads(answer.read())


def takes(said): return ask(StandInBroker(), said)[0] != 400


def question(title): return next(one.value for one in examples.of("broker", "request") if one.taken and one.title.startswith(title))


class Contract(unittest.TestCase):
    def test_contract_broker(self): examples.run("broker", "double", takes, "request")

    def test_the_same_question_goes_out_once(self):
        said = next(one.value for one in examples.of("broker", "request") if one.taken and "request_id" in one.value)
        service = StandInService({said["call"]: {"made": "up"}})
        broker = StandInBroker({said["connection"]: service})
        self.assertEqual(ask(broker, said), ask(broker, said))
        self.assertEqual(len(service.asked), 1)

    def test_a_turn_of_a_model_is_of_the_form_of_the_contract(self):
        said = next(one.value for one in examples.of("broker", "request") if one.taken and "messages" in one.value.get("args", {}))
        status, body = ask(StandInBroker(model=StandInModel([{"says": "Written."}])), said)
        self.assertIsNone(examples.fits("broker", "inference.schema.json#/$defs/response", {"http": status, "body": body}))

    def test_a_turn_of_a_job_is_paid_once_whatever_its_number(self):
        first = next(one.value for one in examples.of("broker", "request") if one.taken and one.value.get("args", {}).get("round") == 0)
        broker, job = StandInBroker(model=StandInModel([{"says": "Written."}] * 2)), first["args"]["job"]
        self.assertEqual(ask(broker, first)[0], 200)
        self.assertEqual(ask(broker, {**first, "nonce": "f" * 32})[1]["reason"], "duplicate_request")
        self.assertEqual(ask(broker, {**first, "args": {**first["args"], "job": "f" + job[1:]}})[0], 200)


if __name__ == "__main__": unittest.main()
