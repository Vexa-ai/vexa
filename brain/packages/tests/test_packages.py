"""The packages, with no brain: they compile, install in order, and draw only what the Shell can draw. Starter is tried on the open
Base and Shell, and on the small ones the installer is tested with; the seven that make a whole brain are installed together.

Run: python3 brain/packages/tests/test_packages.py
"""
import ast
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGES = os.path.dirname(HERE)
BRAIN = os.path.join(os.path.dirname(PACKAGES), "installer")
SAMPLES = os.path.join(BRAIN, "pkg", "tests", "packages")
SMALL = os.path.join(BRAIN, "pkg", "tests", "small")          # a Base and a Shell with only what Starter needs
sys.path.insert(0, BRAIN)

import alone                               # noqa: E402
from doubles.releases import StandInBrain  # noqa: E402  (the installer's own stand-in for a brain)
from pkg import send                       # noqa: E402
from pkg.install import changes_for        # noqa: E402
from pkg.read import from_disk             # noqa: E402
from pkg.release import compile_package    # noqa: E402

NAMES = ("base", "shell", "starter")
COMPONENTS = {"frame", "section", "kv", "thread", "refs"}
SEVEN = ("base", "shell", "jobs", "people", "calls", "wiki", "meetings")


def compiled(root, name, *roots):
    parts = compile_package(from_disk(root, *roots), name)
    return {path: json.loads(body) for path, body in parts.items() if path.endswith(".json")}


def used_components(node):
    return {node["c"]}.union(*(used_components(kid) for kid in node.get("kids") or []))


def installed(names, root):
    """A stand-in brain with these packages in force by one request, after nothing stood in its way -> (brain, what was noted)"""
    brain = StandInBrain()
    changes = changes_for("install", names, brain, [root])
    looked = send.look(brain, changes)
    if looked.in_the_way:
        raise AssertionError(looked.in_the_way)
    send.write(brain, changes, looked.digest)
    return brain, [note for change in changes for note in change.notes]


class Starter:
    """Starter on the Base and the Shell of `root`"""
    @classmethod
    def setUpClass(cls):
        cls.parts = {name: compiled(cls.root, name) for name in NAMES}
        cls.starter = cls.parts["starter"]

    def test_the_sidebar_lists_the_four_kinds(self):
        entries = self.starter["release.json"]["sidebar"][0]["entries"]
        self.assertEqual([e["kind"] for e in entries], ["Meeting", "Person", "Company", "Deal"])
        self.assertLessEqual({e["icon"] for e in entries}, set(self.parts["shell"]["contracts/icons.json"]))

    def test_pages_use_only_the_components_of_the_shell(self):
        contract = self.parts["shell"]["contracts/composition.v1/components.json"]["components"]
        self.assertLessEqual(COMPONENTS, set(contract))
        for kind in ("Meeting", "Person", "Company", "Deal"):
            page = self.starter["types/%s.json" % kind]["composition"]["page"]
            self.assertLessEqual(used_components(page), COMPONENTS, kind)

    def test_only_the_person_sees_what_they_keep(self):
        for kind in ("Meeting", "Person", "Company", "Deal"):
            self.assertEqual(self.starter["types/%s.json" % kind]["access"], {"see": "the person", "change": "the person"})

    def test_the_packages_the_installer_is_tested_with_fit_this_base_and_shell(self):
        for name in ("feed", "sample"):
            self.assertTrue(compiled(self.root, name, SAMPLES)["release.json"]["digest"])

    def test_they_install_in_order_and_a_second_install_changes_nothing(self):
        brain, notes = installed(NAMES, self.root)
        self.assertEqual(notes, self.notes)
        self.assertEqual({body["package"] for body in brain.every("Installed")}, {"Base", "Shell", "Starter"})
        self.assertEqual(send.look(brain, changes_for("install", NAMES, brain, [self.root])).changes, ())


