"""A name never comes to mean another Tool because a Group installed one that is called the same."""

import unittest

from core.api.language.tool import GENERAL
from core.api.request.forms import ALL
from core.api.request.refusal import Refusal
from core.api.tools.always_there import TOOLS
from core.api.tools.list import Tool
from core.api.tools.names import called, found

ACME, GLOBEX = "00000000-0000-4000-8000-0000000000c1", "00000000-0000-4000-8000-0000000000c2"


def tool(number, name, group):
    return Tool("00000000-0000-4000-8000-%012d" % number, 1, {"name": name, "steps": []}, None, "Tasks", group, number, group == ALL)


class Names(unittest.TestCase):
    def test_everybodys_keeps_its_name(self):
        ours, theirs = tool(1, "add_task", ALL), tool(2, "add_task", ACME)
        names, instead = called([theirs, ours])
        self.assertEqual(names["add_task"], ours)
        self.assertEqual(len(names), 2)
        self.assertEqual(found(names, instead, theirs.id)[1], theirs)

    def test_in_a_job_a_plain_name_is_that_of_its_own_tool(self):
        earlier, of_the_job = tool(1, "reached", ALL), tool(2, "reached", ALL)
        names, instead = called([earlier, of_the_job], {of_the_job.id})
        self.assertEqual(names["reached"], of_the_job)
        self.assertEqual(found(names, instead, earlier.id)[1], earlier)

    def test_two_of_groups_are_never_guessed(self):
        names, instead = called([tool(1, "add_task", ACME), tool(2, "add_task", GLOBEX)])
        with self.assertRaises(Refusal) as said: found(names, instead, "add_task")
        self.assertEqual((said.exception.status, said.exception.why), (409, "ambiguous"))

    def test_no_package_takes_a_general_name(self):
        names, _ = called([tool(1, "write", ALL)])
        self.assertNotIn("write", names)
        self.assertEqual(set(TOOLS), set(GENERAL))


if __name__ == "__main__": unittest.main()
