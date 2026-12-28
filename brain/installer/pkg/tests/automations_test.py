"""No mover starts an Automation that was not named: not by its write and not by its way back (pkg/moves/automations.py).

    python3 installer/pkg/tests/automations_test.py
"""
import copy
import functools
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from to_record_test import Brain                                         # noqa: E402
from moving import command, plan_file                                    # noqa: E402
from pkg.moves import automations, moves, batches                         # noqa: E402

LINK = ("link", "to-link", {"type": "Person", "field": "company", "target": "Company", "by": ["id"], "link": 102})
FACT = ("fact", "to-fact", {"type": "Person", "field": "summary", "fact": "summary", "as": "text"})
RECORD = ("record", "to-record", {"type": "Person", "field": "linked_in", "make": "Page", "as": "url", "link": 179})
FIELD = ("field", "to-field", {"type": "Person", "field": "summary", "to": "about"})
ON = {"create a page": {"on": "create", "kind": "Page"}, "create a person": {"on": "create", "kind": "Person"}, "change": {"on": "change", "kind": "Person"},
      "summary": {"on": "fact", "kind": "Person", "fact_kind": "summary"}, "company summary": {"on": "fact", "kind": "Company", "fact_kind": "summary"},
      "other fact": {"on": "fact", "kind": "Person", "fact_kind": "other"}, "left a job": {"on": "unlink", "kind": "Person", "link": 102},
      "lost a person": {"on": "unlink", "kind": "Company"}, "page gone": {"on": "unlink", "kind": "Page", "link": 179}, "end": {"on": "end", "kind": "Person"}}
STARTS = ((LINK, "left a job"), (FACT, "summary"), (RECORD, "page gone"), (FIELD, "change"))


def set_off(case):
    _, verb, move = case
    found = [{"id": name, "body": json.dumps({"kind": "Automation", "name": name, "trigger": trigger})} for name, trigger in ON.items()]
    return automations.touched(found, moves.VERBS[verb].touches(move))


class Which(unittest.TestCase):
    def test_what_each_move_and_its_way_back_starts(self):
        self.assertEqual(set_off(LINK), ["left a job", "lost a person"])
        self.assertEqual(set_off(FACT), ["summary"])
        self.assertEqual(set_off(RECORD), ["create a page", "page gone"])
        whoever_names_person = ["change", "create a person", "end", "left a job", "other fact", "summary"]       # an edit: one that writes the Type counts too
        self.assertEqual(set_off(FIELD), whoever_names_person)

    def test_one_trigger_of_a_list_and_one_of_an_unknown_form(self):
        found = lambda body: [{"id": "a", "body": json.dumps(dict(body, kind="Automation"))}]
        self.assertEqual(automations.touched(found({"trigger": [{"every": 60}, ON["summary"]]}), {"facts": [("Person", "summary")]}), ["a"])
        self.assertEqual(automations.touched(found({"trigger": {"on": "later", "kind": "Person"}}), {"facts": [("Person", "summary")]}), ["a"])
        self.assertEqual(automations.touched(found({"trigger": {"every": 60}, "steps": [{"do": "create", "kind": "Page"}]}), {"makes": ["Page"]}), ["a"])
        self.assertEqual(automations.touched(found({}), {"makes": ["Page"]}), [])


