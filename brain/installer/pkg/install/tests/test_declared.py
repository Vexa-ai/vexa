"""A name that leads nowhere is refused; one that leads to a package which is not in force, or is known, is said."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from doubles.releases import StandInBrain                               # noqa: E402
from pkg import read                                                    # noqa: E402
from pkg.install import declared                                        # noqa: E402

FULL = os.path.join(os.path.dirname(__file__), "..", "..", "tests", "full")


def made(**references):
    """a release that refers to these kinds, by its declared list of them"""
    return {"release.json": json.dumps({"package": "Notes", "version": "1.0.0"}), "parts": references}


class Declared(unittest.TestCase):
    def setUp(self):
        for name, stand_in in (("references", lambda parts: {("kind", kind) for kind in parts["parts"].get("kinds", ())}),
                               ("names", lambda parts: set())):
            patch = mock.patch.object(declared.refs, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)
        self.folders = read.from_disk(FULL)

    def notes(self, *kinds, brain=None):
        return declared.refuse_undeclared(brain or StandInBrain(), [("notes", made(kinds=kinds))], self.folders)

    def test_nothing_is_asked_when_every_name_is_the_cores(self):
        self.assertEqual(self.notes("Type", "Tool"), {})

    def test_a_name_nobody_declares_is_refused(self):
        with self.assertRaisesRegex(read.Refused, "notes names Nothing|notes names kind Nothing"):
            self.notes("Nothing")

    def test_a_name_of_a_package_that_is_not_in_force_is_said(self):
        (note,) = self.notes("Article")["notes"]
        self.assertRegex(note, "Article of wiki, which this brain does not have")

    def test_a_known_one_is_said_and_let_through(self):
        with mock.patch.object(declared, "known", lambda: {"notes": {declared.refs.said("kind", "Nothing")}}):
            (note,) = self.notes("Nothing")["notes"]
        self.assertIn("which nobody declares", note)


if __name__ == "__main__":
    unittest.main()
