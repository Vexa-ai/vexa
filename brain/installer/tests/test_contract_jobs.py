"""What a Package says of its jobs has the form of shared/contracts/jobs, or it is not installed."""
import unittest

from installer.tests.notes import A_WORD, is_taken
from installer.to_nodes.check import refuse_misfit
from shared.contracts import examples


class TheContract(unittest.TestCase):
    def test_what_is_work(self): examples.run("jobs", "installer", lambda value: is_taken(lambda: refuse_misfit("jobs", "work", value, A_WORD)), "work")


if __name__ == "__main__": unittest.main()
