"""Those who are no strangers, but have no Right to this Node: they get what a stranger gets, by every address, and see no difference between it and one that never was.

Lena was in the Group and left. Boris is in both Groups where it was shared, and it was taken out of them. Ivo is asked into the Group and has not answered. Greta is in a Group
with another Node of Anna. Kira keeps the Group, and Dana the Brain: to keep what is around is not to read what lies in somebody's own Group."""

import unittest

import at_the_api
from at_the_api import NAME, SECRET

from core.tests import brain


class NoLonger(unittest.TestCase):
    tries, one, asked = at_the_api.AtTheApi.tries, at_the_api.AtTheApi.one, at_the_api.AtTheApi.asked

    @classmethod
    def setUpClass(cls):
        here = cls.enterClassContext(brain.whole("no_longer"))
        cls.anna, cls.kira, cls.boris, cls.lena, cls.ivo, cls.greta, cls.dana = (here.sign_in(name) for name in ("Anna", "Kira", "Boris", "Lena", "Ivo", "Greta", "Dana"))
        group, few = ([cls.done(who, {"op": "make", "body": {"kind": "Group", "name": name}})[0]["id"] for who, name in ((cls.kira, "Acme"), (cls.anna, "Few"))])
        asked = [(cls.kira, group, person, "change" if person is cls.anna else "see") for person in (cls.anna, cls.boris, cls.lena, cls.ivo)] + [(cls.anna, few, cls.boris, "see")]
        for by, to, person, gives in asked: cls.done(by, {"op": "invite", "group": to, "who": brain.address_of(person.name), "gives": gives})
        for _, to, person, _ in asked:
            if person is not cls.ivo: cls.done(person, {"op": "accept", "node": to})
        cls.node = cls.done(cls.anna, {"op": "make", "body": {"kind": "Note", "title": SECRET, "text": SECRET}, "key": NAME})[0]["id"]
        given = [{"op": "link", "src": cls.node, "dst": one, "kind": "lies_in"} for one in (group, few)]
        cls.done(cls.anna, *given)
        for person in (cls.boris, cls.lena, cls.kira):
            if person.reads(cls.node).status != 200: raise AssertionError("%s did not see it before" % person.name)
        cls.done(cls.lena, {"op": "leave", "group": group})
        cls.done(cls.anna, *({**one, "op": "unlink"} for one in given))
        cls.done(cls.anna, {"op": "make", "in": few, "body": {"kind": "Note", "title": "For Greta"}}, {"op": "invite", "group": few, "who": brain.address_of("Greta")})
        cls.done(cls.greta, {"op": "accept", "node": few})

    @staticmethod
    def done(person, *ops):
        answer = person.write(*ops)
        if answer.status != 200: raise AssertionError((person.name, answer))
        return answer.body["results"]

    def test_who_left_the_group(self): self.tries(self.lena)
    def test_from_whom_it_was_taken_back(self): self.tries(self.boris)
    def test_who_is_asked_in_and_has_not_answered(self): self.tries(self.ivo)
    def test_who_was_given_something_else(self): self.tries(self.greta)
    def test_who_keeps_the_group(self): self.tries(self.kira)
    def test_who_keeps_the_brain(self): self.tries(self.dana)


if __name__ == "__main__": unittest.main()
