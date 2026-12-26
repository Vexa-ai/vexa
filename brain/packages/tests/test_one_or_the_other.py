"""People and Calls take Starter's place: a brain has one or the other, and an install of both is refused. No brain needed.

The brain is the installer's stand-in, which refuses in the words of the core (brain/core/sql/packages/release-checks.sql).
Run: python3 brain/packages/tests/test_one_or_the_other.py
"""
import ast
import json
import os
import sys
import unittest

PACKAGES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(PACKAGES), "installer"))

from doubles.releases import StandInBrain   # noqa: E402
from pkg.read import from_disk              # noqa: E402
from pkg.release import compile_package     # noqa: E402
from pkg.send import Refused                # noqa: E402


def types_in(folder):
    """The names of the types a package's models declare"""
    found = set()
    for at, _, files in os.walk(os.path.join(PACKAGES, folder, "models")):
        for name in files:
            if name.endswith(".py"):
                with open(os.path.join(at, name), encoding="utf-8") as f:
                    found |= {one.name for one in ast.parse(f.read()).body
                              if isinstance(one, ast.ClassDef) and any(getattr(base, "id", "") == "Node" for base in one.bases)}
    return found


def starters_types():
    parts = compile_package(from_disk(PACKAGES), "starter")
    return {json.loads(body)["name"] for path, body in parts.items() if path.startswith("types/") and not path.endswith(".seed.json")}


def release(package, types):
    """A release that holds these types and nothing else"""
    return {"package": package, "version": "1.0.0", "uses": {},
            "records": [{"key": "type:%s/%s" % (package.lower(), name), "body": {"kind": "Type", "name": name}} for name in sorted(types)]}


class OneOrTheOther(unittest.TestCase):
    def test_the_names_both_declare(self):
        theirs = starters_types()
        self.assertEqual(types_in("people") & theirs, {"Company", "Person"})
        self.assertEqual(types_in("calls") & theirs, {"Meeting"})

    def refused(self, first, second, name):
        """second is refused where first is in force, in a sentence that names the type and its owner; nothing of it is written"""
        types = {"Starter": starters_types(), "People": types_in("people"), "Calls": types_in("calls")}
        brain = StandInBrain()
        brain.apply({"releases": [release(first, types[first])]})
        before = dict(brain.records)
        with self.assertRaises(Refused) as no:
            brain.apply({"releases": [release(second, types[second])]})
        self.assertIn("the type %s is already %s's" % (name, first), str(no.exception))
        self.assertEqual(brain.records, before)
        self.assertEqual(set(brain.in_force), {first})

    def test_people_after_starter(self):
        self.refused("Starter", "People", "Company")

    def test_calls_after_starter(self):
        self.refused("Starter", "Calls", "Meeting")

    def test_starter_after_people(self):
        self.refused("People", "Starter", "Company")

    def test_both_at_once(self):
        brain = StandInBrain()
        with self.assertRaises(Refused) as no:
            brain.apply({"releases": [release("People", types_in("people")), release("Starter", starters_types())]})
        self.assertIn("the type Company is already People's", str(no.exception))
        self.assertEqual(brain.in_force, {})


if __name__ == "__main__":
    unittest.main(warnings="ignore")
