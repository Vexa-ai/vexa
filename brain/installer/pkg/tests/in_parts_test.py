"""An install too large for one request is cut into parts in its order, givers first, each under what the brain takes in one."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pkg import __main__ as command                                     # noqa: E402
from pkg.send import Change                                             # noqa: E402


def change(name, size):
    return Change(name, "1.0.0", ({"key": "note:" + name.lower(), "body": {"kind": "Note", "text": "x" * size}},))


class InParts(unittest.TestCase):
    def test_a_small_install_is_one_part(self):
        with mock.patch.object(command, "core_body_max", lambda: 10_000):
            self.assertEqual(len(command.under_the_cap([change("Base", 100), change("Wiki", 100)])), 1)

    def test_a_large_one_is_cut_in_its_order(self):
        changes = [change("Base", 4000), change("Shell", 4000), change("Wiki", 4000)]
        with mock.patch.object(command, "core_body_max", lambda: 10_000):
            parts = command.under_the_cap(changes)
        self.assertEqual([[one.package for one in part] for part in parts], [["Base", "Shell"], ["Wiki"]])

    def stopped(self, answers):
        """what a stop says was written, when the parts answer so"""
        parts = [[change("Base", 1)], [change("Wiki", 1)]]
        whole = command.main
        with mock.patch.object(command, "read_changes", lambda *a: parts[0] + parts[1]), mock.patch.object(command, "under_the_cap", lambda changes: parts), \
                mock.patch.object(command, "main", side_effect=answers), mock.patch.object(command.send, "tell"), mock.patch.object(command.send, "log"), \
                self.assertRaises(KeyboardInterrupt) as stop:
            whole(["install", "base", "wiki"], brain=object())
        return stop.exception.written

    def test_a_stop_says_what_is_in_and_what_is_not_known(self):
        sent = KeyboardInterrupt()
        sent.written = "it is not known"
        self.assertEqual(self.stopped([0, sent]), "of the part it was at, it is not known; in so far: Base; the same command goes on from there")
        self.assertEqual(self.stopped([KeyboardInterrupt()]), "of the part it was at, nothing was written; in so far: nothing; the same command goes on from there")


if __name__ == "__main__":
    unittest.main()
