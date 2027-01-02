"""What a service said becomes Nodes, and nothing of it is lost in silence: neither a thing without a name, nor the pages after this one."""

import unittest

from core.api.language.mapping import next_page, nodes_from, sent_from

PLACE = "11111111-1111-4111-8111-111111111111"


def get(path): return {"op": "get", "args": [path]}


MEETINGS = {"kind": "Mapping", "each": "answer.items", "key": get("id"), "node": {"within": PLACE, "kind": "Meeting", "match": "event_id"},
            "fields": {"title": get("title"), "at": {"op": "to_time", "args": [get("at")]}}}
PAGES = {**MEETINGS, "next": {"input": "page", "value": get("answer.next"), "keep": get("answer.begin"), "resume": True}}


def nodes(items, most=10): return nodes_from({"items": items}, MEETINGS, {}, most)


class FromAnAnswer(unittest.TestCase):
    def test_what_is_there_and_cannot_be_read_is_told(self):
        first, second = nodes([{"id": 7, "title": "Plan", "at": "tomorrow"}, {"id": "b", "title": "Talk"}])["nodes"]
        self.assertEqual((first["name"], first["fields"], first["unread"]), ("7", {"title": "Plan"}, ["at"]))
        self.assertEqual((second["fields"], second["unread"]), ({"title": "Talk"}, []))

    def test_what_has_no_name_and_what_is_too_much_is_counted(self):
        got = nodes([{"title": "a"}, {"id": True}, {"id": "c"}, {"id": "d"}], most=3)
        self.assertEqual((len(got["nodes"]), got["unnamed"], got["left_out"]), (1, 2, 1))

    def test_no_list_is_not_an_empty_one(self):
        self.assertIsNone(nodes(None)["wrong"])
        self.assertTrue(nodes("an error")["wrong"])
        self.assertTrue(nodes_from(None, MEETINGS, {}, 10)["wrong"])

    def test_what_the_service_sent_is_never_obeyed(self):
        self.assertEqual(nodes([{"id": "a", "title": get("id")}])["nodes"][0]["unread"], ["title"])


class ThePages(unittest.TestCase):
    def test_one_more(self):
        got = next_page({"items": [], "next": "b"}, PAGES)
        self.assertEqual((got["state"], got["send"]), ("more", {"page": "b"}))
        self.assertEqual(sent_from(got["keep"], PAGES), {"page": "b"})

    def test_a_number_is_kept_as_a_number(self):
        self.assertEqual(sent_from(next_page({"items": [], "next": 20}, PAGES)["keep"], PAGES), {"page": 20})

    def test_the_end_says_where_the_next_time_begins(self):
        got = next_page({"items": [], "begin": "z"}, PAGES, {"page": "b"})
        self.assertEqual((got["state"], sent_from(got["keep"], PAGES)), ("end", {"page": "z"}))

    def test_the_same_page_again_is_no_end(self):
        self.assertEqual(next_page({"items": [], "next": "b"}, PAGES, {"page": "b"})["state"], "wrong")

    def test_what_is_no_page_is_no_end(self): self.assertEqual(next_page({"items": [], "next": {"to": "c"}}, PAGES)["state"], "wrong")


if __name__ == "__main__": unittest.main()
