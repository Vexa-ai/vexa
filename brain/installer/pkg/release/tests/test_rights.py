"""Everything a release gives anyone is in one list."""
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg import release                                                 # noqa: E402
from pkg.read import Refused, from_disk                                 # noqa: E402
from pkg.release.leaks import check_leaks, leaks                        # noqa: E402

FULL = os.path.join(os.path.dirname(__file__), "..", "..", "tests", "full")


class Rights(unittest.TestCase):
    def test_no_grant_is_missing_from_the_list(self):
        records = release.records_of(release.compile_package(from_disk(FULL), "recorder"))
        listed = release.grants_of(records)
        self.assertEqual(len(listed), sum(len(one.get("grants", ())) for one in records))
        self.assertIn("@broker", {grant.holder for grant in listed})
        self.assertIn(("everyone", "see", "installed:recorder"), listed)

    def test_the_list_of_two_releases_is_compared_line_by_line(self):
        one = {"key": "a", "grants": [{"kind": "see", "holder": release.EVERYONE}]}
        two = {"key": "b", "grants": [{"kind": "change", "holder_key": "operator:group"}]}
        self.assertEqual(release.grants_of([two, one]), release.grants_of([one, two]))
        self.assertEqual(set(release.grants_of([one, two])) - set(release.grants_of([one])), {("operator:group", "change", "b")})

    def test_a_real_looking_address_is_refused(self):
        self.assertEqual(leaks({"package.py": "ann@x.example bo@example.com"}), [])
        with self.assertRaisesRegex(Refused, "an email on"):
            check_leaks({"package": "Notes", "version": "1.0.0"}, {"package.py": "ann@" + "mail" + ".org"})


if __name__ == "__main__":
    unittest.main()
