"""A person's yes and what it allows are one write, and it holds once."""

import datetime
import json
import unittest

from core.api.nodes import yes
from core.api.nodes.tests.stand_in import ANNA, use
from core.api.nodes.write import write
from core.api.request.refusal import Refusal

NOTE, PROGRAM = "00000000-0000-0000-0000-0000000000b1", "00000000-0000-0000-0000-0000000000d1"
WAITING = {"id": "00000000-0000-0000-0000-0000000000e1", "rev": 1, "hash": "0" * 64}
MAKE = [{"op": "make", "body": {"kind": "Note", "text": "bread"}}]
NOW = datetime.datetime(2030, 1, 1, tzinfo=datetime.timezone.utc)


def with_yes(make):
    """A database that notes a yes once."""
    def note(**_):
        if "yes" in database.kept:
            raise Refusal(409, "taken")
        database.kept["yes"] = True
        return [1]
    database = use(core_make_at=make, core_note_confirmed=note)
    return database


def allowed(request):
    return write(ANNA._replace(through="confirm"), MAKE, request=request, first=lambda base: yes.note(base, WAITING, "yes"))


class Yes(unittest.TestCase):
    def test_what_was_not_done_leaves_no_yes(self):
        def refuse(**_):
            raise Refusal(409, "refused")
        database = with_yes(refuse)
        with self.assertRaises(Refusal):
            allowed("request-1")
        self.assertEqual(database.kept, {})

    def test_one_yes_allows_one_write(self):
        database = with_yes([(NOTE, 1, True)])
        allowed("request-1")
        with self.assertRaises(Refusal):
            allowed("request-2")
        self.assertEqual(database.times("core_make_at"), 1)

    def test_a_program_that_asks_again_hears_what_was_done(self):
        body = json.dumps({"kind": "Waiting", "sent": "a1", "until": NOW.isoformat()})
        said = {"lines": [{"source": "confirm", "body": {"choice": "yes"}}], "place": None}
        line = (WAITING["id"], "Waiting", 1, ANNA.account, ANNA.account, NOW, NOW, False, False, False, len(body), False, None, body, said, None, None)
        database = use(core_id_of_key=[WAITING["id"]], core_read_nodes=[line])
        database.kept["request-1"] = {"ops": "a1", "answer": [{"id": NOTE, "rev": 1}]}
        program = ANNA._replace(account=PROGRAM, through="program", acts_for=ANNA.account)
        self.assertEqual(yes.how_it_stands(program, "request-1", "a1"), {"done": [{"id": NOTE, "rev": 1}]})
        self.assertEqual([who.through for who in database.acted], ["asks"])

    def test_the_person_sees_which_program_asks(self):
        """By its own key, or by the key of a job it took; and the person themselves where the key names none."""
        for caller, who in ((ANNA._replace(account=PROGRAM, through="program", acts_for=ANNA.account), PROGRAM),
                            (ANNA._replace(through="job", program=PROGRAM), PROGRAM),
                            (ANNA._replace(through="installer", only_look=True), ANNA.account)):
            with self.subTest(through=caller.through):
                kept = []
                database = use(core_make_at=lambda body, **_: kept.append(body) or [(WAITING["id"], 1, True)])
                yes.ask(caller, "request-1", "install", {}, "a1")
                line = (WAITING["id"], "Waiting", 1, ANNA.account, ANNA.account, NOW, None, False, False, False, 2, False, None, kept[0], {"lines": []}, None, None)
                database.told["core_read_nodes"] = [line]
                self.assertEqual(yes.what_waits(ANNA._replace(through="confirm"), WAITING["id"])["asked_by"], who)


if __name__ == "__main__":
    unittest.main()
