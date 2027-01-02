"""An install that is sent twice is done once, and a look leaves nothing."""

import unittest

from core.api.nodes.packages import install
from core.api.nodes.tests.stand_in import ANNA, use

NOTES = [{"name": "notes", "back_to": "1.0.0"}]


class Install(unittest.TestCase):
    def test_the_second_time_nothing_is_written(self):
        database = use(core_install=[{"seen": "s1"}])
        first, second = (install(ANNA, NOTES, seen="s1", request="request-1") for _ in range(2))
        self.assertEqual(first, {"seen": "s1"})
        self.assertEqual(second, first)
        self.assertEqual((database.times("core_install"), database.times("core_save_answer")), (1, 1))

    def test_whoever_looks_looks_as_one_of_whom_nothing_is_kept(self):
        def judged(**_):
            database.kept["written"] = True
            return [{"seen": "s1"}]
        for asks in (ANNA._replace(through="installer", only_look=True), ANNA._replace(through="machine"), ANNA._replace(through="confirm")):
            with self.subTest(asks.through):
                database = use(core_install=judged)
                install(asks, NOTES, try_only=True)
                self.assertEqual((database.acted[-1].through, database.kept), ("tries", {}))


if __name__ == "__main__":
    unittest.main()
