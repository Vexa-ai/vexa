"""The clock: it goes on for as long as the process does; and a share that was not queued to its end is queued to its end, and no other is chosen for the same
start."""

import datetime
import unittest
from unittest import mock

from core.api.request import time_limit
from core.api.request.refusal import Refusal
from core.api.runs import queue as runs, schedule, worker
from core.api.runs.load import Automation
from core.api.runs.tests.stand_in import NOW, use

BODY = {"run_as": "worker-of-notes", "trigger": {"every": 3600, "for_each": {"kind": "Meeting"}}, "steps": []}
NOTES = Automation("notes", 3, BODY, "group", "collection", None, "notes")


class Share(unittest.TestCase):
    def go(self, automation, queue):
        schedule.NEXT.clear()
        with mock.patch.object(schedule, "automations", return_value=[automation]), mock.patch.object(runs, "queue_run", queue), \
             mock.patch.object(schedule.settings, "values", return_value={}), mock.patch.object(schedule.settings, "value_of", return_value=10), \
             mock.patch.object(schedule.many_nodes, "of_the_clock", return_value=([("one", None), ("two", None)], None)) as chosen: schedule.due_now()
        return [call.args[1].split("/")[-1] for call in queue.call_args_list], chosen.call_count

    def setUp(self):
        self.database = use(core_due=[{"since": NOW, "slot": None}], core_save_place=[None],
                            core_place_of=lambda **_: [{"value": asked["value"]} for asked in self.database.was_asked("core_save_place")[-1:]])

    def test_a_share_broken_off_is_queued_to_its_end(self):
        self.assertEqual(self.go(NOTES, mock.Mock(side_effect=[True, Refusal(503, "busy")])), (["one", "two"], 1))
        self.assertEqual(self.go(NOTES, mock.Mock(return_value=True)), (["one", "two"], 0))
        self.assertEqual(self.go(NOTES, mock.Mock(return_value=True)), ([], 0))

    def test_another_version_does_not_take_over_what_was_left(self):
        self.go(NOTES, mock.Mock(side_effect=Refusal(503, "busy")))
        self.assertEqual(self.go(NOTES._replace(rev=4), mock.Mock(return_value=True)), ([], 0))


class MovedBack(unittest.TestCase):
    def test_a_clock_that_was_moved_back_by_an_hour_does_not_stop_what_comes_each_minute(self):
        """The machine was an hour ahead, and somebody put it right. What begins each minute was queued for an hour that is still to come, and stood still until it came."""
        slot, minute = int(NOW.timestamp()) // 60, NOTES._replace(body={**BODY, "trigger": {"every": 60}})
        schedule.NEXT.clear()
        with mock.patch.object(schedule, "automations", return_value=[minute]), mock.patch.object(runs, "queue_run", return_value=True) as queued, \
             mock.patch.object(schedule.settings, "values", return_value={}), mock.patch.object(schedule.settings, "value_of", return_value=10):
            for last, ahead in ((None, datetime.timedelta(hours=1)), (slot + 60, datetime.timedelta(0))):
                use(core_due=[{"since": NOW, "slot": last}])
                with mock.patch.object(schedule, "this_moment", return_value=NOW + ahead): schedule.due_now()
        self.assertEqual([call.args[1] for call in queued.call_args_list], ["clock/%d" % (slot + 60), "clock/%d" % slot])


class EachLook(unittest.TestCase):
    def test_it_has_time_although_that_of_the_one_before_is_over(self):
        left = []
        time_limit.begin(0)
        with mock.patch.object(worker.leader, "lead", return_value=True), \
             mock.patch.object(worker.settings, "values", side_effect=lambda **_: left.append(time_limit.time_left()) or {"worker_on": True}):
            worker._turn("clock", lambda: left.append(time_limit.time_left()))
        self.assertEqual([seconds > 1 for seconds in left], [True, True])       # to read the Settings, and to look


if __name__ == "__main__": unittest.main()
