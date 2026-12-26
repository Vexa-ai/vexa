"""At a group with no collection of packages of its own, what is in force stands at its key alone."""
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg import release                                                 # noqa: E402
from pkg.install.install import unlisted                                # noqa: E402
from pkg.send.request import Change                                     # noqa: E402

IN_FORCE = {"key": "installed:notes", "body": {"kind": "Installed"}, "links": [{"kind": "in", "to": release.PACKAGES}]}
NOTE = {"key": "kind:Note", "body": {"kind": "Kind"}, "links": [{"kind": "in", "to": "operator:kinds"}]}


class Group:
    """Answers whether this place has its own collection; everyone's is there always"""
    def __init__(self, own):
        self.own = own

    def read(self, key, ended=False, here=False):
        return {"kind": "Collection"} if self.own or not here else None


class AtAGroup(unittest.TestCase):
    def records(self, own, *records):
        return list(unlisted(Group(own), [Change("Notes", "1.0.0", records)])[0].records)

    def test_only_the_record_in_force_loses_its_links(self):
        self.assertEqual(self.records(False, IN_FORCE, NOTE), [{"key": "installed:notes", "body": {"kind": "Installed"}}, NOTE])

    def test_a_group_with_its_own_collection_keeps_them(self):
        self.assertEqual(self.records(True, IN_FORCE, NOTE), [IN_FORCE, NOTE])

    def test_so_does_one_that_gets_its_collection_in_the_same_request(self):
        collection = {"key": release.PACKAGES, "body": {"kind": "Collection"}}
        self.assertEqual(self.records(False, collection, IN_FORCE), [collection, IN_FORCE])


if __name__ == "__main__":
    unittest.main()
