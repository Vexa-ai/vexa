"""An address a stranger named never leads into our own network, never brings more than was asked for, and never holds a request for long."""

import io
import socket
import time
import unittest

from core.api.request import open_web, outside, refusal

PUBLIC = "93.184.216.34"
NAMES = {"open.example": [PUBLIC], "inside.example": ["10.1.2.3"], "both.example": [PUBLIC, "127.0.0.1"], "cloud.example": ["169.254.169.254"]}


class StandInWeb:
    """Answers by address. `asked` keeps where a connection really went."""

    def __init__(self, pages): self.pages, self.asked = pages, []

    def addresses(self, host):
        if host not in NAMES: raise socket.gaierror("no such name")
        return NAMES[host]

    def get(self, address, host, target, headers, seconds, hold):
        self.asked.append((address, host, target, headers))
        status, got, body = self.pages["https://" + host + target]
        return status, got, body if hasattr(body, "read1") else io.BytesIO(body)


class Slow:
    """Sends a byte at a time, without end."""
    def read1(self, most): time.sleep(0.05); return b"x"


class OpenWeb(unittest.TestCase):
    def web(self, **pages):
        web = StandInWeb({"https://open.example/" + name: page for name, page in pages.items()})
        outside.use(outside.Outside(web=web))
        return web

    def get(self, address, seconds=20): return open_web.get_public(address, 100, seconds)

    def refused(self, why, address, **more):
        with self.assertRaises(refusal.Refusal) as said: self.get(address, **more)
        self.assertEqual(said.exception.why, why, address)

    def test_only_the_open_internet(self):
        for ip in ("8.8.8.8", "1.1.1.1", "2606:4700:4700::1111"): self.assertTrue(open_web.is_public(ip), ip)
        for ip in ("127.0.0.1", "10.0.0.5", "172.16.3.4", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1", "255.255.255.255",
                   "198.18.0.1", "::1", "::", "fe80::1", "fd00::1", "fec0::1", "::ffff:127.0.0.1", "::ffff:169.254.169.254", "2001:db8::1",
                   "64:ff9b::a9fe:a9fe", "2002:7f00:1::", "2606:4700::5efe:7f00:1", "no number"):
            self.assertFalse(open_web.is_public(ip), ip)

    def test_what_is_not_public_is_not_asked(self):
        web = self.web()
        for address in ("http://open.example/", "ftp://open.example/", "https://user:word@open.example/", "https://open.example:8443/", "https://inside.example/",
                        "https://both.example/", "https://cloud.example/", "https://127.0.0.1/", "https://[::1]/", "https:///", "nothing"):
            self.refused("not_public", address)
        self.refused("no_answer", "https://nowhere.example/")
        self.assertEqual(web.asked, [])

    def test_it_goes_to_the_address_that_was_looked_at(self):
        web = self.web(a=(200, {}, b"hello"))
        self.assertEqual(self.get("https://open.example/a"), (200, b"hello"))
        self.assertEqual(web.asked[0][:3], (PUBLIC, "open.example", "/a"))
        self.assertFalse({"cookie", "authorization"} & {name.lower() for name in web.asked[0][3]})

    def test_a_redirect_is_not_followed(self):
        web = self.web(one=(302, {"location": "https://inside.example/"}, b""))
        self.assertEqual((self.get("https://open.example/one"), len(web.asked)), ((302, b""), 1))

    def test_where_a_redirect_leads_is_looked_at_anew(self):
        web = self.web(near=(302, {"location": "/there"}, b""), there=(200, {}, b"hello"), inside=(301, {"location": "https://inside.example/"}, b""),
                       plain=(307, {"location": "http://open.example/there"}, b""), ring=(302, {"location": "/ring"}, b""), broken=(302, {"location": "https://[x"}, b""))

        def follow(name): return open_web.get_public("https://open.example/" + name, 100, 5, turns=3)
        self.assertEqual(follow("near"), (200, b"hello"))
        for name in ("inside", "plain", "broken"):
            with self.assertRaises(refusal.Refusal) as said: follow(name)
            self.assertEqual(said.exception.why, "not_public", name)
        self.assertEqual({ip for ip, *_ in web.asked}, {PUBLIC})
        web.asked.clear()
        self.assertEqual((follow("ring")[0], len(web.asked)), (302, 4))

    def test_never_more_than_was_asked_for(self):
        self.web(said=(200, {"content-length": "101"}, b""), unsaid=(200, {}, b"x" * 101), fits=(200, {"content-length": "\u00b2"}, b"x" * 100))
        self.refused("too_big", "https://open.example/said")
        self.refused("too_big", "https://open.example/unsaid")
        self.assertEqual(len(self.get("https://open.example/fits")[1]), 100)

    def test_a_slow_one_is_cut_off(self):
        self.web(slow=(200, {}, Slow()))
        began = time.monotonic()
        self.refused("no_answer", "https://open.example/slow", seconds=0.3)
        self.assertLess(time.monotonic() - began, 2)

    def test_a_slow_name_leads_nowhere(self):
        web = self.web(a=(200, {}, b"hello"))
        web.addresses = lambda host: time.sleep(0.1) or [PUBLIC]
        self.refused("no_answer", "https://open.example/a", seconds=0.05)
        self.assertEqual(web.asked, [])


if __name__ == "__main__": unittest.main()