class Command(unittest.TestCase):
    def setUp(self):
        self.b = Brain()
        self.b.add("c", {"kind": "Company", "name": "Acme"})
        self.b.add("p", {"kind": "Person", "company": self.b.sid("c"), "summary": "Runs it", "linked_in": "https://www.linkedin.com/in/p"})
        self.b.links.add((self.b.sid("p"), "folder", "in"))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def automation(self, name, trigger):
        self.b.add(name, {"kind": "Automation", "name": name, "trigger": trigger})

    def run_it(self, steps, do, *more, at="run"):
        plan = plan_file(os.path.join(self.folder, "plan.json"), "Person", steps)
        return command(self.b, plan, do, os.path.join(self.folder, at), *more)

    def test_the_look_the_write_and_the_way_back_each_wait_for_the_name(self):
        for case, trigger in STARTS:
            with self.subTest(verb=case[1]):
                self.setUp()
                self.assertEqual(self.run_it([case], "look")[0], 0)
                self.automation("late", ON[trigger])                      # it came after the look
                with self.assertRaisesRegex(SystemExit, "late"):
                    self.run_it([case], "write")
                self.assertEqual(self.b.sent, [])
                self.assertEqual(self.run_it([case], "write", "--automations", "late")[0], 0)
                there = len(self.b.sent)
                with self.assertRaisesRegex(SystemExit, "late"):
                    self.run_it([case], "back")
                self.assertEqual(len(self.b.sent), there)
                self.assertEqual(self.run_it([case], "back", "--automations", "late")[0], 0)
                with self.assertRaisesRegex(SystemExit, "late"):
                    self.run_it([case], "look", at="another")
                self.assertEqual(os.listdir(os.path.join(self.folder, "another")), [])

    def test_one_that_comes_while_the_write_or_the_way_back_goes_stops_it(self):
        for n in range(9):
            self.b.add("more%d" % n, {"kind": "Person", "company": self.b.sid("c"), "summary": "Runs %d" % n, "linked_in": "https://www.linkedin.com/in/%d" % n})
            self.b.links.add((self.b.sid("more%d" % n), "folder", "in"))
        clean, real = copy.deepcopy(vars(self.b)), Brain.write
        for case, trigger in STARTS:
            for way in ("write", "back"):
                if (case, way) == (FACT, "back"):
                    continue                                              # it sends nothing: a fact is never taken back
                with self.subTest(verb=case[1], way=way):
                    vars(self.b).update(copy.deepcopy(clean))
                    self.b.refuse = lambda ops: False
                    at, mover = case[0] + way, moves.VERBS[case[1]]
                    self.run_it([case], "look", at=at)
                    if way == "back":
                        self.run_it([case], "write", at=at)
                    self.b.sent = []

                    def write(ops):
                        self.automation("late", ON[trigger])
                        return real(self.b, ops)
                    small = {word: functools.partial(getattr(mover, word), batch=1) for word in ("write", "back")}
                    with mock.patch.object(self.b, "write", write), mock.patch.object(batches, "WATCHED", 3), mock.patch.multiple(mover, **small):
                        code, said = self.run_it([case], way, at=at)
                    self.assertEqual((code, len(self.b.sent)), (1, 3), said)
                    self.assertIn("late", said)
                    self.assertEqual(self.run_it([case], way, "--automations", "late", at=at)[0], 0)

    def test_somebody_else_does_not_go_on_with_a_look(self):
        self.run_it([LINK, FACT], "look")
        self.b.caller = "somebody else"
        for do in moves.DO:
            with self.subTest(do=do), self.assertRaisesRegex(SystemExit, "not made by the person"):
                self.run_it([LINK, FACT], do)
        self.assertEqual(self.b.sent, [])

    def test_it_looks_before_each_step_again(self):
        self.run_it([LINK, FACT], "look")
        real = self.b.write

        def write(ops):
            self.automation("on summary", ON["summary"])                  # it comes while the first step goes
            return real(ops)
        with mock.patch.object(self.b, "write", write), self.assertRaisesRegex(SystemExit, "fact: on summary"):
            self.run_it([LINK, FACT], "write")
        self.assertEqual({op["op"] for ops in self.b.sent for op in ops}, {"link"})

    def test_a_name_given_at_the_look_holds_for_the_write_and_the_way_back(self):
        self.automation("known", ON["summary"])
        self.run_it([FACT], "look", "--automations", "known")
        self.assertEqual((self.run_it([FACT], "write")[0], self.run_it([FACT], "back")[0]), (0, 0))

    def test_it_asks_for_all_steps_before_the_first(self):
        self.automation("on summary", ON["summary"])
        self.automation("on leaving", ON["left a job"])
        with self.assertRaisesRegex(SystemExit, "link: on leaving\nfact: on summary"):
            self.run_it([LINK, FACT], "look")
        self.assertEqual(os.listdir(os.path.join(self.folder, "run")), [])
        self.assertEqual(self.run_it([LINK, FACT], "look", "--automations", "on leaving,on summary")[0], 0)
        self.automation("on a page", ON["page gone"])
        self.automation("on any leaving", ON["lost a person"])
        with self.assertRaisesRegex(SystemExit, "link: on any leaving$"):
            self.run_it([LINK, FACT], "write")
        self.assertEqual(self.b.sent, [])


if __name__ == "__main__":
    unittest.main()
