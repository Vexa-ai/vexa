"""Does an older Automation, Tool or Mapping stand still in the new Brain?   Half understood, it could write or send what nobody meant. No database."""
import unittest

import older                                            # first: it says where the Brain lies

from core.api.language.automation import check_automation  # noqa: E402
from core.api.language.mapping import check_mapping     # noqa: E402
from core.api.language.tool import check_tool           # noqa: E402

CHECKS = {"Automation": check_automation, "Tool": lambda body: check_tool(body, of_package=True), "Mapping": check_mapping}


class OlderTexts(unittest.TestCase):
    def test_the_check_of_now_refuses_every_older_example(self):
        with older.older_tree() as tree: texts = list(older.examples_of_the_language(tree))
        self.assertEqual({body["kind"] for _, body in texts}, set(CHECKS))
        for name, body in texts:
            with self.subTest(name): self.assertTrue(CHECKS[body["kind"]](body))


if __name__ == "__main__": unittest.main()
