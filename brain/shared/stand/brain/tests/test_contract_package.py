"""The stand-in Brain keeps the contract package: what an install asks is answered as the example says, by what was there before."""

import unittest

from shared.contracts import examples
from shared.stand.brain import StandInBrain


def ask(asks):
    brain = StandInBrain(given=asks["given"])
    reply = brain.ask("POST", "/v1/install", asks["request"], None if asks["who"] == "nobody" else brain.key(asks["who"], "Anna"))
    return {"status": reply.status, "body": reply.body}


class Contract(unittest.TestCase):
    def test_contract_package(self): examples.run("package", "double", ask, "asked")


if __name__ == "__main__": unittest.main()
