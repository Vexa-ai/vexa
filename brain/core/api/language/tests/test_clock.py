"""When the clock starts something: each start once, and none twice, also when the clocks of a zone are put forward or back."""

import datetime
import unittest

from core.api.language.trigger import is_due, schedule_of


def at(text): return datetime.datetime.fromisoformat(text + "+00:00")


LISBON = {"daily": "01:30", "zone": "Europe/Lisbon"}


class TheClock(unittest.TestCase):
    def test_spans_are_counted_since_1970(self):
        got = schedule_of({"every": 3600}, at("2026-03-01T12:20:00"))
        self.assertEqual((got["at"], got["next"]), (at("2026-03-01T12:00:00"), at("2026-03-01T13:00:00")))
        self.assertEqual(got["slot"], int(at("2026-03-01T12:00:00").timestamp()) // 3600)

    def test_a_start_is_told_once(self):
        now = at("2026-03-01T12:20:00")
        self.assertIsNone(schedule_of({"every": 3600}, now, after=at("2026-03-01T12:00:00"))["slot"])

    def test_the_night_the_clocks_go_forward(self):
        got = schedule_of(LISBON, at("2026-03-29T03:00:00"))
        self.assertEqual((got["slot"], got["at"]), (20260329, at("2026-03-29T01:30:00")))         # there is no 01:30: it is 02:30 of the new time

    def test_the_night_the_clocks_go_back(self):
        got = schedule_of(LISBON, at("2026-10-25T03:00:00"))
        self.assertEqual((got["slot"], got["at"]), (20261025, at("2026-10-25T00:30:00")))         # it comes twice: the first
        self.assertEqual(got["next"], at("2026-10-26T01:30:00"))

    def test_only_on_the_days_that_are_named(self):
        got = schedule_of({**LISBON, "days": [1]}, at("2026-03-05T12:00:00"))
        self.assertEqual((got["slot"], got["next"]), (20260302, at("2026-03-09T01:30:00")))

    def test_nothing_but_the_clock_has_a_start(self): self.assertIsNone(schedule_of({"on": "create", "kind": "Task"}, at("2026-03-05T12:00:00")))


class BeforeADate(unittest.TestCase):
    each = {"kind": "Task", "due": {"field": "due", "lead": 7200}}

    def so_far(self, **settings): return {"record": {"due": "2026-03-01T13:00:00Z"}, "now": at("2026-03-01T12:00:00"), "settings": settings}

    def test_within_the_setting(self): self.assertTrue(is_due(self.each, self.so_far(due_lead_seconds=3600)))

    def test_never_further_than_the_setting(self): self.assertFalse(is_due(self.each, self.so_far(due_lead_seconds=600)))

    def test_without_the_setting_only_when_it_has_come(self): self.assertFalse(is_due(self.each, self.so_far()))


if __name__ == "__main__": unittest.main()
