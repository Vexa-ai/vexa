"""Whoever waits for new words misses none and gets none twice, and nobody holds a place they left."""

import contextlib
import http.client
import io
import json
import threading
import unittest
from unittest import mock

from core.api.connections import broker_stream, live
from core.api.connections.broker import LONGEST_ANSWER, lines_of
from core.api.connections.tests.stand_in import SETTINGS, Connections, by_hand
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal

WAKE = {"line": "id", "finished": "done"}


def line(id, done=True, text="words"): return {"id": id, "done": done, "text": text}


class Finished(unittest.TestCase):
    def test_a_place_never_moves(self):
        now = [line(1), line(2), line(3, done=False), line(4)]
        self.assertEqual([one["id"] for one in broker_stream._finished(now, WAKE)], [1, 2])         # 4 waits for 3, or its place would change
        later = [line(1), line(2), line(2, text="said anew"), line(3), line(4)]
        self.assertEqual([one["id"] for one in broker_stream._finished(later, WAKE)], [1, 2, 3, 4])


class HowMany(Connections):
    def test_a_place_is_given_back_also_when_it_fails(self):
        for _ in range(9):
            with self.assertRaises(OSError), broker_stream._place(by_hand(), "file"): raise OSError
        first, second = broker_stream._take_place(by_hand(), "file"), broker_stream._take_place(by_hand(), "file")
        self.refused("limit", broker_stream._take_place, by_hand(), "file")
        first(), second()
        self.assertEqual(broker_stream.OPEN, {})


class ToABrowser(Connections):
    def test_a_quiet_stream_is_not_a_dead_one(self):
        quiet = mock.MagicMock()
        quiet.lines_after.side_effect = [[], [(3, "words")], None]
        quiet.counts_anew.return_value = False
        with mock.patch.object(broker_stream, "join", return_value=quiet):
            pieces = broker_stream._begun(broker_stream._lines(by_hand(), {}, 2, lambda: True))
            self.assertEqual([*pieces], [None, None, {"mark": 3, "line": "words"}])
        quiet.leave.assert_called_once()

    def test_a_guest_of_a_site_gets_a_recording_and_no_stream(self):
        """Whose recording they may hear is asked behind the Node (test_behind_node.py)."""
        found = mock.Mock(body={"calls": {"sound": {"answer": "bytes"}, "listen": {"stream": True}}})
        guest = Caller("the Node of a link", "site", site="the Site")
        with (mock.patch.object(broker_stream, "_what", return_value=("anna", found, "a grant", {})), mock.patch.object(broker_stream, "who_asks", return_value={}),
              mock.patch.object(broker_stream, "_file", lambda *what: iter(("begins", "the file")))):
            self.assertEqual([*broker_stream.stream_from(guest, "a connection", {"name": "sound"})], ["the file"])
            self.refused("not_found", broker_stream.stream_from, guest, "a connection", {"name": "listen"})

    def test_a_recording_ends_with_the_right_to_it(self):
        """Somebody hears it while the Right, or the Site, ends: they get no piece after the next asking."""
        answer, rights = mock.MagicMock(status=200, headers={}), iter((True, False))
        answer.read.return_value = b"sound"
        with (mock.patch.object(broker_stream, "opened", lambda *what: contextlib.nullcontext(answer)),
              mock.patch.object(broker_stream, "value_of", lambda name: 0 if name == "right_asked_every_seconds" else SETTINGS[name])):
            file = broker_stream._begun(broker_stream._file(by_hand(), {}, None, lambda: next(rights)))
            self.assertEqual((next(file)["status"], next(file)), (200, b"sound"))
            self.refused("not_found", next, file)
        self.assertEqual(broker_stream.OPEN, {})


    def test_half_a_recording_does_not_end_like_a_whole_one(self):
        """The Broker said no length, and broke off."""
        answer = mock.MagicMock(status=200, headers={})
        answer.read.side_effect = [b"half", http.client.IncompleteRead(b"")]
        with mock.patch.object(broker_stream, "opened", lambda *what: contextlib.nullcontext(answer)):
            file = broker_stream._begun(broker_stream._file(by_hand(), {}, None, lambda: True))
            self.assertEqual((next(file)["length"], next(file)), (None, b"half"))
            self.refused("no_answer", next, file)
        self.assertEqual(broker_stream.OPEN, {})


