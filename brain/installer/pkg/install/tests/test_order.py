"""Packages go in after those they use, whatever order they were typed in; versions only go up."""
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg.install.install import by_use                                  # noqa: E402
from pkg.install.versions import above, next_patch, satisfies, with_version   # noqa: E402
from pkg.read import Refused                                            # noqa: E402


class Order(unittest.TestCase):
    def test_a_used_package_comes_first(self):
        self.assertEqual(by_use({"starter": {"base", "shell"}, "shell": {"base"}, "base": set()}), ["base", "shell", "starter"])

    def test_a_used_package_that_is_not_named_is_left_to_the_brain(self):
        self.assertEqual(by_use({"starter": {"base"}}), ["starter"])

    def test_a_circle_is_refused_and_named(self):
        with self.assertRaisesRegex(Refused, "a, b"):
            by_use({"a": {"b"}, "b": {"a"}})

    def test_ranges(self):
        for version, wanted, fits in (("1.9.0", "^1.60.0", False), ("1.60.1", "^1.60.0", True), ("2.0.0", "^1.60.0", False), ("0.30.9", "^0.30.6", True),
                                      ("0.31.0", "^0.30.6", False), ("0.0.4", "^0.0.3", False), ("1.2.3", "1.2.3", True), ("1.2.4", "1.2.3", False), ("1.4.0", "^1", True)):
            self.assertEqual(satisfies(version, wanted), fits, (version, wanted))
        self.assertTrue(above("1.10.0", "1.9.0"))
        self.assertEqual(next_patch("1.4.9"), "1.4.10")
        self.assertRaises(Refused, satisfies, "1.0.0", "~1.0")

    def test_the_version_is_written_into_the_package_line_only(self):
        source = ('"""Notes.\n\n    package = Package("Example", "9.9.9")\n"""\nfrom pkg import Package\n\n'
                  'package = Package("Notes", "1.0.0", uses={})\n').encode()
        written = with_version({"package.py": source}, "1.0.4")["package.py"]
        self.assertEqual(written, source.replace(b'"Notes", "1.0.0"', b'"Notes", "1.0.4"'))
        self.assertRaises(Refused, with_version, {"package.py": b'"""package = Package("A", "1.0.0")"""\n'}, "1.0.1")
        self.assertRaises(Refused, with_version, {"package.py": b'package = Package("A", "1.0.0")\x00\n'}, "1.0.1")


if __name__ == "__main__":
    unittest.main()
