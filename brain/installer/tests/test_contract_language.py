"""What the language of shared/contracts/language takes and refuses, an install does too: before anything is sent."""
import unittest

from installer.tests.notes import A_WORD, is_taken
from installer.to_nodes.check import checked
from shared.contracts import examples


class TheContract(unittest.TestCase):
    def test_a_whole_body(self): examples.run("language", "installer", lambda body: is_taken(lambda: checked(body, A_WORD)), "automation", "tool", "mapping")


if __name__ == "__main__": unittest.main()
