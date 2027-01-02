"""Nobody is erased by anybody else's word, nor by one signature twice."""

import datetime
import unittest
from unittest import mock

from core.api.erase import ask
from core.api.request import outside
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal
from shared.stand.database import StandInDatabase
from shared.stand.people import id_of

ANNA, EVE = id_of("Anna"), id_of("Eve")
DAY = datetime.datetime(2030, 1, 8, tzinfo=datetime.timezone.utc)
SIGNED = {"content": "{}", "signer": ANNA, "signature": "x"}


class Database(StandInDatabase):
    def __init__(self):
        super().__init__(core_ask_erase=[None], core_erase_of=[{"state": "waiting", "due": DAY}], core_erase_needs_keepers=[])
        self.kept = set()

    def core_note_signed(self, content, signer):
        if content["hash"] in self.kept: raise Refusal(409, "taken")
        self.kept.add(content["hash"]); return [1]

    def erased(self):
        """Who asked for it."""
        return [who["as"] for function, _, who in self.asked if function == "core_ask_erase"]


class Ask(unittest.TestCase):
    def setUp(self):
        self.base, self.act = Database(), {"act": "erase", "hash": "h", "ops": [], "until": 0}
        outside.use(outside.Outside(database=self.base))
        self.enterContext(mock.patch.object(ask, "check_signature", lambda **signed: self.act))

    def refused(self, why, *given):
        with self.assertRaises(Refusal) as said: ask.ask(*given)
        self.assertEqual((said.exception.why, self.base.erased()), (why, []))

    def test_by_hand(self):
        self.assertEqual(ask.ask(Caller(ANNA, "browser", fresh=True)), {"state": "waiting", "due": DAY.isoformat(), "needs_keepers": []})
        self.assertEqual(self.base.erased(), ["Anna"])

    def test_a_signature_is_only_for_whoever_signed(self):
        self.refused("not_signed", Caller(EVE, "browser", fresh=True), SIGNED)
        self.act = {**self.act, "act": "write"}
        self.refused("not_signed", Caller(ANNA, "machine"), SIGNED)

    def test_a_signature_asks_once(self):
        ask.ask(Caller(ANNA, "machine"), SIGNED)
        self.assertEqual((self.base.acted[-1].account, self.base.acted[-1].through), (ANNA, "erase"))
        with self.assertRaises(Refusal) as said: ask.ask(Caller(ANNA, "machine"), SIGNED)
        self.assertEqual((said.exception.why, len(self.base.erased())), ("already_done", 1))


if __name__ == "__main__": unittest.main()
