"""An answer that is full names every Node it does not hold: one that is neither given nor named would be lost to whoever asked, and nobody would know."""

import datetime
import json
import unittest

from core.api.nodes.read import get_nodes
from core.api.nodes.size import fit
from core.api.nodes.tests.stand_in import ANNA, use

IDS = ["00000000-0000-0000-0000-%012d" % number for number in range(130)]
NOT_THERE = {IDS[1], IDS[70], IDS[129]}
TEXT = json.dumps({"kind": "Note", "text": "x" * 30_000})


def read(ids, wants):
    """As core_read_nodes does it: until so much is read, then a line with the id alone."""
    room, at = wants.get("bytes"), datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc)
    for number, id in enumerate(id for id in ids if id not in NOT_THERE):
        if room is not None and room <= 0 and number: yield (id, *[None] * 16)
        else:
            body = TEXT if "body" in wants else None
            if room is not None: room -= len(body or "")
            yield (id, "Note", 1, ANNA.account, ANNA.account, at, None, True, True, False, len(TEXT), False, None, body, None, None, None)


class Unread(unittest.TestCase):
    def test_each_node_is_given_or_unread_or_missing(self):
        use(core_read_nodes=lambda ids, wants: list(read(ids, wants)))
        given = get_nodes(ANNA, IDS, {"pieces": ["body"]})
        nodes = [node["id"] for node in given["nodes"]]
        self.assertEqual(set(given["missing"]), NOT_THERE)
        self.assertEqual(nodes + given["unread"], [id for id in IDS if id not in NOT_THERE])
        self.assertTrue(10 < len(nodes) < 40)

    def test_a_node_too_long_for_a_short_answer_takes_no_room_from_the_others(self):
        use(core_read_nodes=lambda ids, wants: list(read(ids, wants)))
        given = get_nodes(ANNA, IDS[2:12], {"pieces": ["body"], "bytes": 20_000})
        self.assertEqual((len(given["nodes"]), given["unread"]), (10, []))
        self.assertTrue(all(node["left_out"][0]["name"] == "body" for node in given["nodes"]))

    def test_what_was_named_before_stays_named(self):
        nodes = [{"id": id, "body": {"text": "x" * 100}} for id in IDS[:3]]
        self.assertEqual(fit({"nodes": nodes, "unread": [IDS[9]]}, 240)["unread"][-1], IDS[9])


if __name__ == "__main__": unittest.main()