class OneLine(unittest.TestCase):
    def test_one_without_an_end_is_not_read_to_its_end(self):
        short, endless = b'{"v": 1}\n', b"x" * (2 * LONGEST_ANSWER)
        lines = lines_of(io.BytesIO(short * 2 + endless))
        self.assertEqual([next(lines), next(lines)], [short] * 2)
        with self.assertRaises(Refusal) as said: next(lines)
        self.assertEqual((said.exception.why, said.exception.say), ("no_answer", "The answer is too long."))


class OneStream(unittest.TestCase):
    ASKED = {"connection": "calendar", "call": "listen", "args": {}, "as": "anna", "grant": "a-grant"}

    def setUp(self): self.enterContext(mock.patch.object(live, "value_of", SETTINGS.get))

    def hears(self, *pieces):
        """The Broker gives these, one after another. One that is an error is what then happens."""
        def lines():
            for piece in pieces:
                if isinstance(piece, Exception): raise piece
                yield json.dumps({"mark": piece, "line": "line %d" % piece}).encode()
        answer = mock.MagicMock()
        coming = lines()
        answer.readline.side_effect = lambda most: next(coming, b"")
        self.enterContext(mock.patch.object(live, "opened", return_value=answer))
        self.enterContext(mock.patch.object(live, "new_number", return_value="0" * 32))
        return answer

    def test_one_who_missed_lines_is_told_and_not_given_a_gap(self):
        one = live.Live("what", self.ASKED)
        self.assertTrue(one.takes("quick", None))
        for mark in range(1, live.KEPT + 3): one.add(mark, "a line")
        self.assertFalse(one.takes("late", 1))
        self.assertTrue(one.takes("in time", 2))
        self.assertEqual(one.lines_after(2, "in time", 0)[0][0], 3)

    def test_one_that_breaks_off_is_over_and_nobody_joins_it(self):
        answer, closed = self.hears(1, 2, http.client.IncompleteRead(b"")), threading.Event()
        answer.close.side_effect = closed.set
        first = live.join(self.ASKED, "a reader", 0)
        self.assertEqual(first.lines_after(1, "a reader", 5), [(2, "line 2")])
        while first.lines_after(2, "a reader", 5) is not None: pass
        second = live.join(self.ASKED, "the next", 2)
        second.begun()
        self.assertIsNot(second, first)
        self.assertTrue(closed.wait(5))

    def test_a_mark_of_a_stream_that_is_gone_hides_nothing(self):
        one = live.Live("what", self.ASKED)
        one.takes("a reader", 40)
        self.assertFalse(one.counts_anew(40))           # nothing came yet
        one.add(1, "the first of the new one")
        self.assertTrue(one.counts_anew(40))
        self.assertFalse(one.counts_anew(1))

    def test_who_waits_never_stands_still_for_the_service(self):
        words, one, asked, may_answer = live.Words("anna"), live.Live("what", self.ASKED), [], threading.Event()
        woken = threading.Event()
        one.wakes["a reader"] = woken.set

        def ask_it():
            asked.append(1)
            may_answer.wait(5)
            return {"lines": [1]}
        self.assertEqual([words.newest(one, 3, ask_it), words.newest(one, 3, ask_it)], [None, None])
        may_answer.set()
        self.assertTrue(woken.wait(5))
        self.assertEqual((words.newest(one, 3, ask_it), len(asked)), ({"lines": [1]}, 1))
        self.assertEqual((words.at_once(3, ask_it), len(asked)), ({"lines": [1]}, 1))            # who asks once has it too, and nobody is asked again

    def test_the_more_is_read_the_longer_all_wait_and_nobody_is_refused(self):
        with mock.patch.dict(live.WORDS, clear=True):
            for number in range(300):
                live.words_of("anna" if number < 5 else "boris %d" % number, "a-grant", "vexa", "words", {"meeting": number})
                if number < 5: self.assertEqual(live.apart(3, "anna"), max(3, 60 * (number + 1) / SETTINGS["words_reads_a_minute_person"]))
            self.assertEqual((live.apart(3, "anna"), len(live.WORDS) * 60 / live.apart(3, "anna")), (120, SETTINGS["words_reads_a_minute"]))
            live.words_of("anna", "a-grant", "vexa", "words", {"meeting": 1}).wanted_at -= 61       # nobody wanted it for a minute
            live.words_of("anna", "a-grant", "vexa", "words", {"meeting": 2})
            self.assertEqual(len(live.WORDS), 299)
