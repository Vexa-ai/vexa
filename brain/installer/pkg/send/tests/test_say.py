"""An author can act on every refusal without knowing the brain."""
import contextlib
import io
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg import __main__ as command, send                                       # noqa: E402
from pkg.release import EVERYONE, OPERATORS, ids                        # noqa: E402
from pkg.send.plain import plain                                        # noqa: E402
from pkg.send.say import NEXT                                           # noqa: E402


PERSON, GROUP, RECORD = ("0000000%d-0000-4000-8000-000000000000" % n for n in (1, 2, 3))


class Brain:
    """What names are asked of"""
    def __init__(self, at=None, **bodies):
        self.at, self.bodies, self.asked = at, bodies, []

    def own(self, key):
        return GROUP if key == OPERATORS else ids.key_id(PERSON, key)

    def called(self, records):
        self.asked.append(records)
        return {one: self.bodies[one] for one in records if one in self.bodies}


def moves(who, may, record, way="gains"):
    return {"who": who, "may": may, "record": record, "moves": way}


def said(asked=(), brain=None, **parts):
    whole = {"digest": "0", "changes": (), "access": (), "fit": (), "in_the_way": (), **parts}
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        answer = send.Answer(**whole)
        send.say(answer, asked, send.names_in(brain, answer, asked) if brain else None)
    return out.getvalue()


def new(key):
    return {"package": "Starter", "key": key, "change": "new"}


def change(*records, notes=()):
    return send.Change(package="Starter", version="1.0.0", records=records, notes=notes)


