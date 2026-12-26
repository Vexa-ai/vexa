"""One form for who holds what: it makes the records the older words make, byte for byte, and beyond them only a right of the
package's own Group on its own Collection.
python3 pkg/tests/grant_test.py"""
import json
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


def compiled(collection="pass", group="pass", page="once = True", told=()):
    declared = "class Inbox(Collection):\n    %s\n\n\nclass Writers(Group):\n    %s\n\n%s" % (collection, group, PAGE % page)

    def files_of(name):
        files = SOURCES(name)
        if name != "feed":
            return files
        text = files["package.py"].decode() if isinstance(files["package.py"], bytes) else files["package.py"]
        text = text.replace("class Inbox(Collection): pass", declared, 1).replace("from pkg import (", "from pkg import (Grant, Group, Seeded, ", 1)
        return dict(files, **{"package.py": text})
    parts = dict(compile_package(files_of, "feed"))
    return {path: text for path, text in parts.items() if path.startswith(("collections/", "groups/", "records/", "identity") + told)}


READERS = '["@identity:automations:sample", "@seed:automation-identity:%s"]' % UUID
SAME = [("collection", "readers = " + READERS, 'grants = [Grant("automations:sample", "see"), Grant("automation-identity:%s", "see")]' % UUID),
        ("group", 'members = ["@automation"]', 'grants = [Grant("own automation", "member")]'),
        ("page", "public = True", 'grants = [Grant("everyone", "see")]')]
OWN = 'grants = [Grant("group:Writers", "%s")]'
REFUSED = [("collection", OWN % "member"), ("collection", OWN % "owner"),
           ("collection", 'grants = [Grant("group:Nobody", "see")]'),
           ("collection", 'grants = [Grant("group:operator", "see")]'),
           ("collection", 'grants = [Grant("group:feed/writers", "change")]'),
           ("collection", 'grants = [Grant("group:Writers", "see"), Grant("group:Writers", "change")]'),
           ("collection", 'grants = [Grant("group:Writers", "see"), Grant("everyone", "see")]'),
           ("collection", 'closed = {}; ' + OWN % "see"),
           ("collection", 'space = Writers; ' + OWN % "see"),
           ("page", 'grants = [Grant("group:Writers", "see")]'),
           ("group", 'grants = [Grant("group:Writers", "member")]'),
           ("collection", 'grants = [Grant("everyone", "see")]'),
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

    def test_the_packages_own_group_sees_or_changes_its_collection(self):
        plain, seed = compiled(), "collections/inbox.json.seed.json"
        before = json.loads(plain[seed])
        for right, other in (("see", "change"), ("change", "see")):
            parts = compiled(collection=OWN % right, told=("release.json",))
            now, said = json.loads(parts.pop(seed)), json.loads(parts.pop("release.json"))
            self.assertEqual(said["rights"], [["group:feed/writers", "collection:feed/inbox", right]], "the release lists it, so that an update can end it")
            self.assertEqual(now[right], before[right] + ["@seed:group:feed/writers"])
            self.assertEqual(now[other], before[other])
            self.assertEqual(parts, {path: text for path, text in plain.items() if path != seed}, "nothing else is made")
        self.assertNotIn("rights", json.loads(compiled(told=("release.json",))["release.json"]))

    def test_a_group_stands_beside_another_packages_automations(self):
        both = 'grants = [Grant("automations:sample", "see"), Grant("group:Writers", "change")]'
        made = json.loads(compiled(collection=both)["collections/inbox.json.seed.json"])
        self.assertIn("@identity:automations:sample", made["see"])
        self.assertIn("@seed:group:feed/writers", made["change"])
        self.assertNotIn("@identity:automations:sample", made["change"])

    def test_a_core_group_is_given_nothing_at_any_key(self):
        for key in ("group:audiences/team", "account-group:x", "core:all"):
            with self.subTest(key), self.assertRaises(Refused):
                compiled(collection=OWN % "see", group='key = "%s"' % key)

    def test_a_collection_of_base_takes_no_grant(self):
        def files_of(name):
            files = SOURCES(name)
            if name != "base":
                return files
            return dict(files, **{"package.py": bytes(files["package.py"]) + b"\n\nclass Lent(Collection):\n    grants = [Grant('automations:sample', 'see')]\n"})
        with self.assertRaisesRegex(Refused, "never on one of Base"):
            dict(compile_package(files_of, "feed"))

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
