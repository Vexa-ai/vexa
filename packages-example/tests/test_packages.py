"""The three packages, with no brain: they compile, install in order, and draw only what the Shell can draw.

Run: python3 packages-example/tests/test_packages.py
"""
import datetime
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGES = os.path.dirname(HERE)
BRAIN = os.path.join(os.path.dirname(PACKAGES), "brain", "installer")
SAMPLES = os.path.join(BRAIN, "pkg", "tests", "packages")
sys.path[:0] = [BRAIN, os.path.join(BRAIN, "pkg", "tests")]

from fake import FakeBrain                 # noqa: E402  (the installer's own stand-in for a brain)
from pkg.compiler import compile_package   # noqa: E402
from pkg.disk import from_disk             # noqa: E402
from pkg.install import plan               # noqa: E402
from pkg.viewread import read              # noqa: E402

NAMES = ("base", "shell", "starter")
COMPONENTS = {"frame", "section", "kv", "thread", "refs"}


def load(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


def compiled(name, *roots):
    parts = compile_package(from_disk(PACKAGES, *roots), name)
    return {path: json.loads(body) for path, body in parts.items() if path.endswith(".json")}


def filled(value, given):
    """a tool's step with its inputs in place, as the core fills it"""
    if isinstance(value, dict):
        return given[value["$in"]] if set(value) == {"$in"} else {k: filled(v, given) for k, v in value.items()}
    return [filled(v, given) for v in value] if isinstance(value, list) else value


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
        brain, sources = FakeBrain(), from_disk(PACKAGES)
        for name in NAMES:
            brain.apply(plan(name, sources(name), brain, deps=sources)["ops"])
        installed = {json.loads(r["body"])["package"] for r in brain.records.values() if json.loads(r["body"]).get("kind") == "Installed"}
        self.assertEqual(installed, {"Base", "Shell", "Starter"})
        before = json.dumps(brain.records, sort_keys=True)
        for name in NAMES:
            brain.apply([op for op in plan(name, sources(name), brain, deps=sources)["ops"] if op["op"] == "node"])
        self.assertEqual(json.dumps(brain.records, sort_keys=True), before)

    def test_a_meeting_saved_twice_is_one_record_and_each_person_has_their_own(self):
        given = {k: v for k, v in load("fixtures.json")["records"]["weekly"].items() if k != "kind"}
        steps = self.starter["tools/save_meeting.json"]["calls"]
        brain = FakeBrain()

        def save(person):
            calls = filled(steps, given)
            for call in calls:
                if isinstance(call.get("key"), dict):
                    call["key"] = json.dumps(call["key"], sort_keys=True)
            return brain.call_tool(calls, person)[0]

        first, again, other = save("ann"), save("ann"), save("bo")
        self.assertEqual(first["id"], again["id"])
        self.assertTrue(again["existing"])
        self.assertNotEqual(first["id"], other["id"])

    def test_the_fixture_records_fill_their_pages(self):
        fixtures = load("fixtures.json")
        records, links = fixtures["records"], fixtures["links"]

        def node(key):
            ends = [{"kind": code, "dir": "out", "id": dst, "body": records[dst]} for src, code, dst in links if src == key]
            ends += [{"kind": code, "dir": "in", "id": src, "body": records[src]} for src, code, dst in links if dst == key]
            return {"id": key, "body": records[key], "facts": [], "ends": ends}

        def drawn(key):
            (projection,) = self.starter["types/%s.json" % records[key]["kind"]]["projections"].values()
            return read(projection["shape"], node(key), datetime.datetime.now(datetime.timezone.utc))

        self.assertEqual([x["key"] for x in drawn("weekly")["people"]], ["bo"])
        self.assertEqual([x["key"] for x in drawn("weekly")["deals"]], ["pilot"])
        self.assertEqual(len(drawn("weekly")["lines"]), 3)
        self.assertEqual([x["key"] for x in drawn("bo")["companies"]], ["acme"])
        self.assertEqual([x["key"] for x in drawn("acme")["deals"]], ["pilot"])
        self.assertEqual([x["key"] for x in drawn("pilot")["contacts"]], ["bo"])


class Reading(unittest.TestCase):
    def test_the_shared_cases(self):
        cases = load("read_cases.json")
        now = datetime.datetime.fromisoformat(cases["now"].replace("Z", "+00:00"))
        for case in cases["cases"]:
            with self.subTest(case["name"]):
                self.assertEqual(read(case["shape"], cases["node"], now), case["expect"])


class Page(unittest.TestCase):
    def test_the_page_has_no_way_to_run_a_records_text(self):
        folder = os.path.join(PACKAGES, "1_shell", "ui")
        source = "".join(open(os.path.join(folder, f), encoding="utf-8").read() for f in ("host.html", "shell.js", "read.js"))
        for way in (r"innerHTML", r"outerHTML", r"insertAdjacentHTML", r"document\.write", r"\beval\b", r"new Function", r"srcdoc",
                    r"DOMParser", r"createContextualFragment", r"\bon[a-z]+=", r"import\("):
            self.assertIsNone(re.search(way, source), way)

    def test_the_page_loads_nothing_from_another_site(self):
        with open(os.path.join(PACKAGES, "1_shell", "ui", "host.html"), encoding="utf-8") as f:
            for address in re.findall(r'(?:src|href)="([^"]+)"', f.read()):
                self.assertRegex(address, r"^/[^/]")


if __name__ == "__main__":
    unittest.main(warnings="ignore")
