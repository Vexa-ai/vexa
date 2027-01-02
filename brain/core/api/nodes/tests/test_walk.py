"""A walk goes past what the caller does not see, and not on from there."""

import datetime
import unittest

from core.api.nodes.form import Line
from core.api.nodes.tests.stand_in import ANNA, use
from core.api.nodes.walk import walk

START, SEEN, UNSEEN, BEHIND = ("00000000-0000-0000-0000-0000000000d%d" % number for number in range(1, 5))
LAST = (None, None, None, 1, None)
LINKS = {START: [(UNSEEN, False, False, None, None), (SEEN, False, True, None, None), LAST], SEEN: [(BEHIND, False, True, None, None), LAST],
         BEHIND: []}                                    # what is not seen has no line at all, not even the last one


def read(ids, wants):
    at = datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc)
    return [Line(id, "Note", 1, ANNA.account, ANNA.account, at, None, True, True, False, 2, False, None, "{}", None, None, None) for id in ids]


class Walk(unittest.TestCase):
    def test_it_goes_on_only_from_what_is_seen(self):
        asked = []
        use(core_access=[(START, True, True)], core_links_of=lambda node, **_: asked.append(node) or LINKS[node], core_read_nodes=read)
        given = walk(ANNA, START, "in", depth=3)
        self.assertEqual([node["path"] for node in given["nodes"]], [[SEEN], [SEEN, BEHIND]])
        self.assertEqual(asked, [START, SEEN, BEHIND])     # and one that was seen a moment ago, and is not now, ends the way and nothing else


if __name__ == "__main__":
    unittest.main()
