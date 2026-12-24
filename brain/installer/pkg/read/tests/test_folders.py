"""A release holds the package's own files, whatever a link in its folder leads to."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg import read                                                    # noqa: E402

STARTER = os.path.join(os.path.dirname(os.path.abspath(__file__)), *[".."] * 4, "packages", "starter")


class Links(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.folder, self.outside = os.path.join(holder.name, "starter"), os.path.join(holder.name, "starter-private")
        shutil.copytree(STARTER, self.folder)
        os.mkdir(self.outside)
        with open(os.path.join(self.outside, "keys.txt"), "w") as f:
            f.write("not for a release")

    def test_a_link_out_of_the_folder_is_refused_whatever_it_is(self):
        os.mkdir(os.path.join(self.folder, "deep"))
        for name, target in (("notes.md", "keys.txt"), ("models.py", "keys.txt"), ("deep/one.svg", "keys.txt"), ("ui-more", ""), ("gone.txt", "no-such-file")):
            path = os.path.join(self.folder, name)
            os.symlink(os.path.join(self.outside, target), path)
            with self.subTest(name), self.assertRaisesRegex(read.Refused, "starter: %s is a link out of" % name):
                read.files(self.folder)
            os.remove(path)

    def test_a_link_within_the_folder_and_a_folder_reached_by_a_link_are_no_matter(self):
        whole = read.files(self.folder)
        os.symlink("package.py", os.path.join(self.folder, "again.txt"))
        os.symlink(self.folder, os.path.join(self.outside, "starter"))
        self.assertEqual(read.files(os.path.join(self.outside, "starter")), whole)


if __name__ == "__main__":
    unittest.main()
