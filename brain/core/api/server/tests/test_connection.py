"""What a connection hears: an answer also when all places are taken, the head of a stream at once, and no more than its share for anybody."""

import socket
import threading
import time
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from core.api.changes.wait import wait_for
from core.api.request.refusal import Refusal
from core.api.server import addresses, answer, connection, places
from core.api.server.tests.stand_in import Server
from shared.contracts import examples


class AConnection(Server):
    def setUp(self):
        super().setUp()
        for name in ("AT_WORK", "LATER"): self.enterContext(mock.patch.object(places, name, set()))
        for name in ("AT_WORK_MOST", "WAITING_MOST"): self.enterContext(mock.patch.object(places, name, 5))
        self.enterContext(mock.patch.object(places, "IN_TURN", []))
        self.enterContext(mock.patch.object(places, "TURN_SECONDS", 0.1))
        self.enterContext(mock.patch.object(connection.fault, "say_request", lambda *said: None))

    def answered_by(self, does):
        """Every address leads to this function, and is open to anyone."""
        line = addresses.Line("main", ("GET", "POST"), "/", does, addresses.OPEN)
        self.enterContext(mock.patch.object(addresses, "line_for", lambda asked, by_broker=False: (line, {})))

    def hears(self, first="GET /x", headers="", body=b""):
        here, there = socket.socketpair()
        with here, there:
            here.settimeout(5)
            sends = threading.Thread(target=here.sendall, args=(("%s HTTP/1.1\r\n%s\r\n" % (first, headers)).encode() + body,), daemon=True)
            sends.start()
            connection.Connection(there, ("192.0.2.1", 1), types.SimpleNamespace(site="main"))
            there.close()
            return b"".join(iter(lambda: here.recv(65536), b"")).decode()

    def waited_for(self):
        """As the port does it: the socket is closed by whoever answers later."""
        here, there = socket.socketpair()
        with here:
            here.settimeout(5)
            here.sendall(b"GET /x HTTP/1.1\r\n\r\n")
            connection.Connection(there, ("192.0.2.1", 1), types.SimpleNamespace(site="main"))
            return int(b"".join(iter(lambda: here.recv(65536), b"")).split()[1])

    def status(self, *asks, **how): return int(self.hears(*asks, **how).split()[1])

    def busy_with(self, how_many, who=None, listens=False, answered=False):
        for _ in range(how_many): places.AT_WORK.add(mock.Mock(who=who, listens=listens, answered=answered, began=time.monotonic()))

    def test_when_all_places_are_taken_it_says_so(self):
        self.busy_with(places.AT_WORK_MOST)
        said = self.hears()
        self.assertTrue(said.startswith("HTTP/1.0 503") and "Retry-After: 1" in said and '"reason": "busy"' in said, said)
        self.assertEqual((self.status("GET /healthz"), self.status("GET /healthz", "CF-Connecting-IP: 192.0.2.9\r\n")), (200, 503))

    def test_who_came_through_edge(self):
        """The contract api: by one header it is known that a request came from outside, and from where."""
        came = []
        self.answered_by(lambda asked: came.append(asked.request) or {})

        def take(asks):
            self.hears(headers="".join("%s: %s\r\n" % one for one in asks["headers"].items()))
            return {"from": came[-1].came_from, "inside": came[-1].inside}
        examples.run("api", "core/api/server", take, "came")

    def test_nobody_takes_more_than_a_share(self):
        self.answered_by(lambda asked: {})
        self.busy_with(places.AT_WORK_MOST // places.SHARE_AT_WORK, who="192.0.2.1")
        self.assertEqual((self.status(), self.status(headers="CF-Connecting-IP: 192.0.2.9\r\n")), (429, 200))

    def test_what_is_answered_is_no_part_of_a_share(self):
        self.answered_by(lambda asked: {})
        self.busy_with(places.AT_WORK_MOST // places.SHARE_AT_WORK, who="192.0.2.1", answered=True)
        self.assertEqual(self.status(), 200)

    def test_a_page_with_many_files_opens(self):
        """A browser asks for all of them at once: whoever is past their share waits for their turn."""
        self.answered_by(lambda asked: time.sleep(0.01) or {})
        with mock.patch.object(places, "AT_WORK_MOST", 256), mock.patch.object(places, "TURN_SECONDS", 5), ThreadPoolExecutor(100) as browser:
            self.assertEqual(set(browser.map(lambda _: self.status(), range(100))), {200})
        self.assertEqual((places.AT_WORK, places.IN_TURN), (set(), []))

    def test_whoever_waits_for_their_turn_takes_nobody_elses_place(self):
        self.answered_by(lambda asked: {})
        self.busy_with(1, who="192.0.2.1")
        [first], heard = places.AT_WORK, []
        with mock.patch.object(places, "TURN_SECONDS", 5):
            waits = threading.Thread(target=lambda: heard.append(self.status()))
            waits.start()
            while not places.IN_TURN: time.sleep(0.001)
            self.assertEqual((places.AT_WORK, self.status(headers="CF-Connecting-IP: 192.0.2.9\r\n"), heard), ({first}, 200, []))
            places.leaves(first)
            waits.join(5)
        self.assertEqual(heard, [200])

    def test_nobody_waits_in_more_places_than_a_share(self):
        self.answered_by(lambda asked: wait_for(lambda: None, 1))
        places.LATER.add(mock.Mock(who="192.0.2.1", answered=False))
        self.assertEqual(self.status(), 429)

    def test_a_long_answer_gives_its_place_back_when_no_thread_can_begin(self):
        self.answered_by(lambda asked: wait_for(lambda: {"long": "x" * connection.SHORT}, 1))
        begin = threading.Thread.start

        def fails(thread):
            if thread.name == "answer": raise RuntimeError("can't start new thread")
            begin(thread)

        with mock.patch.object(threading.Thread, "start", fails):
            self.assertEqual(self.waited_for(), 200)
        self.assertEqual((places.AT_WORK, places.LATER), (set(), set()))

    def test_whoever_is_not_known_sends_little(self):
        self.answered_by(lambda asked: {"bytes": len(asked.request.body)})
        for size, status in ((8000, 200), (8001, 413)):
            self.assertEqual(self.status("POST /x", "Content-Length: %d\r\n" % size, b"x" * size), status)

    def test_what_is_too_long_is_refused_in_words_and_the_words_arrive(self):
        """More than a megabyte that nobody wants is on its way when the no goes out."""
        self.answered_by(lambda asked: {})
        heard = self.hears("POST /x", "Content-Length: 1000001\r\n", b"x" * 1_000_001)
        self.assertTrue(heard.startswith("HTTP/1.0 413") and "Send it in parts" in heard, heard[:200])

    def test_a_stream_begins_while_it_is_quiet(self):
        self.answered_by(lambda asked: answer.lines_or_file(iter([None, {"mark": 7, "line": "one\ntwo"}])))
        head, _, body = self.hears().partition("\r\n\r\n")
        self.assertIn("Content-Type: text/event-stream", head)
        self.assertEqual(body, ": quiet\n\nid: 7\ndata: one\ndata: two\n\n")

    def test_an_answer_that_breaks_off_is_cut(self):
        """Without a length the end of the connection says that all has come: half a file must not look so."""
        def half():
            yield {"status": 200, "type": "audio/webm", "length": None, "range": None}
            yield b"half"
            raise Refusal(503, "no_answer")
        self.answered_by(lambda asked: answer.lines_or_file(half()))
        self.enterContext(mock.patch.object(connection.fault, "say_fault", lambda *said: None))
        port = connection.Listener(("127.0.0.1", 0), "main")
        threading.Thread(target=port.handle_request, daemon=True).start()
        with port, socket.create_connection(port.server_address, 5) as asks:
            asks.sendall(b"GET /x HTTP/1.1\r\n\r\n")
            with self.assertRaises(ConnectionResetError):
                while asks.recv(65536): pass

    def test_the_end_does_not_wait_for_those_who_listen(self):
        self.busy_with(1, listens=True)
        self.assertTrue(places.all_answered())
        self.busy_with(1)
        self.assertFalse(places.all_answered())


if __name__ == "__main__": unittest.main()
