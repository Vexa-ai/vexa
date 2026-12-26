"""`--at <group>` on a real core (packages/tests/fresh_brain.py): try, install, back and end at a group that a person made, beside the same
packages in force for everyone.

    python3 installer/pkg/tests/at_a_group_real_core_test.py
Needs PostgreSQL 16 or later (its programs on the PATH, or their folder in PG_BIN) and core/api/requirements.txt; else it is skipped.
"""
import contextlib
import io
import json
import os
import shutil
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), os.path.join(HERE, "..", "..", "..", "packages", "tests")]
from fresh_brain import BRAIN, FreshBrain, browser, tool                 # noqa: E402
from pkg import __main__ as command                                      # noqa: E402
from pkg.install import boundary                                         # noqa: E402
from pkg.schema.records import Records                                   # noqa: E402
from pkg.send import HttpBrain, Refused                                           # noqa: E402
from pkg.send.sign_in import register                                    # noqa: E402


BOXES = '''"""Boxes: what every group keeps for itself."""
from base import Filed, SharedWith, TheGroup
from pkg import Access, Collection, Field, Node, Package, Ref, Tool, arg, do


class Boxes(Collection):
    each = True


class Shared(Collection): pass


class Item(Node):
    """One thing a group keeps."""
    name = Field(max=80, required=True)
    access = Access(see=TheGroup, change=TheGroup)


class KeepItem(Tool):
    """Keep a thing in a group's own box."""
    name = Field(max=80, required=True)
    group = Field(max=36, required=True, note="the id of the group")
    steps = [do.create(as_="new", body={"kind": "Item", "name": arg.name}),
             do.link(Filed, frm="new", to="@seed:collection:boxes/boxes", at=arg.group)]


class ShareItem(Tool):
    """Keep a thing in the one collection that all groups below read."""
    name = Field(max=80, required=True)
    steps = [do.create(as_="new", body={"kind": "Item", "name": arg.name}), do.link(Filed, frm="new", to="@seed:collection:boxes/shared")]


class KeepSomewhere(Tool):
    """Keep a thing, and say no group."""
    name = Field(max=80, required=True)
    steps = [do.create(as_="new", body={"kind": "Item", "name": arg.name}), do.link(Filed, frm="new", to="@seed:collection:boxes/boxes")]


class ShareItemThere(Tool):
    """Keep a thing in that collection, and name a group."""
    name = Field(max=80, required=True)
    group = Field(max=36, required=True)
    steps = [do.create(as_="new", body={"kind": "Item", "name": arg.name}), do.link(Filed, frm="new", to="@seed:collection:boxes/shared", at=arg.group)]


class ListItems(Tool):
    """The things that one group keeps."""
    group = Field(max=36, required=True)
    steps = [do.find(kind="Item", in_="@seed:collection:boxes/boxes", at=arg.group)]


class KeepAgain(Tool):
    """Keep a thing under its name, again too."""
    name = Field(max=80, required=True)
    group = Field(max=36, required=True)
    steps = [do.create(as_="new", own_key="item", body={"kind": "Item", "name": arg.name}, existing="unend"),
             do.link(Filed, frm="new", to="@seed:collection:boxes/boxes", at=arg.group)]


class TakeItem(Tool):
    """File a thing that is there already."""
    item = Field(max=36, required=True)
    group = Field(max=36, required=True)
    steps = [do.link(Filed, frm=arg.item, to="@seed:collection:boxes/boxes", at=arg.group)]


package = Package("Boxes", "1.0.0", uses={"Base": "^1.0"})
'''
OTHER = '''"""Other: a package that keeps its things in what Boxes brought."""
from base import Filed
from boxes import Item
from pkg import Field, Package, Tool, arg, do


class KeepOther(Tool):
    """Keep a thing of this package in a group's own box."""
    name = Field(max=80, required=True)
    group = Field(max=36, required=True, note="the id of the group")
    steps = [do.create(as_="new", body={"kind": "Item", "name": arg.name}),
             do.link(Filed, frm="new", to="@seed:collection:boxes/boxes", at=arg.group)]


package = Package("Other", "1.0.0", uses={"Base": "^1.0", "Boxes": "^1.0"})
'''


