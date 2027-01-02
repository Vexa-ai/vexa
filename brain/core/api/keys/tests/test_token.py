"""A key opens only for whom it was made, by who may make it, in its time, and not once it was taken back. In doubt it opens nothing."""

import os
import unittest
from datetime import datetime, timezone

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from core.api.keys import token
from core.api.keys.our_keys import Keys
from core.api.keys.sign import SigningKey, sign
from core.api.request import outside
from core.api.request.forms import BROKER, WORKER
from core.api.request.refusal import Refusal
from shared.stand.database import StandInDatabase

NOW = 1_900_000_000
ANNA, PROGRAM, JOB, SESSION = ("00000000-0000-0000-0000-0000000000%s" % end for end in ("a1", "b1", "c1", "d1"))
API, MACHINE = SigningKey(Ed25519PrivateKey.generate()), SigningKey(Ed25519PrivateKey.generate())


class Database(StandInDatabase):
    """What the tables `pass` and `session` would hold."""

    def __init__(self):
        super().__init__(core_note_login=[1])
        self.kept, self.job, self.fails = set(), None, None

    def core_login_ended(self, key, account):
        if self.fails: raise self.fails
        return [key in self.kept]

    def core_end_login(self, key, until): self.kept.add(key); return [None]

    def core_session_of(self, session): return [self.job] if self.job else []


class Tokens(unittest.TestCase):
    def setUp(self):
        self.database = Database()
        self.on_the_machine = Keys(machine_signing=MACHINE)
        self.in_the_api = Keys(signing=API, machine=MACHINE.public())
        self.at(NOW)

    def at(self, now, keys=None): outside.use(outside.Outside(database=self.database, clock=lambda: now, chance=os.urandom, keys=keys or self.in_the_api))

    def refused(self, status, *what):
        with self.assertRaises(Refusal) as said: token.make_token(*what)
        self.assertEqual(said.exception.status, status)

    def test_an_agent_beside_the_core_comes_in_and_is_nobody(self):
        self.refused(400, None, {"kind": "agent"}, NOW + 60)            # the API makes none
        self.at(NOW, self.on_the_machine)
        for account in (ANNA, WORKER): self.refused(400, account, {"kind": "agent"}, NOW + 60)
        text = token.make_token(None, {"kind": "agent"}, NOW + 15 * token.DAY)
        self.assertEqual([(said["account"], said["what"]["kind"], said["what"]["for"]) for said in self.database.was_asked("core_note_login")], [(WORKER, "agent", WORKER)])
        self.at(NOW)
        said = token.check_token(text)
        self.assertEqual(said[1:4], ("agent", None, NOW + 15 * token.DAY))
        token.take_back(said.id, said.until, WORKER)
        self.assertIsNone(token.check_token(text))
        self.assertIsNone(token.check_token(sign({"id": "a-key", "kind": "program", "until": NOW + 60}, API.of("key"))))

    def test_a_program_comes_in_until_its_time_is_over(self):
        text = token.make_token(PROGRAM, {"kind": "program", "by": PROGRAM, "acts_for": ANNA}, NOW + 60)
        self.assertEqual(token.check_token(text)[1:4], ("program", PROGRAM, NOW + 60))
        self.assertEqual(self.database.was_asked("core_note_login")[0]["what"]["did"], "key_made")
        self.assertNotIn(text, str(self.database.asked))
        self.at(NOW + 60)
        self.assertIsNone(token.check_token(text))

    def test_a_copy_whose_clock_is_a_little_behind_takes_a_key_of_full_length(self):
        """A key of a program lives the longest it may. Another copy made it a moment ago, and the two clocks differ by some seconds."""
        text = token.make_token(PROGRAM, {"kind": "program", "by": PROGRAM, "acts_for": ANNA}, NOW + token.HOUR)
        self.at(NOW - 3)
        self.assertIsNotNone(token.check_token(text))

    def test_each_signer_makes_only_its_own(self):
        self.refused(400, ANNA, {"kind": "machine"}, NOW + 60)
        forged = sign({"id": "1", "kind": "machine", "account": ANNA, "until": NOW + 60}, API.of("key"))
        self.assertIsNone(token.check_token(forged))
        self.assertIsNone(token.check_token(sign({"id": "1", "kind": "program", "account": ANNA, "until": NOW + 60}, API.of("statement"))))
        self.assertIsNone(token.check_token(sign({"id": "1", "kind": "program", "account": ANNA, "until": NOW + 7200}, API.of("key"))))
        self.at(NOW, self.on_the_machine)
        text = token.make_token(ANNA, {"kind": "machine"}, NOW + 60)
        for account, kind in ((WORKER, "machine"), (ANNA, "broker"), (BROKER, "machine")): self.refused(400, account, {"kind": kind}, NOW + 60)
        self.assertIsInstance(token.make_token(BROKER, {"kind": "broker"}, NOW + 60), str)
        self.refused(400, PROGRAM, {"kind": "program"}, NOW + 60)
        self.refused(400, ANNA, {"kind": "machine"}, NOW + 16 * token.DAY)
        self.refused(400, ANNA, {"kind": "machine", "job": JOB}, NOW + 60)
        self.at(NOW)
        self.assertEqual(token.check_token(text).account, ANNA)

    def test_taken_back_goes_for_the_whole_row(self):
        first = token.check_token(token.make_token(PROGRAM, {"kind": "program"}, NOW + 60))
        renewed = token.make_token(PROGRAM, {"kind": "program", "chain": first.id}, NOW + 60)
        self.assertEqual(len(self.database.was_asked("core_note_login")), 1)
        self.assertIsNotNone(token.check_token(renewed))
        token.take_back(first.id, NOW + 60)
        self.assertIsNone(token.check_token(renewed))

    def test_the_key_of_a_job_ends_with_the_job(self):
        text = token.make_token(ANNA, {"kind": "job", "job": JOB, "session": SESSION}, NOW + token.DAY)
        self.assertIsNone(token.check_token(text))
        ends = datetime.fromtimestamp(NOW + 300, timezone.utc)
        self.database.job = {"job": JOB, "until": ends}
        self.assertEqual(token.check_token(text).until, NOW + 300)
        self.assertEqual((self.database.acted[-1].through, self.database.acted[-1].until), ("job", None))      # the database takes no end for a job
        for job, until in ((None, ends), (PROGRAM, ends), (JOB, None)):
            self.database.job = {"job": job, "until": until}
            self.assertIsNone(token.check_token(text))

    def test_what_could_not_be_read_opens_nothing(self):
        text = token.make_token(PROGRAM, {"kind": "program"}, NOW + 60)
        self.database.fails = Refusal(503, "busy")
        with self.assertRaises(Refusal): token.check_token(text)
        self.database.fails = Refusal(400, "invalid")           # a fault of ours must be heard of
        with self.assertRaises(Refusal): token.check_token(text)
        self.database.fails = Refusal(401, "sign_in")
        self.assertIsNone(token.check_token(text))

    def test_what_is_no_key(self):
        for text in (None, "", "x.y", "x.y.z", "a" * 8192, "ы.ы"): self.assertIsNone(token.check_token(text))


if __name__ == "__main__": unittest.main()
