"""A record's id is worked out from its key, the same way the brain does, so a release can name records that are not there yet."""
import os
import sys
import unittest
import uuid

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg.release.ids import key_id, space_key_id, with_ids              # noqa: E402

CALLER = "00000000-0000-4000-8000-0000000000aa"


class Ids(unittest.TestCase):
    def test_a_key_has_one_id_for_each_who_keeps_it(self):
        self.assertEqual(key_id(CALLER, "a"), key_id(CALLER, "a"))
        self.assertNotEqual(key_id(CALLER, "a"), key_id(str(uuid.uuid4()), "a"))
        self.assertNotEqual(key_id(CALLER, "a"), space_key_id(CALLER, "a"))

    def test_a_reference_becomes_the_id_and_the_rest_stays(self):
        self.assertEqual(with_ids('{"at": "@seed:a", "text": "@seed"}', lambda key: key_id(CALLER, key)),
                         '{"at": "%s", "text": "@seed"}' % key_id(CALLER, "a"))


if __name__ == "__main__":
    unittest.main()
