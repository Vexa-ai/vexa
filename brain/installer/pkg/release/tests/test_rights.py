"""Everything a release gives anyone is in one list."""
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg.read import Refused, from_disk                                 # noqa: E402
from pkg.release.records import check_leaks, leaks                        # noqa: E402



class Rights(unittest.TestCase):
    def test_a_real_looking_address_is_refused(self):
        self.assertEqual(leaks({"package.py": "ann@x.example bo@example.com"}), [])
        with self.assertRaisesRegex(Refused, "an email on"):
            check_leaks({"package": "Notes", "version": "1.0.0"}, {"package.py": "ann@" + "mail" + ".org"})


if __name__ == "__main__":
    unittest.main()
