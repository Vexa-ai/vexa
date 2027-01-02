"""Does the moved Brain answer as the older one did?   shared/load/same-answer fills an older Brain, moves it and asks both; what is meant to differ stands in its meant.json."""
import os
import subprocess
import sys
import unittest

import older

HOURS = 2


class Answers(unittest.TestCase):
    def test_the_same_answers(self):
        with older.older_tree() as tree:
            done = subprocess.run([sys.executable, os.path.join(older.BRAIN, "shared", "load", "same-answer"), tree, older.BRAIN], timeout=HOURS * 3600)
        self.assertEqual(done.returncode, 0)


if __name__ == "__main__": unittest.main()
