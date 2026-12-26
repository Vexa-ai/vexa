"""One package on a brain provides the view catalog, read by its role and never by its name: a new version of it is checked against its
own new catalog, every other package against the one in force, and a second provider is refused."""
import sys
import unittest

import where                                             # noqa: F401  (makes `import pkg` work)
from pkg.read import Refused
from pkg.words.page import installed_provider


class Package:                                           # a package that was read: only what the role asks of it
    def __init__(self, name, version, provides=()):
        self.line = {"name": name, "version": version, **({"provides": list(provides)} if provides else {})}


IN_FORCE, NEXT = Package("Shell", "2.5.0", ["view.catalog"]), Package("Shell", "2.6.0", ["view.catalog"])
SECOND, USER = Package("Other", "1.0.0", ["view.catalog"]), Package("Calls", "1.0.0")


class Role(unittest.TestCase):
    def test_a_package_that_uses_the_catalog_gets_the_one_in_force(self):
        self.assertIs(installed_provider(USER, lambda: IN_FORCE), IN_FORCE)

    def test_a_new_version_of_the_provider_is_its_own(self):
        self.assertIs(installed_provider(NEXT, lambda: IN_FORCE), NEXT)

    def test_the_first_provider_is_its_own(self):
        self.assertIs(installed_provider(SECOND, lambda: None), SECOND)
        self.assertIsNone(installed_provider(USER, lambda: None))

    def test_a_second_provider_is_refused_and_both_are_named(self):
        with self.assertRaisesRegex(Refused, "Other: provides view.catalog, and Shell 2.5.0 is the installed provider"):
            installed_provider(SECOND, lambda: IN_FORCE)


if __name__ == "__main__":
    sys.exit(not unittest.main(exit=False).result.wasSuccessful())
