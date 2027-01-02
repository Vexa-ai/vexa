"""A few large requests or answers at once would end the process, and with it the work of everybody: so there is room for only so much, and who finds none hears it in words."""

import unittest
from unittest import mock

from core.api.request import room
from core.api.request.refusal import Refusal


class Room(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(room, "ROOM_SECONDS", 0.01))
        self.addCleanup(vars(room.HERE).clear)
        self.addCleanup(room.ROOMS.clear)

    def test_for_what_is_sent(self):
        with room.room_for("one", 1_000_000, False), room.room_for("one", 1_000_000, False):
            with self.assertRaises(Refusal) as said, room.room_for("one", 1_000_000, False): pass
            self.assertEqual((said.exception.status, said.exception.why), (503, "busy"))
            with room.room_for("one", 16_000, False), room.room_for("other", 1_000_000, False), room.room_for("other", 1_000_000, False):
                with self.assertRaises(Refusal), room.room_for("third", 1_000_000, False): pass
        with room.room_for("one", 4_000_000, False): pass         # alone it may need more than its half
        self.assertEqual(room.ROOMS, {})

    def test_for_what_is_answered_until_it_is_sent(self):
        room.answers("one")
        room.for_answer(16_000_000)
        with self.assertRaises(Refusal), room.room_for("other", 3_000_000, False): pass
        room.keeps(5_000_000)
        with room.room_for("other", 3_000_000, False): self.assertEqual(room.ROOMS["one"], 5_000_000)
        room.keeps(0)
        self.assertEqual(room.ROOMS, {})

    def test_work_that_answers_no_request_takes_none(self):
        room.for_answer(16_000_000)
        self.assertEqual(room.ROOMS, {})


if __name__ == "__main__": unittest.main()
