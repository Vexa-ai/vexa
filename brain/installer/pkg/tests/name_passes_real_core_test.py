"""A type goes from one package to another in one install, and back in one, on a real core: its records stay where they are, as they are.

    python3 installer/pkg/tests/name_passes_real_core_test.py
Needs what at_a_group_real_core_test.py needs; else it is skipped.
"""
import json
import os
import unittest

import at_a_group_real_core_test as at_a_group
from fresh_brain import tool
from pkg.schema.records import Records
from pkg.send import HttpBrain

THING = """
class Things(Collection): pass


class Thing(Node):
    \"\"\"One thing.\"\"\"
    name = Field(max=80, required=True)
"""
KEEP = """
class KeepThing(Tool):
    \"\"\"Keep a thing.\"\"\"
    name = Field(max=80, required=True)
    steps = [do.create(as_="new", body={"kind": "Thing", "name": arg.name}), do.link(Filed, frm="new", to="@seed:collection:front/things")]
"""
WORDS = '"""%s: a package of this test."""\nfrom base import Filed\nfrom pkg import Collection, Field, Node, Package, Tool, arg, do\n'
LINE = '\npackage = Package("%s", "%s", uses=%s)\n'
THINGS, TYPE = THING.split("\n\n\nclass Thing(")
TYPE = "\n\nclass Thing(" + TYPE


@unittest.skipUnless(tool("initdb"), "no PostgreSQL here: name its programs' folder in PG_BIN")
class Passes(unittest.TestCase):
    setUpClass, home, signed, group = (at_a_group.AtAGroup.__dict__[name] for name in ("setUpClass", "home", "signed", "group"))
    pkg, does = at_a_group.AtAGroup.pkg, at_a_group.AtAGroup.does

    def write(self, name, text):
        folder = os.path.join(self.root, name)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "package.py"), "w") as f:
            f.write(text)

    def front(self, version, has, uses):
        self.write("front", WORDS % "Front" + ("" if has else "from back import Thing\n") + THINGS + (TYPE if has else "") + "\n" + KEEP + LINE % ("Front", version, uses))

    def back(self, version, has):
        self.write("back", WORDS % "Back" + "\n\nclass Others(Collection): pass\n" + (TYPE if has else "") + LINE % ("Back", version, '{"Base": "^1.0"}'))

    def test_there_and_back_in_one_install_each(self):
        self.does("operator", "install", "base", "shell")
        self.front("1.0.0", True, '{"Base": "^1.0"}')
        self.back("1.0.0", False)
        self.does("operator", "install", "front", "back")
        records = Records(HttpBrain(self.server.origin, self.server.path("operator.token")))
        records.answer("keep_thing", {"name": "one"})
        state = lambda: sorted((one["id"], one["rev"], one["body"]) for one in records.of_kind("Thing"))
        was = state()
        self.assertEqual([json.loads(body)["name"] for _, _, body in was], ["one"])
        # Back takes the type, and Front goes on by using it: so Back is made first, and Front is sent first
        self.front("2.0.0", False, '{"Base": "^1.0", "Back": "^2.0"}')
        self.back("2.0.0", True)
        said = self.does("operator", "install", "front", "back")
        self.assertEqual(state(), was, said)
        self.assertIn("nothing to change", self.does("operator", "install", "front", "back"))
        records.answer("keep_thing", {"name": "two"})
        was = state()
        self.assertEqual(len(was), 2)
        self.front("3.0.0", True, '{"Base": "^1.0"}')
        self.back("3.0.0", False)
        said = self.does("operator", "install", "front", "back")
        self.assertEqual(state(), was, said)
        records.answer("keep_thing", {"name": "three"})


if __name__ == "__main__":
    unittest.main()
