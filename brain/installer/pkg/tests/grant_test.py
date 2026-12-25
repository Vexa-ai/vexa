"""One form for who holds what: it makes the records the older words make, byte for byte, and can say nothing they could not.
python3 pkg/tests/grant_test.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import PACKAGES, SAMPLES                 # noqa: E402

from pkg.read import Refused, from_disk             # noqa: E402
from pkg.release import compile_package             # noqa: E402

SOURCES = from_disk(PACKAGES, SAMPLES)
UUID = "11111111-2222-4333-8444-555555555555"
PAGE = """
class WelcomePage(Seeded):
    kind = Item
    inside = Inbox
    body = {"name": "Welcome", "uid": "w1", "stage": "draft"}
    %s
"""


def compiled(collection="pass", group="pass", page="once = True"):
    declared = "class Inbox(Collection):\n    %s\n\n\nclass Writers(Group):\n    %s\n\n%s" % (collection, group, PAGE % page)

    def files_of(name):
        files = SOURCES(name)
        if name != "feed":
            return files
        text = files["package.py"].decode() if isinstance(files["package.py"], bytes) else files["package.py"]
        text = text.replace("class Inbox(Collection): pass", declared, 1).replace("from pkg import (", "from pkg import (Grant, Group, Seeded, ", 1)
        return dict(files, **{"package.py": text})
    parts = dict(compile_package(files_of, "feed"))
    return {path: text for path, text in parts.items() if path.startswith(("collections/", "groups/", "records/", "identity"))}


READERS = '["@identity:automations:sample", "@seed:automation-identity:%s"]' % UUID
SAME = [("collection", "readers = " + READERS, 'grants = [Grant("automations:sample", "see"), Grant("automation-identity:%s", "see")]' % UUID),
        ("group", 'members = ["@automation"]', 'grants = [Grant("own automation", "member")]'),
        ("page", "public = True", 'grants = [Grant("everyone", "see")]')]
REFUSED = [("collection", 'grants = [Grant("everyone", "see")]'),
           ("collection", 'grants = [Grant("automations:sample", "change")]'),
           ("collection", 'grants = [Grant("automations:sample", "see"), Grant("automations:sample", "see")]'),
           ("collection", 'grants = [Grant("automations:Sample; all", "see")]'),
           ("collection", "grants = []"),
           ("collection", 'grants = ["everyone"]'),
           ("group", 'grants = [Grant("everyone", "member")]'),
           ("group", 'grants = [Grant("automations:sample", "member")]'),
           ("group", 'key = "operator:other"; grants = [Grant("own automation", "member")]'),
           ("page", 'grants = [Grant("everyone", "change")]'),
           ("page", 'grants = [Grant("someone", "see")]'),
           ("page", 'once = True; grants = [Grant("everyone", "see")]')]


class OneForm(unittest.TestCase):
    def test_it_makes_the_same_records_as_the_older_word(self):
        plain = compiled()
        for place, older, form in SAME:
            with self.subTest(place):
                self.assertEqual(compiled(**{place: older}), compiled(**{place: form}))
                self.assertNotEqual(compiled(**{place: form}), plain)

    def test_it_can_give_nothing_the_older_words_could_not(self):
        for place, form in REFUSED:
            with self.subTest(form), self.assertRaises(Refused):
                compiled(**{place: form})

    def test_a_grant_is_said_once(self):
        for place, older, form in SAME:
            for both in (older + "; " + form, form + "; " + older):
                with self.subTest(both), self.assertRaisesRegex(Refused, "keep one"):
                    compiled(**{place: both})

    def test_a_package_py_may_import_it_outside_the_compiler_too(self):
        namespace = {}
        exec("from pkg import Grant", namespace)
        self.assertIn("Grant", namespace)


if __name__ == "__main__":
    unittest.main()