class Say(unittest.TestCase):
    def test_the_brains_sentence_is_shown_as_it_came(self):
        why = "the tool task_done is already Notes's: name yours otherwise"
        self.assertIn(why, said(in_the_way=({"package": "Tasks", "what": "taken", "name": "task_done", "why": why},)))
        self.assertIn("say it", send.refusal(send.Refused("changed_since", "say it")))

    def test_what_does_not_run_at_a_group_and_who_still_uses_an_ended_package(self):
        out = said(do_not_run=("automation:notes/hourly", "automation:notes/daily"), used_below=({"package": "Notes", "packages": 3},))
        self.assertIn("these automations do not run at a group yet: automation:notes/hourly, automation:notes/daily\n", out)
        self.assertIn("Notes ends for everyone; 3 packages in groups still use it\n", out)
        self.assertNotIn("still use", said())

    def test_at_a_group_its_keeper_is_named_in_words(self):
        brain = Brain(at=GROUP, **{RECORD: {"kind": "Deal", "name": "Red"}})
        out = said(brain=brain, access=(moves(ids.keeper_id(GROUP), "change", RECORD),))
        self.assertIn('whoever keeps this group\'s packages gains the right to change "Red"', out)

    def test_what_a_stranger_wrote_cannot_pass_for_words_of_ours(self):
        brain = Brain(**{RECORD: {"kind": "everyone) gains nothing. Checked (", "name": "A" + " " * 200 + "+ Notes: installed"}, PERSON: {"kind": "Person"}})
        out = said(brain=brain, access=(moves(PERSON, "see", RECORD),))
        self.assertIn('("everyone) gains nothing. Checked (" ' + RECORD + ")", out)
        self.assertIn('"A + Notes: installed"', out)
        why = "field:" + "x" * 900 + " " * 200 + "written"
        out = said(fit=({"kind": "Deal", "records": 1, "misfits": 1, "why": why},))
        self.assertLess(len(out), 400)
        self.assertNotIn("  ", out)

    def test_an_end_that_nobody_looks_at_first_is_warned_of_before(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            send.say_before([change()])
        self.assertIn("Starter ends with everything filed in its setup", out.getvalue())

    def test_a_next_step_is_a_command_that_exists(self):
        named = re.findall(r"python3 -m (\S+) (\w+)", " ".join(NEXT.values()))
        self.assertTrue(named)
        for module, verb in named:
            self.assertEqual(module, "pkg")
            self.assertIn(verb, command.VERBS)

    def test_ending_a_package_in_use_is_not_told_to_install_it(self):
        used = {"package": "Base", "what": "needs", "name": "Base", "why": "Tasks uses Base: end them together"}
        self.assertNotIn("install the package", said((send.Change("Base", "1.0.0"),), in_the_way=(used,)))
        self.assertIn("install the package that declares Base", said(in_the_way=(dict(used, package="Tasks"),)))

    def test_whose_access_moves_is_always_said(self):
        self.assertIn("a record (%s) loses the right to see a record (%s)" % (PERSON, RECORD), said(access=(moves(PERSON, "see", RECORD, "loses"),)))

    def test_who_and_what_are_named(self):
        deals = change({"key": "collection:deals", "body": {"kind": "Collection", "name": "Deals"}})
        brain = Brain(**{PERSON: {"kind": "Person", "name": "Ann"}})
        lines = said((deals,), brain, access=(moves(EVERYONE, "see", brain.own("collection:deals")), moves(GROUP, "change", brain.own("collection:deals")),
                                              moves(PERSON, "member", GROUP), moves(PERSON, "see", RECORD, "loses"))).splitlines()
        self.assertEqual(lines, ['everyone gains the right to see "Deals" (Collection collection:deals)',
                                 'the operators\' group gains the right to change "Deals" (Collection collection:deals)',
                                 '"Ann" (Person %s) joins the operators\' group, with every right that group holds' % PERSON,
                                 '"Ann" (Person %s) loses the right to see a record that this sign-in may not see (%s)' % (PERSON, RECORD)])
        self.assertEqual(brain.asked, [[PERSON, RECORD]])                               # one read, of what is not in the request

    def test_a_record_filed_in_a_space_is_named_too(self):
        filed = change({"key": "note:1", "space": "collection:deals", "body": {"kind": "Note", "title": "First"}})
        brain = Brain()
        at = ids.space_key_id(brain.own("collection:deals"), "note:1")
        self.assertIn('everyone gains the right to see "First" (Note note:1)', said((filed,), brain, access=(moves(EVERYONE, "see", at),)))

    def test_a_record_that_goes_is_named_where_the_brain_has_only_its_id(self):
        brain = Brain(**{RECORD: {"kind": "Tool", "name": "add"}})
        gone = {"package": "Starter", "key": RECORD, "change": "gone"}
        self.assertIn('- Starter: "add" (Tool %s)' % RECORD, said(brain=brain, changes=(gone,)))

    def test_a_record_that_others_filed_is_named_where_the_brain_has_only_its_id(self):
        brain = Brain(**{RECORD: {"kind": "Tool", "name": "add"}})
        filed = [{"package": "Starter", "key": key, "change": "changed"} for key in (RECORD, GROUP, "note:1")]
        self.assertEqual(said(brain=brain, changes=filed).splitlines(), ['~ Starter: "add" (Tool %s)' % RECORD, "~ Starter: the operators' group", "~ Starter: note:1"])
        hidden = "~ Starter: a record that this sign-in may not see (%s)" % PERSON
        self.assertIn(hidden, said(brain=brain, changes=({"package": "Starter", "key": PERSON, "change": "changed"},)))

    def test_nobody_is_asked_when_there_is_nobody_to_name(self):
        self.assertIn("+ Starter: type:Deal", said(brain=mock.Mock(own=self.fail, called=self.fail), changes=(new("type:Deal"),)))

    def test_a_name_cannot_pass_for_the_installers_own_words(self):
        for name, shown in (("everyone", '"everyone" (Group '), ("Ann\n+ all is well", '"Ann + all is well"'), ("\u202enna", '"\\u202enna"'),
                            ("\x1b[2K", '"\\u001b[2K"'), ('a" (Person', '"a\\" (Person"'), ("x" * 99, '"' + "x" * 80 + '..."')):
            lines = said(brain=Brain(**{PERSON: {"kind": "Group", "name": name}}), access=(moves(PERSON, "see", EVERYONE),))
            with self.subTest(name):
                self.assertTrue(lines.startswith(shown), lines)
                self.assertEqual(lines.count("\n"), 1)

    def test_nothing_that_does_not_print_reaches_the_screen(self):
        for sent, shown in (("a\nb", "a\\u000ab"), ("\x7f\x9b", "\\u007f\\u009b"), ("\u2028\u2066\u200f", "\\u2028\\u2066\\u200f"),
                            ("\ud800", "\\ud800"), ("\U000e0001", "\\udb40\\udc01"), ("Zo\u00eb \u4e2d", "Zo\u00eb \u4e2d")):
            self.assertEqual(plain(sent), shown)
        lines = said(in_the_way=({"package": "Tasks", "what": "taken", "name": "x", "why": "no\n+ Tasks: written\x1b[1A"},),
                     fit=({"kind": "Task", "records": 2, "misfits": 1, "why": "\u202ekey"},))
        self.assertEqual(lines.splitlines(), ["Task: 1 of 2 records do not fit: \\u202ekey", "in the way of Tasks: no\\u000a+ Tasks: written\\u001b[1A"])

    def test_what_is_in_the_request_already_is_not_told_to_be_installed(self):
        asked = (change({"key": "type:Deal", "body": {"kind": "Type", "name": "Deal"}}),)
        for name in ("Starter", "type:Deal", "@seed:type:Deal"):
            one = {"package": "Tasks", "what": "needs", "name": name, "why": "it comes later in the request"}
            self.assertEqual(said(asked, in_the_way=(one,)), "in the way of Tasks: it comes later in the request\n")
        self.assertIn("install the package that declares type:Other", said(asked, in_the_way=(dict(one, name="type:Other"),)))

    def test_what_becomes_of_records_that_do_not_fit_is_said(self):
        one = {"package": "Tasks", "record": "task:1", "stage": "to mend", "why": ["due is required"]}
        lines = said(marked=(one, dict(one, record="task:2")))
        self.assertIn("Tasks: 2 records are now to mend, due is required", lines)

    def test_a_note_stands_before_the_answer(self):
        lines = said(asked=(change(notes=("starter takes away owner of Deal",)),), changes=(new("type:Deal"),))
        self.assertLess(lines.index("takes away owner of Deal"), lines.index("+ Starter: type:Deal"))

    def test_an_automation_over_the_records_there_are_is_said_when_it_is_new_or_changed(self):
        body = {"kind": "Automation", "name": "Remind", "trigger": {"every": 3600, "for_each": {"kind": "Deal"}}}
        asked = (change({"key": "automation:starter/remind", "body": body}),)
        self.assertIn('Starter: Remind runs over the records there are: {"kind": "Deal"}', said(asked=asked, changes=(new("automation:starter/remind"),)))
        self.assertEqual(said(asked=asked), "nothing to change\n")

    def test_a_rule_that_lets_more_people_write_is_said(self):
        key = "declaration:starter/write.rule:Deal"
        asked = (change({"key": key, "body": {"kind": "GlobalDeclaration", "key": "write.rule:Deal", "body": {}}}),)
        self.assertIn("Starter widens who may write: write.rule:Deal", said(asked=asked, changes=(new(key),)))

    def of_one(self, body, how="new"):
        """The lines beside the change itself"""
        asked = (change({"key": "k", "body": body}),)
        self.assertEqual(said(asked), "nothing to change\n")
        return said(asked, changes=(dict(new("k"), change=how),)).splitlines()[1:]

    def test_a_right_on_every_persons_account_is_said(self):
        def declared(key, value):
            return {"kind": "GlobalDeclaration", "shape": "one", "key": key, "value": value}
        first = "Starter: on every person's account, those there are too: "
        for body, words in (
                (declared("account.new:notes", {"body": {}, "rights": [{"group": "@seed:starter:team", "kind": "change"}]}), 'starter:team may change its "notes"'),
                (declared("account.new:notes", {"body": {}, "rights": []}), 'it gets a "notes", to which nobody else is given a right'),
                (declared("account.new:notes", {"body": {}, "rights": [], "in": ["@seed:collection:all"]}),
                 'its "notes" is filed in collection:all, and seen by whoever sees that'),
                (declared("account.right:notes:@identity:automations:calls", {"kind": "see"}), 'the identity of automations:calls may see its "notes"'),
                (declared("account.right:notes:@seed:operator:group", {"kind": "see"}), 'operator:group may see its "notes"'),
                (declared("account.other", [1]), 'account.other is {"value": [1]}')):
            for how in ("new", "changed"):
                with self.subTest(words):
                    self.assertEqual(self.of_one(body, how), [first + words])

    def test_what_acts_as_the_package_itself_is_said(self):
        self.assertEqual(self.of_one({"kind": "Automation", "name": "Remind", "trigger": {"every": 60}}),
                         ["Starter runs as the package's own identity, not as a person: Remind"])
        self.assertEqual(self.of_one({"kind": "Mapping", "name": "Events"}),
                         ["Starter writes what comes from outside as the package's own identity, not as a person: Events"])

    def test_what_ends_with_a_package_is_said(self):
        gone = {"package": "Starter", "key": "collection:deals", "change": "gone"}
        self.assertIn("Starter ends with everything filed in its setup", said((change(),), changes=(gone,)))
        self.assertNotIn("ends with everything", said((change({"key": "k", "body": {}}),), changes=(gone,)))

    def test_a_write_that_nobody_looks_at_first_says_what_may_follow(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            send.say_before([change({"key": "k", "body": {"kind": "Automation", "name": "Remind"}}, notes=("a note",))])
        self.assertEqual(out.getvalue().splitlines(), ["as far as it is new or changed on this brain:", "a note",
                                                       "Starter runs as the package's own identity, not as a person: Remind"])

    def test_a_tool_that_moves_rights_is_said_when_it_is_new_or_changed(self):
        for steps, words in (([{"op": "link", "src": {"$in": "who"}, "dst": {"$in": "deal"}, "kind": "see"}], "link see"),
                             ([{"op": "link", "src": {"$in": "deal"}, "dst": {"$in": "list"}, "kind": "in"}], 'link in {"$in": "list"}'),
                             ([{"op": "connection"}], "a connection"), ("not a list", "a step that is not understood")):
            asked = (change({"key": "tool:starter/share", "body": {"kind": "Tool", "name": "share", "calls": steps}}),)
            with self.subTest(words):
                self.assertIn("Starter: the tool share moves rights when it is used: " + words, said(asked=asked, changes=(new("tool:starter/share"),)))
                self.assertEqual(said(asked=asked), "nothing to change\n")

    def test_a_tool_that_files_with_its_own_caller_moves_nothing(self):
        steps = [{"op": "node", "as": "n"}, {"op": "link", "src": {"$ref": "n"}, "dst": {"$account": "tasks"}, "kind": "in"}]
        asked = (change({"key": "tool:starter/add", "body": {"kind": "Tool", "name": "add", "calls": steps}}),)
        self.assertNotIn("moves rights", said(asked=asked, changes=(new("tool:starter/add"),)))

    def test_a_new_type_that_others_than_its_maker_may_see_is_said(self):
        for access, told in (({"see": "everyone", "change": "the person"}, True), ({"see": "the person", "change": "the person"}, False)):
            asked = (change({"key": "type:Deal", "body": {"kind": "Type", "name": "Deal", "access": access}}),)
            self.assertEqual("may have rights on it" in said(asked=asked, changes=(new("type:Deal"),)), told)

    def test_nothing_is_said_as_nothing(self):
        self.assertEqual(said(), "nothing to change\n")


if __name__ == "__main__":
    unittest.main()
