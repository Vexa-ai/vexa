"""One tool name in a group's package and in everyone's, or in two groups' packages, on a real core: a member reaches both tools, always
knows whose each is, and no plain name runs another tool because somebody joined a group.

    python3 installer/pkg/tests/tool_names_real_core_test.py
Needs what at_a_group_real_core_test.py needs; else it is skipped.
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import at_a_group_real_core_test as g                                   # noqa: E402
from pkg.schema.records import Records                                   # noqa: E402
from pkg.send import HttpBrain                                           # noqa: E402

sys.path.insert(0, g.BRAIN)
from core.api.tools import tool_names                                    # noqa: E402


class SameName(g.AtAGroup):
    def records(self, name):
        return Records(HttpBrain(self.server.origin, self.server.path(name + ".token")))

    def listed(self, name):
        status, answer = self.records(name).brain.ask("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        self.assertEqual(status, 200)
        return {t["name"]: t for t in answer["result"]["tools"]}

    def boxes(self, words=None):
        """Boxes as everyone has it, or a version of the group's whose tool says so in its own description"""
        text = g.BOXES if words is None else g.BOXES.replace('"""Keep a thing in a group\'s own box."""', '"""%s"""' % words, 1)
        with open(os.path.join(self.root, "boxes", "package.py"), "w") as f: f.write(text)

    def full(self, name, package, group):
        return "%s__%s__%s" % (name, package, group.replace("-", "")[-12:])

    def test_a_member_calls_the_groups_tool_of_a_taken_name(self):
        self.does("operator", "install", "base", "shell")
        team = self.group("tom", "Same team")
        self.boxes("Everyone's own tool, keeping a thing.")
        self.does("tom", "install", "boxes", "--at", team)            # the group's landing comes first
        self.boxes()
        self.does("operator", "install", "boxes")
        priya_before = self.listed("priya")                                       # a person in no group
        listed, ours = self.listed("tom"), self.full("keep_item", "boxes", team)
        print("tom is offered:", sorted(n for n in listed if n.startswith("keep_item")))
        self.assertNotIn("Everyone's own", listed["keep_item"]["description"])   # (a) the plain name stays everyone's
        self.assertIn(ours, listed)                                               # red before: the group's tool is not offered at all
        self.assertTrue(listed[ours]["description"].startswith("Of the package «Boxes» at the group «Same team». «Everyone's own"))   # (c)
        said = self.records("tom").answer(ours, {"name": "the team's", "group": team})
        self.assertEqual(said["whose"], "Of the package «Boxes» at the group «Same team».")
        self.assertEqual(said["tool"], listed[ours]["_meta"]["brain/tool_node"])
        self.assertNotIn("whose", self.records("tom").answer("keep_item", {"name": "everyone's", "group": team}))
        self.boxes("Everyone's own tool, in a later version.")                  # (a) a later version keeps the full name
        self.does("tom", "install", "boxes", "--at", team)
        self.assertIn("later version", self.listed("tom")[ours]["description"])
        status, _ = self.records("tom").ask(self.full("keep_somewhere", "boxes", team), {"name": "anywhere"})
        self.assertEqual(status, 403)                                             # (d) no right comes with a name
        self.assertEqual(json.dumps(self.listed("priya")), json.dumps(priya_before))   # nothing moves for her, byte for byte

    def test_two_groups_with_one_name(self):
        self.does("operator", "install", "base", "shell", "boxes")
        mine, hers = self.group("tom", "Mine"), self.group("priya", "Hers")
        self.does("tom", "install", "other", "--at", mine)
        self.assertIn("keep_other", self.listed("tom"))
        self.does("priya", "install", "other", "--at", hers)
        self.join(self.records("tom"), hers, self.records("priya"))
        listed = self.listed("tom")
        both = sorted([self.full("keep_other", "other", mine), self.full("keep_other", "other", hers)])
        print("tom is offered:", sorted(n for n in listed if n.startswith("keep_other")))
        self.assertNotIn("keep_other", listed)                                   # (b) red before: the earlier landing wins silently
        self.assertEqual([n for n in both if n in listed], both)
        status, said = self.records("tom").ask("keep_other", {"name": "which", "group": mine})
        self.assertEqual((status, said.get("names")), (409, both))
        self.assertIn("names more than one tool", said.get("error", "") + json.dumps(said))
        self.assertEqual(self.records("tom").answer(self.full("keep_other", "other", mine), {"name": "mine", "group": mine})["whose"], "Of the package «Other» at the group «Mine».")
        self.assertIn("keep_other", self.listed("priya"))                        # she is in one group alone: her plain name still works

    def test_twenty_groups_with_one_name(self):
        """a person in twenty groups that each have the package: one full name a group, and nothing else grows"""
        self.does("operator", "install", "base", "shell", "boxes")
        before = self.listed("tom")
        made = [self.group("tom", "Twenty %d" % n) for n in range(20)]
        for one in made: self.does("tom", "install", "other", "--at", one)
        added = sorted(set(self.listed("tom")) - set(before))
        self.assertEqual(added, sorted(self.full("keep_other", "other", one) for one in made))
        for one in made: self.does("tom", "end", "other", "--at", one)
        self.assertEqual(self.listed("tom"), before)

    def test_an_operators_setup_with_a_tool_somebody_else_wrote(self):
        """landed for everyone by a link alone, its tool written by another person: a person in no group sees it as before, plain and with
        no words of the core"""
        operator, tom, priya = self.records("operator"), self.records("tom"), self.records("priya")
        setup = operator.write([{"op": "node", "body": {"kind": "Setup", "name": "by hand", "version": 1}}])[0]["id"]
        operator.write([{"op": "install"}, {"op": "link", "src": tool_names.EVERYONE, "dst": setup, "kind": 110}])
        operator.write([{"op": "link", "src": tom.answer("whoami", {})["caller"], "dst": setup, "kind": "change"}])
        ask = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}
        made = tom.write([{"op": "node", "as": "t", "body": {"kind": "Tool", "name": "note_by_hand", "description": "Keep a note.", "input_schema": ask,
                                                          "calls": [{"op": "node", "body": {"kind": "Note", "name": {"$in": "name"}}}]}},
                          {"op": "link", "src": "t", "dst": setup, "kind": "in"}])[0]["id"]
        tom.write([{"op": "link", "src": priya.answer("whoami", {})["caller"], "dst": made, "kind": "see"}])
        listed = self.listed("priya")
        self.assertEqual(listed["note_by_hand"]["description"], "«Keep a note.»")
        self.assertFalse([n for n in listed if n.startswith("note_by_hand__")])

    def join(self, who, group, by):
        person = who.answer("whoami", {})["caller"]
        who.write([{"op": "link", "src": by.answer("whoami", {})["caller"], "dst": person, "kind": "see"}])
        by.write([{"op": "link", "src": person, "dst": group, "kind": "change"}]); who.write([{"op": "link", "src": person, "dst": group, "kind": "member"}])
        by.write([{"op": "unlink", "src": person, "dst": group, "kind": "change"}])


