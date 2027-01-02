"""The key of a link opens one Site and no other, only while the database lets it, and what was closed for one purpose does not open for another."""

import contextlib
import types
import unittest
from unittest import mock

from core.api.guests import who
from core.api.keys.encrypted import Key, encrypt
from core.api.request import a_minute, outside
from core.api.request.forms import Request
from core.api.request.refusal import Refusal
from core.api.signin.host import Host

SITE, OTHER, LINK, ANNA = ("0000000%d-0000-4000-8000-00000000000%d" % (one, one) for one in range(1, 5))
NOW, MAIN = 1_900_000_000, Host("main", "https://main.example", Key(bytes(32)))
KEYS = types.SimpleNamespace(encrypting=Key(b"k" * 32))


class Who(unittest.TestCase):
    def setUp(self):
        self.next, self.now, self.sees = None, NOW, {(LINK, SITE), (LINK, OTHER), (ANNA, SITE)}
        self.enterContext(mock.patch.object(outside, "_in_use", outside.Outside(clock=lambda: self.now, chance=lambda n: b"c" * n, keys=KEYS)))
        self.enterContext(mock.patch.object(who, "_sees", lambda caller: (caller.account, caller.site) in self.sees))
        self.enterContext(mock.patch.object(who, "_next", lambda caller: self.next if caller == who._caller(ANNA, SITE) else None))
        self.enterContext(mock.patch.object(who, "value_of", {"site_keys_a_minute": 100, "site_asks_a_minute": 100, "site_visit_hours": 12}.__getitem__))
        self.enterContext(mock.patch.dict(a_minute.COUNTED, clear=True))
        self.key = encrypt({"link": LINK}, KEYS.encrypting.of("link"), NOW + who.FOR_GOOD)

    def request(self, cookie=None, origin="https://main.example"):
        return Request("1", "main", "POST", "main.example", "/", {}, {"origin": origin}, {"__Secure-brain-site": cookie} if cookie else {}, b"", "192.0.2.1", False)

    def enter(self, site=SITE, key=None, **how):
        """-> what the browser sends from then on"""
        return who.enter(MAIN, self.request(**how), site, key or self.key).partition("=")[2].partition(";")[0]

    def refused(self, why, do, *what, **how):
        with self.assertRaises(Refusal) as no: do(*what, **how)
        self.assertEqual(no.exception.why, why)

    def test_the_cookie_is_for_one_site(self):
        cookie = self.enter()
        self.assertEqual(who.guest_of(MAIN, self.request(cookie), SITE).caller, who._caller(LINK, SITE))
        self.refused("sign_in", who.guest_of, MAIN, self.request(cookie), OTHER)        # though the link would open that one too, by its key
        said = who.enter(MAIN, self.request(), SITE, self.key)
        for word in ("Path=/shared/%s;" % SITE, "HttpOnly", "Secure", "SameSite=Strict"): self.assertIn(word, said)
        self.now += 12 * 3600
        self.refused("sign_in", who.guest_of, MAIN, self.request(cookie), SITE)

    def test_a_key_opens_only_what_it_was_made_for(self):
        self.refused("not_found", self.enter, key=self.enter())                         # a cookie is no key
        self.refused("sign_in", who.guest_of, MAIN, self.request(self.key), SITE)       # and a key no cookie
        self.refused("not_from_here", self.enter, origin="https://other.example")
        self.sees.clear()
        self.refused("not_found", self.enter)                                           # the link has ended

    def test_a_link_that_ended_leaves_a_person_who_they_are(self):
        cookie, anna = self.enter(), types.SimpleNamespace(account=ANNA)
        self.assertEqual(who.guest_of(MAIN, self.request(cookie), SITE, anna).caller.account, LINK)
        self.sees.discard((LINK, SITE))
        self.assertEqual(who.guest_of(MAIN, self.request(cookie), SITE, anna).caller.account, ANNA)

    def test_what_is_to_come_only_its_maker_sees(self):
        cookie, self.next = self.enter(), OTHER
        anna, boris = types.SimpleNamespace(account=ANNA), types.SimpleNamespace(account=LINK)
        self.assertEqual(who.guest_of(MAIN, self.request(cookie), SITE, anna), who.Guest(who._caller(ANNA, OTHER), ANNA))
        for given in ((self.request(cookie), SITE), (self.request(), SITE, boris)):
            self.assertEqual(who.guest_of(MAIN, *given).caller.site, SITE)

    def test_who_was_there_is_noted_with_whoever_is_signed_in(self):
        asked, noted = [], types.SimpleNamespace(execute=lambda sql, values: asked.append(values) or [types.SimpleNamespace(noted=True)])
        self.enterContext(mock.patch.object(who, "as_caller", lambda caller: contextlib.nullcontext(noted)))
        guest = who.guest_of(MAIN, self.request(self.enter()), SITE, types.SimpleNamespace(account=ANNA))
        self.assertTrue(who.opened(guest))
        self.assertEqual(asked, [(SITE, LINK, ANNA)])                                   # the database finds out that Anna is the maker


if __name__ == "__main__": unittest.main()
