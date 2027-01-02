"""The Facts of the stand are those of the contract fact: each that it takes, and none that it refuses."""

import unittest

from shared.contracts import examples
from shared.stand import nodes

THERE = [{"source": fact["source"], "body": fact["body"]} for fact in nodes.facts()]


class Contract(unittest.TestCase):
    def test_contract_fact(self): examples.run("fact", "double", lambda fact: fact in THERE)


if __name__ == "__main__": unittest.main()
