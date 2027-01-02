"""The Brain's own Kinds stand in two places, in the contract and in the database: they are the same. No database is needed."""
import json
import pathlib
import re
import unittest

BRAIN = pathlib.Path(__file__).resolve().parents[4]


class TheBrainsOwnKinds(unittest.TestCase):
    def test_the_database_knows_those_of_the_contract(self):
        said = json.loads((BRAIN / "shared/contracts/api/kinds.json").read_text(encoding="utf-8"))["kinds"]
        text = (BRAIN / "core/sql/packages/in-force.sql").read_text(encoding="utf-8")
        listed = re.search(r"FUNCTION core_kinds_of_core\(\).*?'\{([^}]*)\}'", text, re.S)[1].split(",")
        self.assertEqual(sorted(listed), sorted(said))
