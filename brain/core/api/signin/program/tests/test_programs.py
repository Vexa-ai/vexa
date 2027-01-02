"""A key goes only where it may, only after the person's own yes, for what they chose; and it ends when they say so."""

import base64
import hashlib
import re
import unittest
import urllib.parse
from unittest import mock

from core.api.keys import token
from core.api.request.forms import Caller, Sent
from core.api.request.refusal import Refusal
from core.api.signin import admit, credentials, login
from core.api.signin.program import agree, register, tokens
from core.api.signin.tests.stand_in import MAIN, SignIn, request

HOME, VERIFIER = "https://assistant.example/back", "v" * 43
ELSE, OWN_SCHEME = "https://else.example/back", "notes://back/here"
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()


class Programs(SignIn):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch("core.api.nodes.find.find", lambda person, **what: {"nodes": []}))
        self.groups = []            # those the person works in
        self.enterContext(mock.patch("core.api.nodes.whoami.who_am_i", lambda person: {"works_in": self.groups, "groups": [{"id": id, "body": {"name": id}} for id in self.groups]}))
        self.came = login.let_in(MAIN, self.proved())
        self.client = register.register(MAIN, {"client_name": "Assistant", "redirect_uris": [HOME]})["client_id"]

    def asked(self, **other):
        return {"client_id": self.client, "redirect_uri": HOME, "response_type": "code", "code_challenge": CHALLENGE, "code_challenge_method": "S256",
                "state": "7", **other}

    def says(self, answer="yes", chosen=None, **asked):
        """The page is opened, and a button on it is pressed. What went back to the program."""
        page = agree.ask_person(MAIN, self.asked(**asked), self.came.login)
        drawn = re.search(r"name=drawn value='([^']+)'", page.body.decode())[1]
        sent = agree.agreed(MAIN, request("POST", cookies=self.came.cookies, form={"drawn": drawn, "answer": answer, "right": "see", **(chosen or {})}))
        self.assertTrue(sent.to.startswith(HOME + "?"))
        return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(sent.to).query))

    def gets(self, **form):
        return tokens.give_tokens(MAIN, {"client_id": self.client, **form})

    def for_the_code(self, code, **other): return self.gets(**{"grant_type": "authorization_code", "code": code, "code_verifier": VERIFIER, **other})

    def renews(self, text): return self.gets(grant_type="refresh_token", refresh_token=text)

    def test_it_gets_what_was_ticked_and_nothing_else(self):
        code = self.says(chosen={"right": "change"})["code"]
        [(program, _, given, _)] = self.database.kept.programs.values()
        self.assertEqual(given, {"right": "change", "groups": [], "connections": []})
        got = self.for_the_code(code)
        key = token.check_token(got["access_token"])
        self.assertEqual((key.kind, key.account, key.acts_for), ("program", program, self.came.login.account))

    def test_nothing_that_gives_more_is_chosen_for_them(self):
        """Anna ticks one Group and overlooks what stands above the list: the program gets no more than that, or nothing."""
        self.groups = ["sales", "deals"]
        with mock.patch("core.api.nodes.find.find", lambda person, **what: {"nodes": [{"id": "her-mail", "name": "Mail"}]}):
            page = agree.ask_person(MAIN, self.asked(), self.came.login, "sales").body.decode()
        self.assertEqual(re.findall(r" name=(\w+) value='[^']*' checked", page), ["group"])
        self.assertEqual(re.findall(r"<input type=(\w+)[^>]* name=all value='(\w+)'", page), [("radio", "yes"), ("radio", "no")])
        self.assertIn("one of the two", self.refused("invalid", lambda: self.says(chosen={"all": "yes", "in_group": "sales"})).say)
        self.assertFalse(self.database.kept.programs)
        for chosen, groups in (({"all": "no", "in_group": "sales"}, ["sales"]), ({"all": "no"}, []), ({"all": "yes"}, "all")):
            self.says(chosen=chosen)
            self.assertEqual([given["groups"] for _, _, given, _ in self.database.kept.programs.values()], [groups])

    def test_the_page_offers_as_much_as_the_rules_give_a_program(self):
        for goes, offered in ((1, ["see"]), (2, ["see", "change"]), (3, ["see", "change", "keep"])):
            self.database.program_goes = goes
            self.assertEqual(re.findall(r"name=right value='(\w+)'", agree.ask_person(MAIN, self.asked(), self.came.login).body.decode()), offered)

    def test_in_which_group_it_writes_is_asked_only_of_who_is_in_several(self):
        drawn = lambda last=None: agree.ask_person(MAIN, self.asked(), self.came.login, last).body.decode()
        self.assertNotIn("name=group", drawn())
        self.groups = ["one"]
        self.assertIn("type=hidden name=group value='one'", drawn())
        self.groups = ["one", "two"]
        for last, chosen in (("two", "two"), (None, "one"), ("left", "one")): self.assertEqual(re.findall(r"value='(\w+)' checked> \w+</label>", drawn(last).split("The Group it")[1]), [chosen])
        self.says(chosen={"group": "two"})
        self.assertEqual(list(self.database.kept.writes_in.values()), ["two"])

    def test_a_no_gives_nothing(self):
        self.assertEqual(self.says("no")["error"], "access_denied")
        self.assertFalse(self.database.kept.programs)

    def test_a_code_works_once_and_only_for_whoever_began(self):
        code = self.says()["code"]
        self.refused("invalid_grant", lambda: self.for_the_code(code, code_verifier="w" * 43))
        self.for_the_code(code)
        self.refused("invalid_grant", self.for_the_code, code)

    def test_to_an_address_nobody_knows_nothing_is_sent(self):
        self.refused("invalid", agree.ask_person, MAIN, self.asked(redirect_uri=ELSE), self.came.login)
        self.client = register.register(MAIN, {"redirect_uris": [HOME, ELSE, "http://127.0.0.1/"]})["client_id"]
        self.assertIn(ELSE, self.refused("invalid", agree.ask_person, MAIN, self.asked(redirect_uri=ELSE), self.came.login).say)
        for known in (HOME, "http://127.0.0.1:5000/"): agree.ask_person(MAIN, self.asked(redirect_uri=known), self.came.login)

    def test_off_the_list_no_key_goes_there(self):
        code, got = self.says()["code"], self.for_the_code(self.says()["code"])
        self.set(program_addresses=[])
        self.refused("invalid_grant", self.for_the_code, code)
        self.refused("invalid_grant", self.renews, got["refresh_token"])

    def test_a_program_with_a_scheme_of_its_own(self):
        self.set(program_addresses=[OWN_SCHEME])
        self.client = register.register(MAIN, {"client_name": "Notes", "redirect_uris": [OWN_SCHEME]})["client_id"]
        page = agree.ask_person(MAIN, self.asked(redirect_uri=OWN_SCHEME), self.came.login)
        self.assertIn("a program on this computer (notes:)", page.body.decode())

    def test_whoever_did_not_sign_in_again_does_so_first(self):
        self.later(601)
        sent = agree.ask_person(MAIN, self.asked(), self.came.login)
        self.assertIsInstance(sent, Sent)
        self.assertTrue(sent.to.startswith("https://house.example/"))

    def test_a_renewal_that_was_copied_ends_all_of_them(self):
        first = self.for_the_code(self.says()["code"])
        second = self.renews(first["refresh_token"])
        self.renews(first["refresh_token"])       # its answer was lost: once more, for a short time
        self.later(tokens.AGAIN + 1)
        self.database.kept.used = {used for used in self.database.kept.used if used != self.once_more(first["refresh_token"])}
        self.refused("invalid_grant", self.renews, first["refresh_token"])
        self.assertIsNone(token.check_token(second["access_token"]))
        self.refused("invalid_grant", self.renews, second["refresh_token"])

    def once_more(self, text):
        """What the database would have forgotten by now: the memory of the stand-in has no end."""
        row = tokens.encrypted.decrypt(text, MAIN.key_for(tokens.RENEW))
        return tokens._hash("renewal again", row["once"])

    def test_the_person_ends_it(self):
        got = self.for_the_code(self.says()["code"])
        [(program, _, _, _)] = self.database.kept.programs.values()
        tokens.revoke(Caller(self.came.login.account, "browser"), program)
        self.assertIsNone(token.check_token(got["access_token"]))
        self.refused("invalid_grant", self.renews, got["refresh_token"])
        self.refused("not_allowed", tokens.revoke, Caller(program, "program"), program)

    def test_off_the_list_their_programs_stop_too(self):
        """At the next request, and not only at the next renewal."""
        person = self.came.login.account
        ours = token.check_token(self.for_the_code(self.says()["code"])["access_token"])
        keys = [ours, ours._replace(kind="installer", account=person, by=None, acts_for=None),
                ours._replace(kind="job", account=person, acts_for=None), ours._replace(kind="job", account=person, by=None, acts_for=None),
                ours._replace(kind="machine", account=person, by=None, acts_for=None)]
        never_signed_in = ours._replace(kind="machine", account="00000000-0000-0000-0000-0000000000c1", by=None, acts_for=None)
        self.assertTrue(all(admit.person_still_there(MAIN, key) for key in keys))
        self.set(own_people=[])
        self.assertFalse(any(admit.person_still_there(MAIN, key) for key in keys))
        self.assertTrue(admit.person_still_there(MAIN, never_signed_in))
        self.later(0)
        self.database.away = True
        self.refused("busy", admit.person_still_there, MAIN, ours)

    def test_with_the_way_in_it_was_let_in_by(self):
        """They have another one that is still good, and the program does not live on by it."""
        self.set(own_people=["anna@ours.example", "ben@ours.example"])
        credentials.add_signin(MAIN, self.proved("ben@ours.example", why="add", asked_by=self.came.login))
        key = token.check_token(self.for_the_code(self.says()["code"])["access_token"])
        self.set(own_people=["ben@ours.example"])
        self.assertFalse(admit.person_still_there(MAIN, key))

    def test_a_code_is_not_used_up_for_a_key_that_could_not_be_made(self):
        code = self.says()["code"]
        with mock.patch.object(token, "make_token", side_effect=Refusal(503, "busy")): self.refused("busy", self.for_the_code, code)
        self.for_the_code(code)

    def test_the_page_of_a_program(self):
        id, away = "https://assistant.example/me", (404, b"")
        there = (200, ('{"client_id": "%s", "redirect_uris": ["%s"]}' % (id, HOME)).encode())
        for memory in (register.READ, register.HELD, register.NO_PROGRAM): memory.kept.clear()
        with mock.patch.object(register.open_web, "get_public", side_effect=[away, there]):
            self.assertIsNone(register.program_of(MAIN, id))
            register.NO_PROGRAM.kept.clear()            # a minute later
            self.assertEqual(register.program_of(MAIN, id).addresses, (HOME,))
        self.assertIsNone(register.program_of(MAIN, "https://["))

    def test_what_cannot_be_read_does_not_take_its_key_away(self):
        """A program that hears "invalid" throws away what it has, and its person has to let it in once more."""
        got = self.for_the_code(self.says()["code"])
        self.database.away = True
        self.refused("busy", self.renews, got["refresh_token"])

    def test_a_program_that_asks_for_more_words_gets_the_one_there_is(self):
        self.assertEqual(self.for_the_code(self.says(scope="brain look offline_access")["code"])["scope"], "brain")

    def test_an_installer_only_looks(self):
        got = self.for_the_code(self.says(scope="look")["code"])
        self.assertEqual((got["scope"], "refresh_token" in got), ("look", False))
        self.assertEqual(token.check_token(got["access_token"]).kind, "installer")
        self.assertFalse(self.database.kept.programs)


if __name__ == "__main__": unittest.main()
