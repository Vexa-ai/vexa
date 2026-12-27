"""The records a mover reads and writes: every page to its end, a write sent again only when that is safe, and what a no is."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg.schema import records                                          # noqa: E402
from pkg.schema.records import Records                                  # noqa: E402
from pkg.send import NoAnswer, Refused                                  # noqa: E402

LINK = {"op": "link", "src": "a", "dst": "b", "kind": 103}


class Http:
    """answers what it is given, in order; an exception is raised"""
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def ask(self, method, address, body=None):
        assert (method, address, body["method"]) == ("POST", "/mcp", "tools/call")
        self.asked.append((body["params"]["name"], body["params"]["arguments"]))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        status, said = answer
        return (status if status == 401 else 200), {"result": {"structuredContent": dict(said, status=status) if status != 200 else said, "isError": status != 200}}


def node(i, **more):
    return {"id": i, "rev": 1, "body": '{"kind": "Loan"}', "links": [], "links_next": None, **more}


def nodes(*found, missing=(), **more):
    return 200, {"nodes": list(found), "missing": list(missing), **more}


class Pace(unittest.TestCase):
    def run_of(self, seconds, *answers, **pace):
        """a brain that takes these seconds for its answers, and what was slept between them"""
        clock, slept = [0.0], []

        class Slow(Http):
            def ask(self, *args):
                clock[0] += seconds.pop(0)
                return super().ask(*args)
        http = Slow(*answers)
        for name, turned in (("monotonic", lambda: clock[0]), ("sleep", slept.append)):
            patch = mock.patch.object(records.time, name, turned)
            patch.start()
            self.addCleanup(patch.stop)
        return Records(http, **pace), http, slept

    def test_it_pauses_between_requests_and_not_before_the_first(self):
        brain, http, slept = self.run_of([1, 1, 1], *[nodes(node(i)) for i in "abc"], pause=2, late=5)
        for i in "abc":
            brain.refresh([i])
        self.assertEqual((len(http.asked), slept), (3, [2, 2]))

    def test_after_a_late_answer_nothing_more_is_asked_and_that_answer_counts(self):
        brain, http, _ = self.run_of([1, 6], nodes(node("a")), (200, {"results": [{"id": "a"}]}), pause=0, late=5)
        brain.refresh(["a"])
        self.assertEqual(brain.write([LINK]), [{"id": "a"}])
        with self.assertRaisesRegex(records.Late, "6.0 s"):
            brain.refresh(["a"])
        self.assertEqual(len(http.asked), 2)

    def test_with_a_limit_a_request_without_an_answer_is_not_sent_again(self):
        brain, http, slept = self.run_of([1], NoAnswer("down"), pause=0, late=5)
        with self.assertRaises(NoAnswer):
            brain.refresh(["a"])
        self.assertEqual((len(http.asked), slept), (1, []))


class Reading(unittest.TestCase):
    def test_a_kind_is_read_page_by_page_and_the_records_whole(self):
        http = Http((200, {"results": [{"id": "a"}], "cursor": "c"}), (200, {"results": [{"id": "b"}]}), nodes(node("a", ended=True), node("b")))
        self.assertEqual([one["id"] for one in Records(http).ever_of_kind("Loan")], ["a", "b"])
        self.assertEqual(http.asked[1][1]["cursor"], "c")
        self.assertEqual((http.asked[0][1]["ended"], http.asked[2][1]["ids"]), (True, "a,b"))

    def test_what_was_left_unread_is_asked_for_again_and_a_cut_record_by_itself(self):
        cut = {"id": "b", "rev": 1, "left_out": [{"name": "body", "bytes": 9}]}
        http = Http(nodes(node("a"), cut, unread=["c"]), nodes(node("b")), nodes(missing=["c"]))
        brain = Records(http)
        brain.refresh(["a", "b", "c"])
        self.assertEqual([brain.get(i) and brain.get(i)["id"] for i in "abc"], ["a", "b", None])
        self.assertEqual([asked[1]["ids"] for asked in http.asked], ["a,b,c", "b", "c"])

    def test_links_are_read_to_the_end(self):
        http = Http(nodes(node("a", links=[1], links_next="n")), (200, {"id": "a", "links": [2], "links_next": None}))
        self.assertEqual(Records(http).get("a")["links"], [1, 2])
        self.assertEqual((http.asked[1][0], http.asked[1][1]["links_after"]), ("get_node", "n"))

    def test_facts_and_where_a_record_is_filed_are_read_when_asked_for_and_facts_to_the_end(self):
        http = Http(nodes(node("a", facts=[1], facts_next=7, left_out=[{"name": "facts", "next": 7}])), (200, {"id": "a", "facts": [2], "facts_next": None}))
        brain = Records(http, facts=("note", "note_removed"), filed=True)
        brain.refresh(["a"])
        self.assertEqual((brain.get("a")["facts"], http.asked[1][1]["facts_before"], http.asked[1][1]["fact_kinds"]), ([1, 2], 7, "note,note_removed"))
        self.assertEqual((http.asked[0][1]["include"], http.asked[0][1]["fact_kinds"]), ("body,links,facts,filed_in", "note,note_removed"))

    def test_without_facts_none_are_asked_for(self):
        http = Http(nodes(node("a")))
        Records(http).get("a")
        self.assertEqual((http.asked[0][1]["include"], "fact_kinds" in http.asked[0][1]), ("body,links", False))

    def test_a_record_that_is_still_cut_is_never_used(self):
        for http in (Http(nodes({"id": "a", "rev": 1, "left_out": [{"name": "body", "bytes": 9}]})),
                     Http(nodes(node("a", links_next="n")), (200, {"id": "a", "left_out": [{"name": "links"}]}))):
            with self.assertRaises(NoAnswer):
                Records(http).get("a")

    def test_a_record_is_kept_until_it_is_refreshed(self):
        http = Http(nodes(node("a")), nodes(node("a", rev=2)))
        brain = Records(http)
        self.assertEqual((brain.get("a")["rev"], brain.get("a")["rev"]), (1, 1))
        brain.refresh(["a"])
        self.assertEqual(brain.get("a")["rev"], 2)


class Writing(unittest.TestCase):
    def setUp(self):
        mock.patch.object(records.time, "sleep", lambda seconds: None).start()
        self.addCleanup(mock.patch.stopall)

    def test_equal_writes_have_one_id_and_others_another(self):
        http = Http(*[(200, {"results": [{}]})] * 3)
        for ops in ([LINK], [dict(LINK)], [dict(LINK, dst="c")]):
            Records(http).write(ops)
        first, same, other = [asked[1]["request_id"] for asked in http.asked]
        self.assertEqual(first, same)
        self.assertNotEqual(first, other)

    def test_a_lost_answer_is_asked_for_again_with_the_same_write(self):
        http = Http(NoAnswer("gone"), (200, {"results": [{"replayed": True}]}))
        self.assertEqual(Records(http).write([LINK]), [{"replayed": True}])
        self.assertEqual(http.asked[0], http.asked[1])
        http = Http(*[NoAnswer("gone")] * 4)
        with self.assertRaises(NoAnswer):
            Records(http).write([LINK])

    def test_a_write_that_another_stood_in_the_way_of_is_sent_once_more(self):
        busy = 503, {"reason": "lock_wait", "error": "busy"}
        self.assertEqual(Records(Http(busy, (200, {"results": []}))).write([LINK]), [])
        http = Http(busy, busy)
        with self.assertRaises(Refused) as caught:                      # the brain took it back both times: nothing is unknown
            Records(http).write([LINK])
        self.assertEqual(caught.exception.reason, "lock_wait")
        self.assertEqual(len(http.asked), 2)

    def test_a_no_of_the_brain_is_final_and_anything_else_leaves_it_open(self):
        for status, body, error in ((403, {"reason": "not_allowed", "error": "may not"}, Refused), (409, {"error": "stale"}, Refused),
                                    (503, {"reason": "bound", "error": "retry smaller"}, Refused), (503, {"error": "no pod"}, NoAnswer),
                                    (200, {}, NoAnswer), (401, {}, SystemExit)):
            http = Http((status, body))
            with self.subTest(status), self.assertRaises(error):
                Records(http).write([LINK])
            self.assertEqual(len(http.asked), 1)


if __name__ == "__main__":
    unittest.main()
