"""A release is read by everyone signed in: an email address that may be a real person's stays out of it."""
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg.read import Refused                                            # noqa: E402
from pkg.release.records import check_leaks, leaks                        # noqa: E402


class Leaks(unittest.TestCase):
    def test_reserved_domains_are_no_leak(self):
        self.assertEqual(leaks({"a.py": "ann@x.example bo@example.com cy@a.test di@b.invalid"}), [])

    def test_our_own_domain_is_a_leak_like_any_other(self):
        self.assertEqual(leaks({"a.py": "ed@vexa.ai"}), ["a.py: an email on vexa.ai"])

    def test_a_key_or_a_token_is_a_leak(self):
        self.assertEqual(leaks({"a.py": "KEY = 'sk_live_" + "a1" * 12 + "'", "b.py": "token = ghp_short"}), ["a.py: a key or a token"])

    def test_a_real_domain_is_named_once_for_a_file(self):
        self.assertEqual(leaks({"a.py": "ann@Real-Mail.org, bo@real-mail.org"}), ["a.py: an email on real-mail.org"])

    def test_a_link_to_a_profile_is_no_email(self):
        self.assertEqual(leaks({"a.py": "https://social.dev/@ann"}), [])

    def test_the_release_is_refused_by_file_and_domain(self):
        with self.assertRaisesRegex(Refused, "Notes 1.0.0.*a.py: an email on real-mail.org"):
            check_leaks({"package": "Notes", "version": "1.0.0"}, {"a.py": "ann@real-mail.org"})


if __name__ == "__main__":
    unittest.main()
