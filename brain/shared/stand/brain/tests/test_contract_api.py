"""The stand-in Brain keeps the contract api: a question is answered as the example says, and one without an example stops the test."""

import unittest

from shared.contracts import examples
from shared.stand.brain import StandInBrain


def ask(asks):
    brain = StandInBrain()
    key = None if asks["who"] == "nobody" else brain.key(asks["who"], asks.get("as"))
    reply = brain.ask(asks["method"], asks["path"], asks.get("body"), key)
    return {"status": reply.status, "body": reply.body}


class Contract(unittest.TestCase):
    def test_contract_api(self): examples.run("api", "double", ask, "exchange")

    def test_what_nobody_wrote_down_stops_the_test(self):
        brain = StandInBrain()
        with self.assertRaises(examples.NotInContract): brain.ask("GET", "/v1/find?kind=NobodyWroteThis", key=brain.key("browser", "Anna"))


if __name__ == "__main__": unittest.main()
