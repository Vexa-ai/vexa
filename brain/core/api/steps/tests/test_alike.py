"""A double is not made in silence, and nobody is given for somebody else of the same name."""

import unittest
from types import SimpleNamespace
from unittest import mock

from core.api.nodes.operations import There
from core.api.request.refusal import Refusal
from core.api.steps import alike, one_step
from core.api.steps.tests.small_brain import SmallBrain, id_of, so_far, tool

ACME, GLOBEX = id_of(40), id_of(41)


class Alike(unittest.TestCase):
    def setUp(self):
        self.brain, self.works_at, self.found, self.by_value = SmallBrain(), {}, [], []
        self.enterContext(self.brain.in_place())
        self.enterContext(mock.patch.object(alike, "_of_like_names", lambda *_: [SimpleNamespace(id=id, same=same) for id, same in self.found]))
        self.enterContext(mock.patch.object(alike, "_of_one_value", lambda *_: self.by_value))
        self.enterContext(mock.patch.object(alike.walk, "walk", lambda caller, id, kind, **_: {"nodes": [{"id": self.works_at[id], "body": {"name": "A company"}}]}))

    def is_there(self, n, name, works_at=ACME, same=False, **fields):
        id = self.brain.add(n, {"kind": "Person", "name": name, **fields})
        self.works_at[id] = works_at
        self.found.append((id, same))
        return id

    def make(self, email=None, but=None, works_at=ACME):
        """-> "made", the id of the one that is there, or the ids that it may be"""
        step = {"op": "make", "body": {"kind": "Person", "name": "Ada Ek", **({"email": email} if email is not None else {})},
                "unless_like": {"same": ["email"], "but": {"op": "get", "args": ["inputs.but"]}, "tied": {"link": "works_at", "to": {"op": "get", "args": ["inputs.company"]}}}}
        inputs = {**({"but": but} if but else {}), **({"company": works_at} if works_at else {})}
        try: one_step.do_step(step, so_far(inputs=inputs), tool())
        except There as there: return there.answer["id"]
        except Refusal as no:
            self.assertEqual((no.status, no.why), (409, "alike"))
            return [one["id"] for one in no.more["alike"]]
        return "made"

    def test_the_very_name_where_it_must_be_is_the_answer(self):
        self.assertEqual(self.make(), "made")
        ada = self.is_there(20, "Ada Ek", same=True)
        self.is_there(21, "Ada Eck")
        self.assertEqual(self.make(), ada)

    def test_the_same_name_elsewhere_is_a_question(self):
        ada = self.is_there(20, "Ada Ek", works_at=GLOBEX, same=True)
        for works_at in (ACME, None): self.assertEqual(self.make(works_at=works_at), [ada])
        self.assertEqual(self.make(but=[ada]), "made")
        here = self.is_there(21, "Ada Ek", same=True)
        self.assertEqual(self.make(), here)
        self.is_there(22, "Ada Ek", same=True)
        self.assertEqual(self.make(), [ada, here, id_of(22)])

    def test_another_address_is_another_person(self):
        ada = self.is_there(20, "Ada Ek", same=True, email="ada@acme.example")
        self.assertEqual(self.make(email="ek@acme.example"), [ada])
        self.assertEqual(self.make(email="ADA@acme.example"), ada)
        self.assertEqual(self.make(email=""), ada)

    def test_the_same_address_is_the_same_person_whatever_the_name(self):
        self.by_value = [self.is_there(20, "A. Ek", works_at=GLOBEX, email="ada@acme.example")]
        self.assertEqual(self.make(email="ada@acme.example"), id_of(20))
        self.found = []
        self.assertEqual(self.make(email=""), "made")

    def test_what_is_only_like_it_is_told_five_at_the_most(self):
        near = [self.is_there(20 + n, "Ada Eck") for n in range(7)]
        self.assertEqual(self.make(), near[:5])
        self.assertEqual(self.make(but=near[:6]), near[6:])


if __name__ == "__main__": unittest.main()
