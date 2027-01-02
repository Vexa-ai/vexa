"""A place that is not given back, or one person who has them all, would stop the counts of everybody."""

import unittest
from unittest import mock

from core.api.nodes import count
from core.api.request import outside, time_limit
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal

ANNA, BORIS = (Caller("00000000-0000-4000-8000-0000000000%02d" % number, "browser") for number in (1, 2))


class FewLargeOnesAtOnce(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(outside, "_in_use", outside.Outside(settings={"pool_max": 12, "pool_for_counts": 25})))
        self.enterContext(mock.patch.object(time_limit, "time_left", lambda: 0.01))

    def begin(self, caller): return self.enterContext(count._slow_count(caller))

    def refused(self, caller):
        with self.assertRaises(Refusal) as no: count._slow_count(caller).__enter__()
        self.assertEqual((no.exception.status, no.exception.why), (503, "busy"))

    def test_one_place_stays_for_somebody_else(self):
        self.begin(ANNA), self.begin(ANNA)
        self.refused(ANNA)
        self.begin(BORIS)
        self.refused(BORIS)

    def test_a_place_is_given_back_whatever_happened(self):
        for _ in range(9):
            with self.assertRaises(ValueError), count._slow_count(ANNA): raise ValueError
        self.assertEqual(count.AT_WORK.total(), 0)


if __name__ == "__main__": unittest.main()
