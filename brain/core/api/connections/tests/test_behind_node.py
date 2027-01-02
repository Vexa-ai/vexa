"""Words behind a Node are read with the key of its person, so everything but a plain yes gives nothing."""

import json
import time
from unittest import mock

from core.api.connections import ask, behind_node, broker_stream, live
from core.api.connections.tests.stand_in import ANNA, BORIS, CALENDAR, DECLARED, MEETING, NOTES, Connections, by_hand
from core.api.connections.live import Live
from core.api.request.refusal import Refusal

WORDS, OTHER = ("00000000-0000-4000-8000-0000000000%d" % number for number in (51, 52))
SAID = {**DECLARED["account.grant:calendar"], "service": "calendar", "kind": "Transcript", "tied_by": "words_of",
        "reader_calls": {"events.list": {"meeting": "number"}}}


class Filed(Connections):
    def setUp(self):
        super().setUp()
        declared = {"account.grant:calendar": SAID}
        self.enterContext(mock.patch("core.api.nodes.in_force.declared", lambda: declared))
        self.enterContext(mock.patch("core.api.connections.behind_node._user_of", lambda caller, account, connection: "77" if account == ANNA else "88"))
        self.brain.put(MEETING, "Meeting", ANNA)
        self.brain.put(WORDS, "Transcript", NOTES, connection="calendar", number=5, calendar_user=77)
        self.brain.put(OTHER, "Transcript", NOTES, connection="calendar", number=6, calendar_user=77)
        self.brain.nodes[MEETING]["tied"] = [(WORDS, "words_of", "in", NOTES)]
        self.broker.says["/request"] = lambda said: (200, {"v": 1, "request_id": said["request_id"], "status": "ok", "answer": {"lines": [1, 2, 3]}})
        live.WORDS.clear()


