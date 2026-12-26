"""The installer's page reader answers read_cases.json as ui/read.js does, so a page tried alone is the page people see.

Run: python3 installer/pkg/tests/small/shell/tests/test_same_reading.py
"""
import datetime
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "..", ".."))
from doubles.page_reader import read  # noqa: E402


class Reading(unittest.TestCase):
    def test_every_case(self):
        with open(os.path.join(HERE, "read_cases.json"), encoding="utf-8") as f:
            cases = json.load(f)
        now = datetime.datetime.fromisoformat(cases["now"].replace("Z", "+00:00"))
        for case in cases["cases"]:
            with self.subTest(case["name"]):
                self.assertEqual(read(case["shape"], cases["node"], now), case["expect"])


if __name__ == "__main__":
    unittest.main()
