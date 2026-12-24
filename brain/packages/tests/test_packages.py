"""The three packages, with no brain: they compile, install in order, and draw only what the Shell can draw.

Run: python3 packages/tests/test_packages.py
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGES = os.path.dirname(HERE)
BRAIN = os.path.join(os.path.dirname(PACKAGES), "installer")
SAMPLES = os.path.join(BRAIN, "pkg", "tests", "packages")
sys.path.insert(0, BRAIN)

from doubles.releases import StandInBrain  # noqa: E402  (the installer's own stand-in for a brain)
from pkg import send                       # noqa: E402
from pkg.install import changes_for        # noqa: E402
from pkg.read import from_disk             # noqa: E402
from pkg.release import compile_package    # noqa: E402

NAMES = ("base", "shell", "starter")
COMPONENTS = {"frame", "section", "kv", "thread", "refs"}


def compiled(name, *roots):
    parts = compile_package(from_disk(PACKAGES, *roots), name)
    return {path: json.loads(body) for path, body in parts.items() if path.endswith(".json")}


def used_components(node):
    return {node["c"]}.union(*(used_components(kid) for kid in node.get("kids") or []))


class Packages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = {name: compiled(name) for name in NAMES}
        cls.starter = cls.parts["starter"]

    def test_the_sidebar_lists_the_four_kinds(self):
        entries = self.starter["release.json"]["sidebar"][0]["entries"]
        self.assertEqual([e["kind"] for e in entries], ["Meeting", "Person", "Company", "Deal"])
        self.assertLessEqual({e["icon"] for e in entries}, set(self.parts["shell"]["contracts/icons.json"]))

    def test_pages_use_only_the_components_of_the_shell(self):
        contract = self.parts["shell"]["contracts/composition.v1/components.json"]["components"]
        self.assertEqual(set(contract), COMPONENTS)
        for kind in ("Meeting", "Person", "Company", "Deal"):
            page = self.starter["types/%s.json" % kind]["composition"]["page"]
            self.assertLessEqual(used_components(page), COMPONENTS, kind)

    def test_only_the_person_sees_what_they_keep(self):
        for kind in ("Meeting", "Person", "Company", "Deal"):
            self.assertEqual(self.starter["types/%s.json" % kind]["access"], {"see": "the person", "change": "the person"})

    def test_the_packages_the_installer_is_tested_with_fit_this_base_and_shell(self):
        for name in ("feed", "sample"):
            self.assertTrue(compiled(name, SAMPLES)["release.json"]["digest"])

    def test_they_install_in_order_and_a_second_install_changes_nothing(self):
        brain = StandInBrain()
        changes = changes_for("install", NAMES, brain, [PACKAGES])
        looked = send.look(brain, changes)
        self.assertEqual((looked.in_the_way, [note for change in changes for note in change.notes]), ((), []))
        send.write(brain, changes, looked.digest)
        self.assertEqual({body["package"] for body in brain.every("Installed")}, {"Base", "Shell", "Starter"})
        self.assertEqual(send.look(brain, changes_for("install", NAMES, brain, [PACKAGES])).changes, ())


if __name__ == "__main__":
    unittest.main(warnings="ignore")