class OnTheSmallOnes(Starter, unittest.TestCase):
    notes = []

    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.root = os.path.join(holder.name, "packages")
        shutil.copytree(SMALL, cls.root)
        shutil.copytree(os.path.join(PACKAGES, "starter"), os.path.join(cls.root, "starter"))
        super().setUpClass()

    def test_the_small_shell_has_those_components_alone(self):
        self.assertEqual(set(self.parts["shell"]["contracts/composition.v1/components.json"]["components"]), COMPONENTS)


class OnTheOpenOnes(Starter, unittest.TestCase):
    root = PACKAGES
    # what the open Base and Shell say at every install on a brain that has nothing beside them
    notes = ["Base: the tool %s is not offered: the core offers its own %s in its place" % (one, one) for one in ("find", "walk", "whoami")]
    notes.insert(1, "Base: the tool merge is not offered: the installer writes no like_open tool yet; the core takes one only once every "
                    "replica runs schema step 51 or later")
    notes.append("shell names the connection vexa-meetings of meetings, which this brain does not have: it finds nothing until then")


class AFieldOfYourOwn(unittest.TestCase):
    """the package that ../README.md writes out: a field on a company of Starter's, with no change of Starter"""

    def test_it_is_kept_once_for_each_company_and_changed_there(self):
        with open(os.path.join(PACKAGES, "README.md"), encoding="utf-8") as f:
            text = re.search(r"## A field of your own.*?```python\n(.*?)```", f.read(), re.S).group(1)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = shutil.copytree(PACKAGES, os.path.join(folder.name, "packages"), ignore=shutil.ignore_patterns("__pycache__"))
        os.makedirs(os.path.join(root, "terms", "tests"))
        with open(os.path.join(root, "terms", "package.py"), "w", encoding="utf-8") as f:
            f.write(text)
        start = lambda limit, **more: {"as": "priya", "tool": "start_terms", "with": {"company": "larkfield", "group": "team", "credit_limit": limit}, **more}
        case = {"records": {"larkfield": {"kind": "Company", "name": "Larkfield"}, "birch": {"kind": "Company", "name": "Birch"},
                            "birchs": {"kind": "CompanyTerms", "company": "birch", "credit_limit": 5}},
                "tools": [start(500, existing=False, leaves={"credit_limit": 500}), start(1, existing=True, leaves={"credit_limit": 500}),
                          {"as": "priya", "on": "birchs", "tool": "set_credit_limit", "with": {"credit_limit": 900}, "leaves": {"credit_limit": 900}}]}
        with open(os.path.join(root, "terms", "tests", "alone.json"), "w", encoding="utf-8") as f:
            json.dump(case, f)
        self.assertEqual(alone.try_package("terms", root), [])
        added = {body["slot"]: body["on"] for path, body in compiled(root, "terms").items() if body.get("kind") == "Contribution"}
        self.assertEqual(added, {"columns": "type:Company", "section": "type:Company"})


class TheSeven(unittest.TestCase):
    """They go into an empty brain by one request, with every check of the installer on: none of them names what nobody declares"""
    def test_they_install_together_and_a_second_install_changes_nothing(self):
        brain, notes = installed(SEVEN, PACKAGES)
        self.assertEqual([note for note in notes if " is not offered: " not in note], [])
        self.assertEqual({body["package"] for body in brain.every("Installed")}, {"Base", "Shell", "Jobs", "People", "Calls", "Wiki", "Meetings"})
        self.assertEqual(send.look(brain, changes_for("install", SEVEN, brain, [PACKAGES])).changes, ())

    def test_what_an_entry_may_say_fits_the_record_an_install_leaves(self):
        """The brain checks Installed against its Type at the next install: a word of an Entry that Base does not list makes it no fit"""
        with open(os.path.join(PACKAGES, "shell", "view.catalog.json"), encoding="utf-8") as f:
            may_say = set(json.load(f)["parts"]["nav"]["properties"])
        with open(os.path.join(PACKAGES, "base", "models", "shapes.py"), encoding="utf-8") as f:
            (entry,) = [one for one in ast.parse(f.read()).body if getattr(one, "name", "") == "SidebarEntry"]
        self.assertEqual({line.targets[0].id for line in entry.body if isinstance(line, ast.Assign)}, may_say)


if __name__ == "__main__":
    unittest.main(warnings="ignore")
