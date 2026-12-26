"""A word said twice in one class is refused, whatever the class: the last one would count, and a reader sees the first.
python3 pkg/tests/said_twice_test.py"""
import unittest

from where import FULL                              # noqa: F401  (it puts the installer on the path)
from pkg.read import Refused
from pkg.release import read_alone

HEAD = "from pkg import Collection, Declaration, Entry, Field, Group, Node, Package, Seeded, Tool, record\n"
CLASSES = {
    "Page(Seeded)": ("kind = Note", "inside = Box", 'body = {"name": "a"}', "once = True", 'owns = ["name"]'),
    "Depth(Declaration)": ('key = "core.depth"', "value = 1"),
    "Notes(Entry)": ('label = "Notes"', "kind = Note", "fixed = True"),
    "Box(Collection)": ('name = "Box"', "closed = True"),
    "Writers(Group)": ('name = "Writers"', 'text = "who writes"'),
    "Note(Node)": ("name = Field(required=True)",),
    "AddNote(Tool)": ('says = "Add a note"', "steps = []"),
}


def read(name, lines, more=""):
    text = "%s\n\nclass %s:\n    %s\n\n\npackage = Package(\"Notes\", \"1.0.0\")\n" % (HEAD, name, "\n    ".join(lines))
    return read_alone("notes", {"package.py": (text + more).encode()})


class SaidTwice(unittest.TestCase):
    def test_each_word_of_each_class(self):
        for name, lines in CLASSES.items():
            for line in lines:
                word = line.partition(" ")[0]
                with self.subTest(name, word=word), self.assertRaisesRegex(Refused, "%s: %s declared twice" % (name.partition("(")[0], word)):
                    read(name, (*lines, line))

    def test_inside_a_kinds_meta(self):
        for lines in (("class Meta:", '    written_by = ["AddNote"]', '    written_by = ["AddNote", "AnyTool"]'),
                      ("class Meta:", '    written_by = ["AddNote"]', "class Meta:", '    icon = "note"')):
            with self.subTest(lines[-1]), self.assertRaisesRegex(Refused, "(written_by|Meta) declared twice"):
                read("Note(Node)", ("name = Field(required=True)", *lines))

    def test_the_package_line(self):
        with self.assertRaisesRegex(Refused, "package declared twice"):
            read("Note(Node)", ("name = Field(required=True)",), 'package = Package("Notes", "2.0.0")\n')


if __name__ == "__main__":
    unittest.main()