@unittest.skipUnless(tool("initdb"), "no PostgreSQL here: name its programs' folder in PG_BIN")
class AtAGroup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FreshBrain()
        cls.addClassCleanup(cls.server.close)
        cls.root = cls.server.path("packages")
        shutil.copytree(os.path.join(HERE, "small"), cls.root)
        shutil.copytree(os.path.join(BRAIN, "packages", "starter"), os.path.join(cls.root, "starter"))
        for one in (mock.patch.object(boundary, "packages_only", lambda roots: None), mock.patch.dict(os.environ, PKG_PACKAGES=cls.root)):
            one.start()
            cls.addClassCleanup(one.stop)
        cls.signed("operator", cls.server.operator)
        for name in ("priya", "tom"):
            with cls.home(name):
                register(cls.server.origin, lambda url, name=name: browser(url, name + "@example.com"), 60)
                cls.signed(name, Records(HttpBrain(cls.server.origin)).answer("whoami", {})["caller"])
        cls.team = cls.group("tom", "Team")
        cls.inner = cls.group("tom", "Inner", cls.team)
        for name, text in (("boxes", BOXES), ("other", OTHER)):
            os.mkdir(os.path.join(cls.root, name))
            with open(os.path.join(cls.root, name, "package.py"), "w") as f:
                f.write(text)

    @classmethod
    def home(cls, name):
        return mock.patch.dict(os.environ, VEXA_PKG_HOME=cls.server.path(name))

    @classmethod
    def signed(cls, name, person):
        """a signed token that names the person, in a file"""
        with os.fdopen(os.open(cls.server.path(name + ".token"), os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
            f.write(cls.server.run(sys.executable, "-m", "core.api.request.caller_tokens", "issue", cls.server.path("keys", "signer.key"), person,
                                   env=dict(os.environ, PYTHONPATH=BRAIN)))

    @classmethod
    def group(cls, name, called, above=None):
        with cls.home(name):
            records = Records(HttpBrain(cls.server.origin))
            me = records.answer("whoami", {})["caller"]
            made = records.write([{"op": "node", "body": {"kind": "Group", "name": called}}])[0]["id"]
            records.write([{"op": "link", "src": me, "dst": made, "kind": "member"}]
                          + ([{"op": "link", "src": made, "dst": above, "kind": "member"}] if above else []))
            return made

    def pkg(self, name, *args):
        """(exit code, what was printed) of the command, as this person, or as the operator"""
        out = io.StringIO()
        with self.home(name), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = command.run([*args, "--brain", self.server.origin, "--token-file", self.server.path(name + ".token")])
            except SystemExit as end:
                code = end.code
        return code, out.getvalue()

    def does(self, name, *args):
        code, out = self.pkg(name, *args)
        self.assertEqual(code, 0, out)
        return out

    def refused(self, name, *args):
        code, out = self.pkg(name, *args)
        self.assertEqual(code, 1, out)
        return out

    def in_force(self, package, at=None, here=False):
        return (HttpBrain(self.server.origin, self.server.path("tom.token"), at=at).read("installed:" + package, here=here) or {}).get("version")

    def items(self, records):
        return {json.loads(one["body"])["name"] for one in records.of_kind("Item")}

    def edit(self, package):
        with open(os.path.join(self.root, package, "package.py"), "a") as f:
            f.write("\n# one more line\n")

    def test_a_group_has_its_own_and_the_nearest_above_counts(self):
        at = ("--at", self.team)
        self.does("operator", "install", "base", "shell")
        everywhere = self.in_force("base")
        looked = self.does("tom", "try", "install", "starter", *at)
        self.assertIn("+ Starter: type:Deal", looked)
        self.assertIsNone(self.in_force("starter", self.team))
        self.does("tom", "install", "starter", *at)
        first = self.in_force("starter", self.team)
        self.assertEqual((self.in_force("starter"), self.in_force("starter", self.team, here=True)), (None, first))
        self.assertEqual(self.in_force("starter", self.inner), first)                 # it holds in the group inside
        self.assertIsNone(self.in_force("starter", self.inner, here=True))
        self.assertIn("nothing to change", self.does("tom", "install", "starter", *at))

        self.edit("starter")                                                          # the next version is the group's own
        self.does("tom", "install", "starter", *at)
        second = self.in_force("starter", self.team)
        self.assertNotEqual(second, first)
        self.does("tom", "back", "starter@" + first, *at)
        self.assertNotIn(self.in_force("starter", self.team), (first, second))

        self.assertIn("declared at the top only", self.refused("tom", "install", "shell", *at))
        self.assertEqual(self.in_force("base"), everywhere)

        self.assertIn("no group " + self.team, self.refused("priya", "try", "install", "starter", *at))
        self.assertIn("no group " + self.team, self.refused("operator", "try", "install", "starter", *at))

        self.does("tom", "end", "starter", *at)
        self.assertIsNone(self.in_force("starter", self.team))

        self.does("operator", "install", "starter")                                   # for everyone, and at the group its own beside it
        self.does("tom", "install", "starter", *at)
        everyones, own = self.in_force("starter"), self.in_force("starter", self.team)
        self.assertEqual(self.in_force("starter", self.inner), own)
        self.assertNotEqual(everyones, own)
        self.does("operator", "end", "starter")
        self.assertRegex(self.does("operator", "try", "end", "shell", "base"), r"Base ends; \d+ packages in groups below still use it")
        self.assertEqual((self.in_force("starter"), self.in_force("starter", self.team)), (None, own))
        self.does("operator", "install", "starter")
        self.does("tom", "end", "starter", *at)
        self.assertEqual(self.in_force("starter", self.team), self.in_force("starter"))   # what holds from above is back

    def test_every_group_keeps_its_own_of_a_collection(self):
        """one package at a group, two groups inside it: what a tool files in one is seen there alone, and by the person who is in both"""
        self.does("operator", "install", "base", "shell")
        self.does("tom", "install", "boxes", "--at", self.team)
        mine, theirs = self.group("tom", "Mine", self.team), self.group("tom", "Theirs", self.team)
        tom, priya = (Records(HttpBrain(self.server.origin, self.server.path(name + ".token"))) for name in ("tom", "priya"))
        person = priya.answer("whoami", {})["caller"]
        priya.write([{"op": "link", "src": tom.answer("whoami", {})["caller"], "dst": person, "kind": "see"}])
        tom.write([{"op": "link", "src": person, "dst": theirs, "kind": "change"}])           # so she may join it; then only a member
        priya.write([{"op": "link", "src": person, "dst": theirs, "kind": "member"}])
        tom.write([{"op": "unlink", "src": person, "dst": theirs, "kind": "change"}])
        before = self.items(tom)
        for name, group in (("ours", mine), ("hers", theirs)):
            tom.answer("keep_item", {"name": name, "group": group})
        self.assertEqual(self.items(tom) - before, {"ours", "hers"})
        self.assertEqual(self.items(priya), {"hers"})
        priya.answer("keep_item", {"name": "from her", "group": theirs})
        self.assertEqual(self.items(tom) - before, {"ours", "hers", "from her"})
        ours = next(one["id"] for one in tom.of_kind("Item") if json.loads(one["body"])["name"] == "ours")
        for who, name, given, why in ((priya, "keep_item", {"name": "no", "group": mine}, "not a place you work in"),     # not in a group that is not theirs
                                      (tom, "keep_somewhere", {"name": "no"}, "a tool step may not do this"),           # nor in a guessed one
                                      (priya, "keep_somewhere", {"name": "no"}, "a tool step may not do this"),         # even when she works in one alone
                                      (tom, "keep_again", {"name": "no", "group": mine}, "a tool step may not do this"),   # nor what may have been there before
                                      (tom, "share_item", {"name": "no"}, "a tool step may not do this"),               # nor where the author alone chose
                                      (tom, "share_item_there", {"name": "no", "group": mine}, "a tool step may not do this"),   # a group named beside it makes it no better
                                      (tom, "take_item", {"item": ours, "group": theirs}, "a tool step may not do this")):   # nor what was there before
            with self.subTest(name), self.assertRaisesRegex(Refused, why):
                who.answer(name, given)
        self.assertEqual(self.items(tom) - before, {"ours", "hers", "from her"})
        listed = lambda who, group: {name for name in ("ours", "hers", "from her") if '\\"%s\\"' % name in json.dumps(who.answer("list_items", {"group": group}))}
        self.assertEqual((listed(tom, mine), listed(tom, theirs), listed(priya, theirs)), ({"ours"}, {"hers", "from her"}, {"hers", "from her"}))
        shared = {"op": "node", "as": "shared", "body": {"kind": "Collection", "name": "Tom's"}}
        thing = {"op": "node", "as": "new", "body": {"kind": "Item", "name": "no"}}
        for link, why in (({"dst": "shared", "kind": "in"}, "no place keeps its own"), ({"dst": mine, "kind": "see"}, "a link of kind in alone")):
            with self.subTest(why), self.assertRaisesRegex(Refused, why):                      # a place that would mean nothing is refused, not passed over
                tom.write([shared, thing, {"op": "link", "src": "new", "at": mine, **link}])

    def test_a_tool_does_not_choose_a_group_by_choosing_its_collection(self):
        """a tool that no operator vouched for names a collection that holds in one group alone: a thing goes only where the caller says, and only where that holds"""
        self.does("operator", "install", "base", "shell")
        here, there = self.group("tom", "Here again"), self.group("tom", "There")
        tom = Records(HttpBrain(self.server.origin, self.server.path("tom.token")))
        self.does("tom", "install", "boxes", "--at", there)
        theirs = next(one["id"] for one in tom.of_kind("Collection") if json.loads(one["body"]).get("name") == "Boxes" and json.loads(one["body"]).get("each"))
        before = self.items(tom)
        steps = [{"op": "node", "as": "new", "body": {"kind": "Item", "name": {"$in": "name"}}}, {"op": "link", "src": "new", "dst": theirs, "kind": "in"}]
        ask = {"type": "object", "properties": {k: {"type": "string"} for k in ("name", "group")}, "required": ["name", "group"]}
        tom.write([{"op": "node", "as": "setup", "body": {"kind": "Setup", "name": "stray", "version": 1}}, {"op": "link", "src": here, "dst": "setup", "kind": 110}]
                  + [one for name, calls in (("stray_unsaid", steps), ("stray_said", [steps[0], {**steps[1], "at": {"$in": "group"}}]))
                     for one in ({"op": "node", "as": name, "body": {"kind": "Tool", "name": name, "description": "Keep a thing.", "input_schema": ask, "calls": calls}},
                                 {"op": "link", "src": name, "dst": "setup", "kind": "in"})])
        for name, group, why in (("stray_unsaid", here, "a tool step may not do this"), ("stray_said", here, "not one where this holds")):
            with self.subTest(name), self.assertRaisesRegex(Refused, why):
                tom.answer(name, {"name": "no", "group": group})
        self.assertEqual(self.items(tom), before)
        tom.answer("stray_said", {"name": "there", "group": there})
        self.assertEqual(self.items(tom) - before, {"there"})
        self.does("tom", "end", "boxes", "--at", there)

    def test_a_groups_package_files_in_what_everyone_has(self):
        """a collection that a package for everyone brought, and a tool that a group's own package brought: the thing lands in the group's own box"""
        self.does("operator", "install", "base", "shell", "boxes")
        here = self.group("tom", "Here")
        self.does("tom", "install", "other", "--at", here)
        tom = Records(HttpBrain(self.server.origin, self.server.path("tom.token")))
        before = self.items(tom)
        tom.answer("keep_other", {"name": "theirs", "group": here})
        self.assertEqual(self.items(tom) - before, {"theirs"})
        self.assertNotIn("theirs", self.items(Records(HttpBrain(self.server.origin, self.server.path("priya.token")))))
        self.does("tom", "end", "other", "--at", here)
        self.does("operator", "end", "boxes")


if __name__ == "__main__":
    unittest.main()
