"""A guest is told what the questions of the Site name and nothing besides: no other field, no id of what is not in it, no file but a picture, no key of it all.

Which Node is in the Site the database decides, and core/sql/reading/tests/site.py asks it. Here it is given, and with each Node the database hands over more
than was asked for: so what is left out was left out by this folder."""

import json
import unittest
from datetime import datetime, timezone
from unittest import mock

from core.api.guests import answers
from core.api.guests.who import Guest
from core.api.nodes.form import Line
from core.api.request import outside
from core.api.request.forms import Caller, Page
from core.api.request.refusal import Refusal
from shared.stand.database import StandInDatabase

SITE, DEAL, MEETING, ADA, SECRET, TRANSCRIPT, PICTURE, LETTER = ("0000000%d-0000-4000-8000-00000000000%d" % (one, one) for one in range(1, 9))
AT, ANNA, MET = datetime(2030, 1, 1, tzinfo=timezone.utc), "00000099-0000-4000-8000-000000000099", 101
DEALS = {"kind": "Deal", "fields": ["name", "about", "with"], "facts": ["moved"], "links": {"met": {"link": "met", "dir": "in", "fields": ["name"], "kind": "Meeting", "names": True}}}
BODY = {"kind": "Site", "name": "For Globex", "by": "Anna", "pages": {"": {"name": "Welcome", "html": "<p>With [[%s]] and [[%s]].</p>" % (ADA, DEAL), "asks": {"deals": DEALS}}},
        "opens": {"Transcript": {"calls": {"words": {"pick": "/segments", "fields": ["text"]}, "sound": {}}}, "Deal": {"html": "<h1>{of}</h1>", "asks": {"this": {**DEALS, "of": "{of}"}}}}}
NODES = {
    SITE: BODY,
    DEAL: {"kind": "Deal", "name": "A portal", "price": 90000, "with": ADA, "about": "Agreed with [[%s]], [[our man|%s]] and %s, see [[%s]]." % (ADA, ADA, ADA, MEETING)},
    MEETING: {"kind": "Meeting", "name": "First call", "notes": "they pay too much"}, TRANSCRIPT: {"kind": "Transcript", "name": "Words"}}
FACTS = [{"at": "2030-01-01", "by": ANNA, "source": "person", "body": body} for body in (
    {"kind": "moved", "to": "won"}, {"kind": "moved", "to": "lost", "because_of": SECRET}, {"kind": "price", "was": 80000})]


def read_lines(base, ids, wants):
    links = {"lines": [{"id": MEETING, "way": "in", "readable": True, "ended": None}, {"id": SECRET, "way": "in", "readable": True, "ended": None}]}
    return {id: Line(id, NODES[id]["kind"], 1, ANNA, ANNA, AT, None, True, True, False, 1, True, None, json.dumps(NODES[id]), {"lines": FACTS}, links, {"lines": ["a Right"]}) for id in ids if id in NODES}


class ForAGuest(unittest.TestCase):
    def setUp(self):
        self.guest = Guest(Caller(ANNA, "site", site=SITE), "one")
        self.asked, self.noted = [], False
        outside.use(outside.Outside(database=StandInDatabase(core_names_linked=[{"node": DEAL, "name": name} for name in ("First call", "Ada")])))
        for where, name, what in (
                (answers, "read_lines", read_lines),
                (answers, "find", lambda caller, **how: {"nodes": [{"id": DEAL}]}), (answers.settings, "value_of", lambda key: 1000), (answers, "opened", lambda guest: self.noted),
                (answers.link_kinds, "names", lambda fresh=False: {MET: "met"}), (answers.files, "get_bytes", self.file),
                (answers.services, "ask_about", self.service), (answers.services, "play_about", lambda *what: self.asked.append(what))):
            self.enterContext(mock.patch.object(where, name, what))

    def file(self, caller, id):
        if id == SECRET: raise Refusal(404, "not_found", "Your Right to it ended.", right_ended="2030-01-01")
        return Page(b"...", {PICTURE: "image/png", LETTER: "application/pdf"}[id])

    def service(self, caller, node, name, inputs):
        self.asked.append((node, name, inputs))
        return {"items": [{"text": "Good morning.", "speaker_mail": "ada@example.test"}], "after": 0, "total": 1, "next": None}

    def not_there(self, door, *what):
        with self.assertRaises(Refusal) as no: door(self.guest, *what)
        self.assertEqual((no.exception.status, no.exception.why, no.exception.more), (404, "not_found", {}))

    def test_a_row_has_what_the_question_names(self):
        [row] = answers.ask(self.guest, "", "deals")["rows"]
        self.assertEqual(row, {
            "id": DEAL, "at": AT.isoformat(), "name": "A portal", "about": "Agreed with , our man and , see [[First call|%s]]." % MEETING,
            "facts": {"moved": [{"kind": "moved", "to": "won", "written": "2030-01-01"}]},
            "met": [{"id": MEETING, "at": AT.isoformat(), "name": "First call"}, {"name": "Ada"}]})
        self.assertEqual(answers.ask(self.guest, DEAL, "this")["rows"], [row])

    def test_what_is_not_in_the_site_has_no_name_there_and_no_id(self):
        """Whoever wrote the text last, and whoever made the Site: what neither put into it says nothing to a guest."""
        page = answers.page(self.guest)
        self.assertEqual(page["html"], "<p>With  and [[A portal|%s]].</p>" % DEAL)
        self.assertEqual(set(page), {"site", "name", "html", "asks", "to", "by"})
        self.noted = True
        self.assertIs(answers.page(self.guest)["told"], True)                   # whoever is noted reads it, and nobody else

    def test_what_the_site_does_not_say_is_not_there(self):
        for door, *what in ((answers.page, "prices"), (answers.page, SECRET), (answers.page, MEETING), (answers.ask, "", "prices"), (answers.about, DEAL, "words"),
                            (answers.about, TRANSCRIPT, "sound"), (answers.about, TRANSCRIPT, "people"), (answers.play, TRANSCRIPT, "words"), (answers.play, SECRET, "sound"),
                            (answers.picture, LETTER), (answers.picture, SECRET)):
            with self.subTest(what): self.not_there(door, *what)
        self.assertEqual(self.asked, [])                                        # and no service was asked for it
        self.assertEqual(answers.picture(self.guest, PICTURE).type, "image/png")

    def test_of_a_line_only_the_fields_that_are_named(self):
        self.assertEqual(answers.about(self.guest, TRANSCRIPT, "words")["items"], [{"text": "Good morning."}])


if __name__ == "__main__": unittest.main()
