"""Does `verify` ask for the report in the words of the contract, and is a fault in an answer a fault?   It is a program, so it is loaded by its path."""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import types
import unittest
from collections import namedtuple
from unittest import mock

from shared import postgres
from shared.contracts import examples

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "verify")
LOADER = importlib.machinery.SourceFileLoader("verify", PATH)
verify = importlib.util.module_from_spec(importlib.util.spec_from_loader("verify", LOADER))
LOADER.exec_module(verify)
LINE = {"name": "late", "value": 0, "looked_at": "what was read", "left_out": False, "go_on": None}


class Reader:
    """The connection of core_reader. answers(what is asked) -> what is said to it"""

    def __init__(self, answers): self.answers = answers
    def __enter__(self): return self
    def __exit__(self, *_): pass

    def execute(self, sql, values=()):
        parts = "core_report_parts" in sql
        said = self.answers({"calls": "core_report_parts" if parts else "core_report", "with": {} if parts else dict(zip(("part", "after"), values))})
        if "refuses" in said: raise postgres.Error("refused", said["refuses"])
        rows = [namedtuple("Row", row)(**row) for row in said["rows"]]
        return types.SimpleNamespace(fetchall=lambda: rows)


def faults(*lines, must_be_nought=True):
    """What is wrong in a part that is answered with these lines, one each time it is asked."""
    answers = iter(lines)
    return list(verify.of_a_part(Reader(lambda asks: {"rows": [next(answers)]}), "late", must_be_nought))


class Verify(unittest.TestCase):
    def setUp(self): self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def test_contract_database(self):
        def do(asks, send):
            if asks["calls"] == "core_report":
                with contextlib.suppress(postgres.Error): verify.piece(Reader(send), *asks["with"].values())
                return
            only_parts = Reader(lambda asked: send(asked) if asked["calls"] == "core_report_parts" else {"rows": []})
            with mock.patch.dict(os.environ, VERIFY_DSN="made-up"), mock.patch.object(postgres, "connect", lambda *_, **__: only_parts), mock.patch.object(verify, "of_the_disk"): list(verify.of_the_database())
        examples.ask("database", "shared/deploy/run", do, "report")

    def test_what_is_a_fault(self):
        self.assertEqual(faults(LINE), [])
        self.assertEqual(faults({**LINE, "value": 2}), ["late is 2 and must be 0: what was read"])
        self.assertEqual(faults({**LINE, "value": 2}, must_be_nought=False), [])

    def test_a_disk_that_fills_up_is_said_before_it_is_full(self):
        for disk, taken, told in (("100Gi", 84, "disk_free_percent 16"), ("100Gi", 86, "disk_free_percent 14. TO DO: make room"), (None, 86, "nobody watches the disk")):
            reader = types.SimpleNamespace(execute=lambda sql, row=(disk, taken * 2 ** 30): types.SimpleNamespace(fetchone=lambda: row))
            self.assertTrue(verify.of_the_disk(reader).startswith(told), told)

    def test_the_pieces_are_added_up(self):
        self.assertEqual(faults({**LINE, "value": 1, "go_on": "00000000-0000-4000-8000-000000000001"}, {**LINE, "value": 2}), ["late is 3 and must be 0: what was read"])

    def test_what_was_not_looked_at_is_asked_once_more_and_is_never_nought(self):
        left_out = {**LINE, "value": None, "left_out": True, "looked_at": "somebody held it"}
        self.assertEqual(faults(left_out, LINE), [])
        self.assertEqual(faults(left_out, left_out), ["late must be 0 and was not looked at whole: somebody held it"])
        self.assertEqual(faults({**LINE, "value": None, "looked_at": "could not be read"}), ["late: could not be read"])


if __name__ == "__main__": unittest.main()
