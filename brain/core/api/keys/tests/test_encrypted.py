"""What was given out closed opens with its own key, for its own purpose and in its own time, and in no other way."""

import os
import unittest

from core.api.keys.encrypted import Key, decrypt, encrypt
from core.api.keys.our_keys import Keys
from core.api.request import outside

LOGIN = Key(b"a" * 32).of("login")
ANNA = {"account": "00000000-0000-0000-0000-0000000000a1", "name": "Anna"}


class Encrypted(unittest.TestCase):
    def setUp(self): self.at(1000)

    def at(self, now): outside.use(outside.Outside(clock=lambda: now, chance=os.urandom))

    def test_it_opens_with_its_key_and_in_its_time(self):
        text = encrypt(ANNA, LOGIN, 2000)
        self.assertNotIn("Anna", text)
        self.assertNotEqual(text, encrypt(ANNA, LOGIN, 2000))
        self.assertEqual(decrypt(text, LOGIN), ANNA)
        self.at(2000)
        self.assertIsNone(decrypt(text, LOGIN))

    def test_nothing_else_opens(self):
        text = encrypt(ANNA, LOGIN, 2000)
        self.assertIsNone(decrypt(text, LOGIN.of("code")))
        self.assertIsNone(decrypt(text, Key(b"b" * 32).of("login")))
        self.assertIsNone(decrypt(("A" if text[0] != "A" else "B") + text[1:], LOGIN))
        for broken in (None, "", "x", "ы", "a.b.c", 7): self.assertIsNone(decrypt(broken, LOGIN))

    def test_the_key_before_only_opens(self):
        changed = Key(b"b" * 32, b"a" * 32, "login")
        self.assertEqual(decrypt(encrypt(ANNA, LOGIN, 2000), changed), ANNA)
        self.assertIsNone(decrypt(encrypt(ANNA, changed, 2000), LOGIN))

    def test_it_is_never_shown(self): self.assertNotIn("aaa", "%r %s" % (Keys(encrypting=LOGIN, broker_person=b"a" * 32), [LOGIN]))

    def test_a_forgotten_purpose_is_a_fault(self):
        with self.assertRaises(RuntimeError): encrypt(ANNA, Key(b"a" * 32), 2000)


if __name__ == "__main__": unittest.main()
