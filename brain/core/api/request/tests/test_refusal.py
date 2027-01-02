"""A refusal tells a person why, and never what the database looks like or that somebody else's Node is there."""

import unittest
from unittest import mock

from core.api.request import refusal
from shared import postgres


class FromDatabase(postgres.Error):
    """`ours`: one of our own functions said it."""
    def __init__(self, code, says="", ours=True, constraint=None, detail=None): super().__init__(says, code, says, detail, constraint, "exec_stmt_raise" if ours else "ExecConstraints")


def answer(*args, **more):
    no = refusal.from_database(FromDatabase(*args, **more))
    return no.status, no.answer()


class Refusals(unittest.TestCase):
    def test_somebody_elses_node_is_not_there(self):
        """Also when our own function said more."""
        status, said = answer("42501", "Anna keeps this")
        self.assertEqual((status, said["reason"]), (404, "not_found"))
        self.assertNotIn("Anna", str(said))

    def test_what_postgresql_says_itself_reaches_nobody(self):
        for code in ("23514", "23505", "23503", "22P02", "42P01", "54000", "XX000", "40001"):
            status, said = answer(code, 'relation "node" violates "node_pkey"', ours=False, constraint="node_pkey", detail="Key (id)=(1) exists")
            self.assertNotIn("node", str(said), code)
            self.assertEqual(refusal.STATUS[said["reason"]], status, code)

    def test_our_own_words_do(self):
        self.assertEqual(answer("23514", "a Node cannot lie in itself"), (409, {"reason": "refused", "error": "a Node cannot lie in itself"}))
        self.assertEqual(answer("23514", "read it again", constraint="node_rev", detail='{"rev": 7}'), (409, {"reason": "changed", "error": "read it again", "rev": 7}))
        self.assertEqual(answer("42501", "sign in again", detail="sign_in_again")[0], 403)
        self.assertEqual(answer("23514", "it is the last way in", detail="last_way"), (409, {"reason": "last_way", "error": "it is the last way in"}))
        self.assertEqual(answer("23514", "only its head is left", constraint="not_kept")[0], 410)
        self.assertEqual(answer("23514", "look again", constraint="changed_since", detail='{"seen": "x"}')[1]["answer"], {"seen": "x"})

    def test_who_only_looks_hears_so(self):
        self.assertEqual(answer("25006", "cannot execute INSERT in a read-only transaction", ours=False),
                         (403, {"reason": "not_allowed", "error": "You may only look here."}))

    def test_a_full_disk_is_remembered_for_the_keepers(self):
        refusal.FULL_HEARD.clear()
        self.assertIsNone(refusal.full_since())
        with mock.patch.object(refusal.time, "time") as now:
            for now.return_value in (1000, 1200, 1400): answer("53100")
            self.assertEqual(refusal.full_since().timestamp(), 1000)
            now.return_value = 1400 + refusal.FULL_KEPT
            self.assertIsNone(refusal.full_since())
        refusal.FULL_HEARD.clear()

    def test_too_much_is_said_only_of_too_much(self):
        """A base that is gone, or a full disk, is no crowd: who reads that waits for others to go, and nobody calls whoever can help."""
        for code, why in (("57P01", "away"), ("57P03", "away"), ("08006", "away"), ("53100", "full")): self.assertEqual((answer(code)[0], answer(code)[1]["reason"]), (503, why), code)
        self.assertEqual(refusal.from_database(postgres.NoConnection("it broke")).why, "away")

    def test_what_is_busy_says_ask_again(self):
        for code in ("40001", "40P01", "55P03", "57014", "53300"): self.assertEqual((answer(code)[0], answer(code)[1]["reason"]), (503, "busy"), code)
        self.assertEqual(refusal.from_database(postgres.Error("one transaction inside another")).status, 500)


if __name__ == "__main__": unittest.main()