class Behind(Filed):
    def read(self, caller, node=WORDS, **inputs): return ask.ask_about(caller, node, "events.list", inputs)

    def nothing_for(self, caller, node=WORDS): self.refused("not_found", self.read, caller, node)

    def test_who_sees_the_node_reads_with_the_key_of_its_person(self):
        self.refused("connect_first", self.read, by_hand(BORIS))
        id = self.granted()
        self.assertEqual(self.read(by_hand(BORIS), pick="/lines", after=1)["items"], [2, 3])
        said = self.broker.asked[-1][1]
        self.assertEqual((said["as"], said["grant"], said["args"]), (ANNA, id, {"meeting": 5}))

    def test_what_the_database_does_not_allow_is_not_read(self):
        """Such as to a job behind another Node than its own, and to anybody but the owner a recording."""
        self.granted()
        self.brain.says_no.add((BORIS, "see", WORDS))
        for node in (WORDS, MEETING): self.nothing_for(by_hand(BORIS), node)
        self.assertEqual(self.read(by_hand(), MEETING)["lines"], [1, 2, 3])

    def test_of_a_recording_it_is_asked_who_hears_it(self):
        self.granted()
        self.brain.says_no.add((BORIS, "hear", WORDS))
        self.assertEqual(self.read(by_hand(BORIS))["lines"], [1, 2, 3])
        with mock.patch.dict(self.brain.nodes[CALENDAR]["body"]["calls"]["events.list"], answer="bytes"): self.nothing_for(by_hand(BORIS))

    def test_nothing_is_read_behind_what_stands_in_the_group_of_several(self):
        self.granted()
        self.brain.whose = None
        for node in (WORDS, MEETING): self.nothing_for(by_hand(BORIS), node)

    def test_who_wrote_last_says_nothing(self):
        """Boris names another meeting of hers, and then the Automation writes any other field. Of a version that was cleared nobody knows who wrote it."""
        self.granted()
        for node in (WORDS, MEETING):
            for wrote in ([NOTES, BORIS, NOTES], [NOTES, None, NOTES]):
                with self.subTest(node=node, wrote=wrote), mock.patch.dict(self.brain.nodes[WORDS], wrote=wrote): self.nothing_for(by_hand(BORIS), node)

    def test_nothing_for_whatever_is_not_plainly_allowed(self):
        self.granted()
        self.refused("invalid", lambda: self.read(by_hand(BORIS), meeting=6))           # which meeting is meant is not said by who asks
        for field, value in (("calendar_user", 88), ("number", None), ("number", True)):
            with self.subTest(field, value=value), mock.patch.dict(self.brain.nodes[WORDS]["body"], {field: value}): self.nothing_for(by_hand(BORIS))
        self.assertEqual(self.broker.asked, [])

    def test_a_meeting_leads_to_its_one_transcript(self):
        self.granted()
        tied = self.brain.nodes[MEETING]["tied"]
        self.assertEqual(self.read(by_hand(BORIS), MEETING)["lines"], [1, 2, 3])
        tied.append((OTHER, "words_of", "in", BORIS))               # Boris ties another to it: it does not count
        self.assertEqual(self.read(by_hand(BORIS), MEETING)["lines"], [1, 2, 3])
        self.assertEqual(self.broker.asked[-1][1]["args"], {"meeting": 5})
        tied[1] = (OTHER, "words_of", "in", NOTES)                  # the Automation tied both: nobody here chooses
        self.nothing_for(by_hand(BORIS), MEETING)

    def test_what_nothing_wakes_is_not_waited_for(self):
        self.granted()
        self.refused("refused", broker_stream.read_new, by_hand(), MEETING, "events.list", {"pick": "/lines"}, 0, 5)
        self.refused("invalid", broker_stream.read_new, by_hand(), MEETING, "events.list", {"meeting": 6}, 0, 5)

    def test_who_only_looks_for_new_words_gets_them_at_once(self):
        wakes = {"events.list": {"by": "events.list", "bind": {"meeting": "number"}, "line": "number", "finished": "done"}}
        lines = [{"number": 7, "id": "of another", "done": True, "text": "one"}, {"number": 8, "done": True, "text": "two"},
                 {"number": 9, "done": False, "text": "th"}]
        self.broker.says["/request"] = lambda said: (200, {"v": 1, "request_id": said["request_id"], "status": "ok", "answer": {"lines": lines}})
        self.granted()
        look = lambda after: broker_stream.read_new(by_hand(BORIS), MEETING, "events.list", {"pick": "/lines"}, after, 0)
        with mock.patch.dict(SAID, {"wakes": wakes}):
            self.assertEqual(look(0), {"items": [{**lines[0], "id": 7}, {**lines[1], "id": 8}], "after": 0, "next": 2, "total": 2})
            self.assertEqual(look(2), {"items": [], "after": 2, "next": 2, "total": 2})
            self.assertEqual(self.read(by_hand(BORIS), pick="/lines", fields=["text", "none"], limit=1)["items"], [{"text": "one"}])
        self.assertEqual((self.broker.paths(), broker_stream.OPEN), (["/request"], {}))             # nothing is followed, no place is held; read once for both

    def test_two_who_wait_for_two_meetings_of_one_room_each_get_the_words_of_their_own(self):
        """Anna holds both in one room, one after the other: one live stream wakes for both."""
        wakes = {"events.list": {"by": "listen", "bind": {"room": "room"}, "line": "id", "finished": "done"}}
        self.broker.says["/request"] = lambda said: (200, {"v": 1, "request_id": said["request_id"], "status": "ok", "answer": {"lines": [
            {"id": 1, "done": True, "text": "said in %d" % said["args"]["meeting"]}]}})
        self.granted()
        room, looks = Live("the room", {}), []
        for node in (WORDS, OTHER): self.brain.nodes[node]["body"]["room"] = "abc"
        with (mock.patch.dict(SAID, {"wakes": wakes}), mock.patch.object(broker_stream, "join", lambda *what: room),
              mock.patch.object(broker_stream, "_take_place", lambda *what: lambda: None),
              mock.patch.object(broker_stream, "wait_for", lambda look, *how, **more: looks.append(look) or mock.MagicMock())):
            for node in (OTHER, WORDS): broker_stream.read_new(by_hand(BORIS), node, "events.list", {"pick": "/lines"}, 0, 5)
            for look, number in zip(looks, (6, 5), strict=True):
                while (found := look()) is None: time.sleep(0.01)
                self.assertEqual([line["text"] for line in found["items"]], ["said in %d" % number])


