"""An act signed with one's own key is done once, as it was signed, in its time."""

import base64
import json
import unittest
from unittest import mock

from core.api.keys.sign import PublicKey
from core.api.request.forms import Caller
from core.api.signin import signed
from core.api.signin.tests.stand_in import MAIN, SignIn

ANNA, BEN = "00000000-0000-0000-0000-0000000000a1", "00000000-0000-0000-0000-0000000000b1"


class ASignature(SignIn):
    def setUp(self):
        super().setUp()
        self.machine["own_keys"] = {ANNA: PublicKey(self.own_key.public_key())}
        self.content = json.dumps({"v": 1, "act": "write", "ops": [{"op": "make"}], "until": self.now + 60, "nonce": "1"})

    def do(self, content=None, by=ANNA):
        signature = base64.urlsafe_b64encode(self.own_key.sign(self.content.encode())).decode()
        return signed.do_signed(MAIN, Caller(BEN, "browser"), content or self.content, by, signature)

    def test_once_and_only_what_was_signed(self):
        self.do()
        self.refused("already_done", self.do)
        self.refused("not_signed", self.do, self.content.replace("make", "end"))
        self.refused("not_signed", self.do, None, BEN)

    def test_who_is_off_the_list_signs_nothing(self):
        with mock.patch.object(signed.admit, "account_still_admitted", lambda host, account: account != ANNA): self.refused("not_let_in", self.do)
        self.do()

    def test_late(self):
        self.later(61)
        self.refused("not_signed", self.do)


if __name__ == "__main__": unittest.main()
