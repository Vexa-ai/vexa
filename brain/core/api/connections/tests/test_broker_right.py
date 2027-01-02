"""One's own key is offered only to people one works with: whoever is let use it spends its owner's money."""

import unittest
from unittest import mock

from core.api.connections import broker_right, connect
from core.api.connections.tests.stand_in import ANNA, BORIS, KEYED, NOTES, TEAM, by_hand
from core.api.request.refusal import Refusal

GROUPS = {"groups": [{"id": TEAM, "body": {"kind": "Group", "name": "The team"}, "name": "The team", "keeper": True, "for_work": True},
                     {"id": NOTES, "body": {"kind": "Group", "name": "Keepers"}, "name": "Keepers", "keeper": True, "for_work": False}]}


class SharedUse(unittest.TestCase):
    def test_the_keepers_of_a_group_are_no_team(self):
        with mock.patch.object(broker_right.whoami, "who_am_i", lambda eyes: GROUPS), \
             mock.patch.object(broker_right, "people", lambda eyes, **more: {"people": [{"id": ANNA}, {"id": BORIS}]}):
            self.assertEqual(broker_right.groups_to_share_with(ANNA), [(TEAM, "The team")])
            self.assertRaises(Refusal, broker_right.group_named, ANNA, NOTES)

    def test_every_group_is_offered_and_the_others_it_is_shared_with_stay(self):
        """Anna's key is shared with two Groups of ten. She presses «Save», and only what stood chosen there may end."""
        teams = ["00000000-0000-4000-8000-0000000001%02d" % number for number in range(10)]
        groups = {"groups": [{"id": id, "name": "Team %d" % at, "for_work": True} for at, id in enumerate(teams)]}
        wrote, anna, found = [], by_hand(ANNA), mock.Mock(id=KEYED)
        with mock.patch.object(broker_right.whoami, "who_am_i", lambda eyes: groups), mock.patch.object(broker_right, "_let_read"), mock.patch.object(broker_right, "own_ones", lambda *who: []), \
             mock.patch.object(broker_right, "people", lambda eyes, **more: {"people": [{"id": ANNA}, {"id": BORIS}]}), \
             mock.patch.object(broker_right.read, "get_node", lambda *what: {"links": [{"id": id, "way": "out"} for id in (teams[0], teams[8])]}), \
             mock.patch.object(broker_right, "write", lambda caller, ops: wrote.extend((op["op"], op["dst"]) for op in ops)):
            page = connect._group_fields(anna, KEYED)
            broker_right.keep_connected(anna, found, teams[1])
        self.assertEqual(wrote, [("unlink", teams[0]), ("link", teams[1])])
        self.assertIn("It is shared with Team 8 too", page)
        self.assertIn("> Team 9<", page)
        self.assertIn("value='%s' checked" % teams[0], page)


if __name__ == "__main__": unittest.main()
