"""A release says which lines it came from. Runs on a Git work tree made for the test, and on a copy without Git."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg.install import source                                          # noqa: E402

LINE = 'from pkg import Package\n\npackage = Package("Notes", "1.0.0", uses={})\n'


class Source(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.top, self.folder = holder.name, os.path.join(holder.name, "notes")
        os.mkdir(self.folder)
        self.write("package.py", LINE)

    def write(self, name, text):
        with open(os.path.join(self.folder, name), "w") as f:
            f.write(text)

    def commit(self):
        for args in (["init", "-q"], ["add", "."], ["-c", "user.name=a", "-c", "user.email=a@x.example", "-c", "commit.gpgsign=false", "commit", "-qm", "one"]):
            subprocess.run(["git", "-C", self.top, *args], check=True)

    def test_a_clean_tree_is_its_commit(self):
        self.commit()
        said = source.source_of(self.folder)
        self.assertRegex(said["commit"], "^[0-9a-f]{40}$")
        self.assertIsNone(said["patch_sha256"])

    def test_an_edit_and_a_new_file_show_as_a_patch(self):
        self.commit()
        self.write("new.txt", "two")
        added = source.source_of(self.folder)["patch_sha256"]
        self.write("package.py", LINE + "# more\n")
        edited = source.source_of(self.folder)["patch_sha256"]
        self.assertTrue(added and edited and added != edited)

    def test_a_folder_in_no_work_tree_says_its_files(self):
        said = source.source_of(self.folder)
        self.assertIsNone(said["commit"])
        self.assertRegex(said["files_sha256"], "^[0-9a-f]{64}$")

    def test_an_edited_installer_says_so(self):
        with mock.patch.object(source, "head", lambda folder: "c0"), mock.patch.object(source, "patch_of", lambda folder: b"x"):
            self.assertEqual(source.installer(), "c0+changed")

    def test_a_copy_without_git_says_its_build(self):
        with mock.patch.object(source, "head", lambda folder: None), mock.patch.object(source.released_copy, "build_of", lambda: "1.0.0"):
            self.assertEqual(source.installer(), "1.0.0")

    def test_a_copy_that_differs_from_its_list_is_refused(self):
        def differs():
            raise source.released_copy.Differs("1 files differ")
        with mock.patch.object(source, "head", lambda folder: None), mock.patch.object(source.released_copy, "build_of", differs):
            self.assertRaises(source.Refused, source.installer)


if __name__ == "__main__":
    unittest.main()
