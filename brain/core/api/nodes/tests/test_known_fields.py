"""An operation with a field it does not take is refused before anything is asked, so a refusal never tells whether the Node it names is there."""

import unittest

from core.api.nodes.tests.stand_in import ANNA, use
from core.api.nodes.write import write
from core.api.request.refusal import Refusal

SOMEWHERE = "00000000-0000-0000-0000-0000000000c1"
WRONG = (
    {"op": "make", "body": {"kind": "Note"}, "links": [{"kind": "in", "dst": SOMEWHERE}]},
    {"op": "link", "src": SOMEWHERE, "dst": SOMEWHERE, "kind": "see", "untill": "2030-01-01T00:00:00Z"},      # a Right that would never end
    {"op": "edit", "id": SOMEWHERE, "change": {"fields": {"text": "bread"}}},
    {"op": "core_end_node", "id": SOMEWHERE},
)


class KnownFields(unittest.TestCase):
    def test_refused_before_anything_is_asked(self):
        for op in WRONG:
            with self.subTest(op=op):
                database = use()
                with self.assertRaises(Refusal) as said:
                    write(ANNA, [op])
                self.assertEqual((said.exception.status, said.exception.why), (400, "invalid"))
                self.assertEqual(database.asked, [])


if __name__ == "__main__":
    unittest.main()