for n in [n for n in dir(g.AtAGroup) if n.startswith("test_")]: delattr(g.AtAGroup, n)


EVERY, TEAM, OTHER = "00000000-0000-0000-0000-000000000001", "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000002"


def entry(name, tid, sid, vouched=False):
    return (name, {"id": tid, "name": name, "vouched": vouched}, sid, False)


class Naming(unittest.TestCase):
    """the rule alone, on made-up entries"""
    places = {"s1": None, "s2": (TEAM, "Boxes", "Team"), "s3": (OTHER, "Boxes", "Other")}

    def test_a_changed_letter_case_does_not_take_everyones_name(self):
        out = tool_names.named("me", [entry("keep", "t1", "s1", True), entry("Keep", "t2", "s2")], self.places)
        self.assertEqual(sorted(out), ["Keep__boxes__000000000001", "keep"])
        self.assertEqual(out.refused["Keep"], ["Keep__boxes__000000000001", "keep"])

    def test_a_name_that_looks_full_is_made_full(self):
        out = tool_names.named("me", [entry("keep__boxes__000000000002", "t2", "s2"), entry("keep", "t3", "s3"), entry("keep", "t1", "s1", True)],
                               self.places)
        self.assertEqual(out["keep"][0]["id"], "t1")
        self.assertEqual(out["keep__boxes__000000000002"][0]["id"], "t3")
        self.assertIn("keep__boxes__000000000002__boxes__000000000001", out)

    def test_two_tools_of_one_full_name_are_neither_guessed(self):
        twin = "cccccccc-0000-4000-8000-000000000001"                        # another place whose id ends as TEAM's
        out = tool_names.named("me", [entry("keep", "t2", "s2"), entry("keep", "t4", "s4")], dict(self.places, s4=(twin, "boxes", "Twin")))
        self.assertNotIn("keep", out)
        self.assertNotIn("keep__boxes__000000000001", out)
        self.assertEqual(out.owners["keep__boxes__000000000001"],
                         ["Of the package «Boxes» at the group «Team». Place %s." % TEAM, "Of the package «boxes» at the group «Twin». Place %s." % twin])
        with self.assertRaises(tool_names.errors.Fail) as said: tool_names.not_offered(out, "keep__boxes__000000000001")
        self.assertIn("«Twin»", said.exception.msg)

    def test_everyones_name_comes_first_whatever_the_order(self):
        out = tool_names.named("me", [entry("keep", "t2", "s2"), entry("keep", "t3", "s3"), entry("KEEP__boxes__000000000001", "t1", "s1", True)],
                               self.places)
        self.assertEqual(out["KEEP__boxes__000000000001"][0]["id"], "t1")
        self.assertNotIn("keep__boxes__000000000001", out)
        self.assertEqual(out["keep__boxes__000000000002"][0]["id"], "t3")

    def test_an_operators_setup_with_a_tool_of_another_is_everyones(self):
        given = [entry("keep", "t6", "s6"), entry("note", "t7", "s6")]
        out = tool_names.named("me", given, {}, {"s6"})
        self.assertEqual(list(out.items()), list(tool_names.named("me", given, None).items()))
        self.assertNotIn("whose", out["keep"][0])

    def test_no_place_known_names_every_tool_as_before(self):
        out = tool_names.named("me", [entry("keep", "t2", "s2"), entry("keep", "t3", "s3"), entry("note", "t5", "s5")], None)
        self.assertEqual([(n, t["id"]) for n, (t, _, _) in out.items()], [("keep", "t2"), ("note", "t5")])
        self.assertEqual((out.refused, out.owners), ({}, {}))

    def test_an_answer_keeps_its_own_whose(self):
        self.assertEqual(tool_names.told_whose({"whose": "the core's"}, {"whose": "its own"}), {"whose": "its own"})
        self.assertEqual(tool_names.told_whose({"whose": "the core's"}, {"results": []}), {"results": [], "whose": "the core's"})

    def test_a_setup_landed_with_no_package_is_no_ones_plain_name(self):
        out = tool_names.named("me", [entry("keep", "t1", "s1", True), entry("keep", "t5", "s5")], self.places)
        self.assertEqual(sorted(out), ["keep", "keep__setup__s5"])
        self.assertEqual(out["keep__setup__s5"][0]["whose"], "Of no package: a setup landed at a place you are in.")

    def test_one_place_alone_keeps_its_plain_name(self):
        out = tool_names.named("me", [entry("keep", "t2", "s2")], self.places)
        self.assertEqual(list(out), ["keep"])
        self.assertEqual(out["keep"][0]["whose"], "Of the package «Boxes» at the group «Team».")

    def test_everyones_list_keeps_its_order_and_bodies(self):
        given = [entry(n, "t%d" % i, "s1", True) for i, n in enumerate(("b", "a", "b", "c"))]
        out = tool_names.named("me", given, self.places)
        self.assertEqual([(n, t["id"]) for n, (t, _, _) in out.items()], [("b", "t0"), ("a", "t1"), ("c", "t3")])
        self.assertEqual(out.refused, {})
        self.assertNotIn("whose", out["b"][0])


if __name__ == "__main__":
    unittest.main()
