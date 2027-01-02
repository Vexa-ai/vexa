"""A Package comes from somebody else: it is read and never run, and what would harm whoever gets it goes no further."""
import os
import tempfile
import unittest

from installer import Refused
from installer.read.folder import files_of
from installer.read.package import read
from installer.tests.notes import WHOLE, WORDS


class Reading(unittest.TestCase):
    def refused(self, text, reason):
        with self.assertRaises(Refused) as no: read({"package.py": text})
        self.assertEqual(no.exception.reason, reason)
        return str(no.exception.why)

    def test_code_is_refused_and_not_run(self):
        with tempfile.TemporaryDirectory() as folder:
            there = os.path.join(folder, "it-ran")
            self.refused(WORDS + "open(%r, 'w')\n" % there, "miswritten")
            self.refused(WORDS + "import os\n", "miswritten")
            self.assertFalse(os.path.exists(there))

    def test_an_address_or_a_key_goes_no_further_and_is_not_repeated(self):
        for secret in ("anna@post.internal", "ghp_" + "a" * 24):
            with self.subTest(secret): self.assertNotIn(secret, self.refused(WHOLE + "\n# %s\n" % secret, "unsafe"))
        read({"package.py": WHOLE + "\n# anna@example.org\n"})               # a domain that is kept for examples is nobody's

    def test_a_link_does_not_bring_in_a_file_from_elsewhere(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.NamedTemporaryFile() as elsewhere:
            with open(os.path.join(folder, "package.py"), "w") as file: file.write(WHOLE)
            os.symlink(elsewhere.name, os.path.join(folder, "logo.svg"))
            with self.assertRaises(Refused) as no: files_of(folder)
        self.assertEqual(no.exception.reason, "unsafe")


if __name__ == "__main__": unittest.main()
