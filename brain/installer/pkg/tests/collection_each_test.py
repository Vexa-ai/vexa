"""python3 installer/pkg/tests/collection_each_test.py · `each = True` on a Collection, and `at=arg.<x>` on the link that files in it: what they
become in the release, and what is refused."""
import ast
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES, SAMPLES                              # noqa: E402

from pkg.release import compile_package                                 # noqa: E402
from pkg.read import from_disk                                           # noqa: E402
from pkg.read import Refused                                             # noqa: E402
from pkg.words.tool import read_tool                               # noqa: E402
from pkg.words.tool_record import tool_node

SOURCES = from_disk(PACKAGES, SAMPLES)
TOOL = '''class FileOne(Tool):
    """File a record."""
    record = Field(max=36, required=True)
    group = Field(max=36, required=True)
    steps = [do.link(%s, frm=arg.record, to=arg.record, at=%s)]
'''
CODES = {"Filed": ["in"], "PartOf": ["in", "owned_by"], "About": 103}


FIND = """
class ListIt(Tool):
    \"\"\"List them.\"\"\"
    group = Field(max=36, required=True)
    steps = [do.find(kind="Item", %s)]
"""


def steps(link, at):
    return tool_node(read_tool(ast.parse(TOOL % (link, at)).body[0], "test"), "test", lambda t: t, CODES.get)["calls"]


def parts(inbox):
    """the release of Feed with its Inbox declared as `inbox`"""
    def sources(folder):
        files = SOURCES(folder)
        if folder != "feed":
            return files
        text = files["package.py"].decode() if isinstance(files["package.py"], bytes) else files["package.py"]
        old = "class Inbox(Collection): pass"
        assert old in text
        return dict(files, **{"package.py": text.replace(old, inbox, 1).encode()})
    return compile_package(sources, "feed")


class Each(unittest.TestCase):
    def test_every_group_keeps_its_own_and_whoever_has_the_package_sees_that_there_is_one(self):
        made = parts("class Inbox(Collection): each = True")
        self.assertIs(json.loads(made["collections/inbox.json"])["each"], True)
        self.assertIn("all", json.loads(made["collections/inbox.json.seed.json"])["see"])

    def test_without_the_word_nothing_changes(self):
        made = parts("class Inbox(Collection): pass")
        self.assertNotIn("each", json.loads(made["collections/inbox.json"]))
        self.assertNotIn("all", json.loads(made["collections/inbox.json.seed.json"]).get("see") or [])

    def test_what_it_does_not_go_with(self):
        for more in ("each = False", "each = 1", 'each = True; readers = ["@identity:automations:other"]', 'each = True; closed = {}'):
            with self.subTest(more), self.assertRaises(Refused):
                parts("class Inbox(Collection):\n    " + more.replace("; ", "\n    "))

    def test_a_tool_says_in_which_group(self):
        self.assertEqual([(s["kind"], s.get("at")) for s in steps("Filed", "arg.group")], [("in", {"$in": "group"})])
        self.assertEqual([(s["kind"], s.get("at")) for s in steps("PartOf", "arg.group")], [("in", {"$in": "group"}), ("owned_by", None)])

    def test_the_group_is_the_one_the_agent_names_and_only_where_something_is_filed(self):
        for link, at in (("Filed", '"01a2b386-0d5a-734f-b799-b295380fb52d"'), ("Filed", "it"), ("About", "arg.group")):
            with self.subTest(link=link, at=at), self.assertRaises(Refused):
                steps(link, at)

    def test_a_search_says_in_which_group_the_same_way(self):
        find = lambda how: tool_node(read_tool(ast.parse(FIND % how).body[0], "test"), "test", lambda t: t, CODES.get)["calls"]
        self.assertEqual(find('in_="@seed:collection:feed/inbox", at=arg.group')[0]["at"], {"$in": "group"})
        for how in ('in_="@seed:collection:feed/inbox", at="01a2b386-0d5a-734f-b799-b295380fb52d"', "at=arg.group"):
            with self.subTest(how), self.assertRaises(Refused):
                find(how)


if __name__ == "__main__":
    unittest.main()
