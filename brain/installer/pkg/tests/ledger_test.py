"""What stands beside a plan file (pkg/moves/sent.py): what was sent, the lock, and the plan itself, whole or not there.

    python3 installer/pkg/tests/ledger_test.py
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import again_test                                                        # noqa: E402
from pkg.moves import sent as ledger, batches                                     # noqa: E402
from pkg.moves.to_link import Unfit                                     # noqa: E402

LINK = {"op": "link", "src": "a", "dst": "b", "kind": 103}


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.path = folder.name, os.path.join(folder.name, "plan.json")

    def test_a_line_cut_short_is_passed_over_and_the_next_one_is_whole(self):
        sent = ledger.Sent(self.path)
        sent.answer(sent.ask("one", "write", [LINK]), "done", [{}])
        with open(self.path + ".sent", "a") as f:
            f.write('{"attempt": "one", "way": "wri')
        sent = ledger.Sent(self.path)
        sent.answer(sent.ask("one", "write", [dict(LINK, dst="c")]), "done", [{"existing": True}])
        sent = ledger.Sent(self.path)
        self.assertEqual(([one["came"] for one in sent.asked], sent.ours().links), (["done", "done"], {("a", "b", 103)}))

    def test_a_file_of_another_form_is_refused(self):
        with open(self.path + ".sent", "w") as f:
            f.write("0b7e6a52-0000-4000-8000-000000000001\n")
        with self.assertRaisesRegex(Unfit, "form that is not known"):
            ledger.Sent(self.path)

    def test_a_line_that_lacks_only_its_end_counts(self):
        sent = ledger.Sent(self.path)
        sent.ask("one", "write", [LINK])
        with open(self.path + ".sent", "rb+") as f:
            f.truncate(os.path.getsize(self.path + ".sent") - 1)
        sent = ledger.Sent(self.path)
        sent.answer(0, "done", [{}])
        self.assertEqual(ledger.Sent(self.path).ours().links, {("a", "b", 103)})

    def test_a_plan_is_there_whole_or_not_at_all(self):
        with mock.patch.object(json, "dump", side_effect=OSError("the disk is full")), self.assertRaises(OSError):
            batches.keep({"a": 1}, self.path)
        self.assertEqual(os.listdir(self.folder), [])
        batches.keep({"a": 1}, self.path)
        with self.assertRaisesRegex(Unfit, "there already"):
            batches.keep({"a": 2}, self.path)
        with open(self.path) as f:
            self.assertEqual(json.load(f), {"a": 1})
        self.assertEqual((os.listdir(self.folder), os.stat(self.path).st_mode & 0o777), (["plan.json"], 0o600))


class TwoRuns(unittest.TestCase):
    def test_a_second_run_on_the_same_files_does_nothing(self):
        for kind in (again_test.ToLink, again_test.ToRecord):
            with self.subTest(kind=kind.__name__):
                case = kind()
                case.setUp()
                self.addCleanup(case.doCleanups)
                for do in ("look", "write", "back"):
                    with ledger.alone(case.at), self.assertRaisesRegex(SystemExit, "another run"):
                        case.run_it(do)
                self.assertEqual((case.state(), sorted(os.listdir(case.at))), (case.before, ["held.json", "step.json"]))
                case.write()                                              # and it goes once the other has ended


if __name__ == "__main__":
    unittest.main()
