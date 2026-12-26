"""Meetings as shipped names nobody of a particular brain: no id, no extra member, no extra reader. No brain needed.

Run: python3 brain/packages/meetings/tests/test_who_is_named.py
"""
import importlib.util
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(PACKAGE)), "installer"))

from doubles.releases import StandInBrain  # noqa: E402  (the installer's own stand-in for a brain)
from pkg import Collection, Group          # noqa: E402

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
OWN = "@identity:automations:meetings"


def setup(name):
    """One file of setup/, loaded by itself: these need nothing but the SDK"""
    spec = importlib.util.spec_from_file_location(name, os.path.join(PACKAGE, "setup", name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sources():
    for folder, _, files in os.walk(PACKAGE):
        for name in files:
            if name.endswith((".py", ".md")) and folder != HERE:
                yield os.path.join(folder, name)


def declared(module, base):
    return [one for one in vars(module).values() if isinstance(one, type) and issubclass(one, base) and one is not base]


class WhoIsNamed(unittest.TestCase):
    def test_no_id_of_a_particular_brain_is_in_the_package(self):
        found = {os.path.relpath(path, PACKAGE): ids for path in sources() if (ids := UUID.findall(open(path, encoding="utf-8").read()))}
        self.assertEqual(found, {})

    def test_the_sign_in_grant_names_the_packages_own_identity_only(self):
        grant = setup("first_grant").FirstGrant.value
        self.assertEqual(grant["automation"], OWN)
        brain = StandInBrain()
        self.assertEqual(brain.with_ids(grant["automation"]), brain.id_of(OWN))
        self.assertNotEqual(brain.id_of(OWN), brain.id_of("@identity:automations:calls"))

    def test_no_group_has_a_member_and_no_collection_an_extra_reader(self):
        groups = setup("groups")
        self.assertEqual(len(declared(groups, Group)), 2)
        self.assertEqual(len(declared(groups, Collection)), 4)
        for one in declared(groups, Group) + declared(groups, Collection):
            for word in ("members", "readers", "closed"):
                self.assertNotIn(word, vars(one), one.__name__)


if __name__ == "__main__":
    unittest.main(warnings="ignore")