class AsItComes(Filed):
    """Two meetings of Anna in one room, 5 the older and 6 the newer. The room has one live stream, and each meeting its own words."""
    SAID = {**SAID, "wakes": {"events.list": {"by": "listen", "bind": {"room": "room"}, "line": "id", "finished": "done"}}}

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(SAID, self.SAID))
        self.granted()
        self.lines = {5: [{"id": "a", "text": "an older word", "done": True}], 6: [{"id": "b", "text": "a new", "done": False}]}
        self.broker.says["/request"] = lambda said: (200, {"v": 1, "request_id": said["request_id"], "status": "ok", "answer": {"lines": self.lines[said["args"]["meeting"]]}})
        for node in (WORDS, OTHER): self.brain.nodes[node]["body"]["room"] = "abc"
        self.room, self.sees = Live("the room", {}), {ANNA: {WORDS, OTHER}, BORIS: {WORDS}}
        self.room.takes("somebody else", None)
        self.enterContext(mock.patch.object(broker_stream, "join", lambda asked, reader, after: self.room))
        there = self.brain.get_node

        def for_who_sees_it(caller, id, wants=None):
            if caller.account in (ANNA, BORIS) and id in (WORDS, OTHER) and id not in self.sees[caller.account]: raise Refusal(404, "not_found")
            return there(caller, id, wants)
        self.enterContext(mock.patch.object(behind_node.read, "get_node", for_who_sees_it))

    def follow(self, account, node): return ask.play_about(by_hand(account), node, "events.list", pick="/lines")

    def next_of(self, words):
        """The next piece with something in it. None: it is over."""
        said = next((piece for piece in words if piece), None)
        return said and json.loads(said["line"])

    def test_each_hears_the_meeting_they_may_read_and_not_the_next_one_in_its_room(self):
        owner, guest = self.follow(ANNA, OTHER), self.follow(BORIS, WORDS)
        self.assertEqual(self.next_of(owner), {"lines": self.lines[6], "gone": []})
        self.assertEqual(self.next_of(guest), {"lines": self.lines[5], "gone": []})
        self.refused("not_found", self.follow, BORIS, OTHER)
        self.sees[BORIS].add(OTHER)                                 # she gives it to him too
        self.assertEqual(self.next_of(self.follow(BORIS, OTHER)), {"lines": self.lines[6], "gone": []})

    def test_what_was_said_anew_comes_again_and_what_was_taken_back_goes(self):
        with mock.patch.object(broker_stream, "value_of", lambda name: {"words_read_every_seconds": 0.01}.get(name, 60)):
            words = self.follow(ANNA, OTHER)
            self.next_of(words)
            self.lines[6] = [{"id": "c", "text": "A new word.", "done": True}]
            self.room.add(1, "a line of the room, which nobody is shown")
            self.assertEqual(self.next_of(words), {"lines": self.lines[6], "gone": ["b"]})

    def test_taken_back_it_ends_while_it_runs(self):
        with mock.patch.object(broker_stream, "value_of", lambda name: {"words_read_every_seconds": 0.01, "right_asked_every_seconds": 0}.get(name, 60)):
            words = self.follow(BORIS, WORDS)
            self.assertTrue(self.next_of(words))
            self.sees[BORIS].clear()
            self.lines[5] = [*self.lines[5], {"id": "z", "text": "said after it was taken back", "done": True}]
            self.room.add(1, "more")
            self.assertIsNone(self.next_of(words))
        self.assertEqual((broker_stream.OPEN, [*self.room.readers]), ({}, ["somebody else"]))
