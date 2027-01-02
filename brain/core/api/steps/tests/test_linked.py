"""What is done for each linked Node is done for all of them, or for none."""

import unittest
from unittest import mock

from core.api.request.refusal import Refusal
from core.api.steps import linked

TRUE = {"op": "exists", "args": [{"op": "get", "args": ["record.kind"]}]}
SAID = {"link": "About", "way": "in", "kind": "Task", "where": TRUE}


def task(id, **more): return {"id": id, "kind": "Task", "body": {"kind": "Task"}, **more}


class Linked(unittest.TestCase):
    def ask(self, pages, opened=None, most=3):
        """pages: what the walk gives, one after another. opened: what is found when one Node is asked for alone."""
        def open_node(caller, id, wants):
            if isinstance((opened or {})[id], Refusal): raise opened[id]
            return opened[id]
        with mock.patch.object(linked, "walk", side_effect=pages), mock.patch.object(linked, "open_node", open_node):
            return [one["id"] for one in linked.all_linked("Anna", "deal", SAID, {"settings": {"linked_at_once": most}})]

    def test_every_page_counts_and_only_the_kind_that_is_named(self):
        self.assertEqual(self.ask([{"nodes": [task("a"), {**task("b"), "kind": "Note"}], "next": "2"}, {"nodes": [task("c")]}]), ["a", "c"])

    def test_too_many_is_a_no_and_never_a_part(self):
        for pages in ([{"nodes": [task("a"), task("b"), task("c"), task("d")]}], [{"nodes": [], "next": "on"}] * linked.PAGES):
            with self.assertRaises(Refusal) as no: self.ask(pages)
            self.assertEqual(no.exception.why, "too_big")

    def test_what_did_not_fit_is_read_alone_and_what_is_too_long_even_so_is_a_no(self):
        page = {"nodes": [{"id": "a", "kind": "Task", "left_out": [{"name": "body", "bytes": 9}]}], "unread": ["b"]}
        self.assertEqual(self.ask([page], {"a": task("a"), "b": Refusal(404, "not_found")}), ["a"])
        with self.assertRaises(Refusal): self.ask([page], {"a": task("a"), "b": Refusal(413, "too_big")})


if __name__ == "__main__": unittest.main()
