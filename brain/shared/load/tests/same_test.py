"""Does the comparison see what it must, and no more?   Nothing is started."""
import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from answers import before, questions, same  # noqa: E402
from answers.world import PEOPLE  # noqa: E402

NOW = datetime.datetime(2026, 5, 1, 12, tzinfo=datetime.timezone.utc)
A, B = PEOPLE["ann"], PEOPLE["bob"]


class Same(unittest.TestCase):
    def test_what_may_differ_is_taken_out(self):
        self.assertEqual(same.plain({"id": A, "at": "2026-05-01T11:59:00.5+00:00", "next": "x" * 40, "fact": 7}, {A: "@ann"}, NOW),
                         {"id": "@ann", "at": "<now>", "next": "<place>", "fact": "<count>"})

    def test_what_may_not_differ_stays(self):
        kept = {"due": "2026-02-03T10:00:00Z", "rank": 3, "rev": 2, "may_change": True, "body": "text"}
        self.assertEqual(same.plain(kept, {}, NOW), kept)

    def test_who_sees_more_is_told_from_what_is_said_otherwise(self):
        def row(*ids): return {"nodes": [{"id": id} for id in ids]}
        for old, new, sort in (((200, row(A)), (200, row(A, B)), "access"), ((200, row(A, B)), (200, row(B, A)), "answer"),
                               ((404, {"error": "x"}), (200, {}), "access"), ((404, {"error": "x"}), (403, {"error": "x"}), "access"),
                               ((400, {"error": "x"}), (400, {"error": "y"}), "words"),
                               ((400, {"error": "x", "reason": "a"}), (400, {"error": "x", "reason": "b"}), "answer")):
            self.assertEqual(same.sort_of(old, new), sort, (old, new))

    def test_no_question_is_lost(self):
        old, new = {"a": (200, 1), "b": (200, [1, 2])}, {"b": (200, [1, 3]), "c": (200, 1)}
        self.assertEqual({(sort, name) for sort, name, _ in same.differences(old, new)}, {("answer", "a"), ("answer", "b"), ("answer", "c")})
        self.assertEqual(same.differences(old, old), [])

    def test_each_question_has_a_name_of_its_own(self):
        names = [name for name, _ in questions.reads() + questions.reads_of_today()]
        self.assertEqual(len(names), len(set(names)))


class Before(unittest.TestCase):
    """A wrong word here would show as a difference that is none, or hide one."""

    def test_a_condition(self):
        self.assertEqual(before.condition(questions.WHERE["nested"]),
                         {"all": [{"path": "record.state", "op": "ne", "value": "done"},
                                  {"any": [{"path": "record.rank", "op": "gt", "value": 15}, {"path": "record.name", "op": "contains", "value": "amber"}]}]})

    def test_a_write(self):
        self.assertEqual(before.batch({"ops": [{"op": "link", "src": "$n", "dst": A, "kind": "in"}, {"op": "end", "id": A}], "try_only": True}),
                         {"ops": [{"op": "link", "src": "n", "dst": A, "kind": "in"}, {"op": "end", "id": A, "reason": "obsolete"}], "dry_run": True})

    def test_an_answer(self):
        said = {"results": [{"id": A, "rev": 2, "body": {"kind": "Task"}, "can_change": False}], "cursor": "x"}
        self.assertEqual(before.answer_of(said), {"nodes": [{"id": A, "kind": "Task", "rev": 2, "body": {"kind": "Task"}, "may_change": False}], "next": "x"})


if __name__ == "__main__":
    unittest.main()
