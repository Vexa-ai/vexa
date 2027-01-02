"""A question of a Site that would tell a guest who may do what, or ask what nobody named, is refused when it is written."""

import unittest

from core.api.language.site import check_site

DEALS = {"kind": "Deal", "fields": ["name"], "where": {"op": "eq", "args": [{"op": "get", "args": ["record.stage"]}, "won"]},
         "links": {"met": {"link": "met", "dir": "in", "fields": ["name"], "kind": "Meeting", "names": True}}}


def site(asks=DEALS, **opens): return {"kind": "Site", "name": "For Globex", "pages": {"": {"name": "Welcome", "html": "", "asks": {"deals": asks}}}, "opens": opens}


def tied(**link): return {**DEALS, "links": {"tied": {"link": "met", "dir": "in", "fields": ["name"], **link}}}


class Sites(unittest.TestCase):
    def test_what_is_right_is_taken(self):
        self.assertEqual(check_site(site(tied(links={"in": {"link": "in", "dir": "out", "fields": ["name"]}}), Transcript={"calls": {"sound": {}}}, Deal={"asks": {"it": {
            "kind": "Deal", "fields": ["name"], "of": "{of}"}}})), [])
        self.assertEqual(check_site(site()), [])

    def test_what_a_guest_must_not_be_told_is_refused(self):
        for wrong in (site(tied(link="see")), site(tied(link="lies_in")), site(tied(link="in", kind="Person", names=True)), site(tied(names=True)),
                      site({"kind": "Deal"}), site({**DEALS, "where": {"op": "eq", "args": [{"op": "upper", "args": ["a"]}, "A"]}}), site({**DEALS, "fields": ["facts"]}), site({**DEALS, "of": "{of}"}), site(Connection={"calls": {"list": {}}}),
                      site(Transcript={"calls": {"words": {"pick": "/segments"}}})):
            with self.subTest(wrong): self.assertTrue(check_site(wrong))


if __name__ == "__main__": unittest.main()
