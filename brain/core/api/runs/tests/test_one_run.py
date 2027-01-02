"""One run: it goes on after its last Step, writes nothing once it is lost, and does not go in a ring."""

import datetime
import json
import unittest
from unittest import mock

from core.api.request.refusal import Refusal
from core.api.runs import queue, threads, worker
from core.api.runs import run as one_run
from core.api.runs.load import Automation, NotNow
from core.api.runs.loops import Chain
from core.api.runs.outcome import Ended
from core.api.runs.queue import Run
from core.api.runs.tests.stand_in import NOW, use

LIMITS = {"run_tries": 5, "request_retries": 2, "linked_at_once": 50, "ring_again": 2, "ring_writes": 100}
BODY = {"run_as": "worker-of-notes", "trigger": {"every": "day"}, "steps": [{"op": "make", "n": 1}, {"op": "make", "n": 2}]}
NOTES = Automation("notes", 3, BODY, "group", "collection", None, "notes")
SAID = {"rev": 3, "trigger": 0, "on": "clock", "order": None, "depth": 1, "chain": {"id": "c", "by": "notes", "seen": []}, "cause": "clock/1"}
DONE = {"state": "done", "why": None, "answer": None, "made": [], "wrote": 1}

A_RUN = Run(id="run", automation="notes", lease="lease", until=NOW, input=SAID, queued=NOW, tries=1, step=None, kept=None, began=NOW)


class OneRun(unittest.TestCase):
    def go(self, run, steps, mine=True, **answers):
        """-> (the database, the Steps that were done)"""
        database = use(**{"core_still_mine": [mine], "core_reached": [True], "core_try_later": [None], "core_give_back": [True], "core_finish_run": [None], **answers})
        with mock.patch.object(one_run, "may_begin", return_value=(NOTES, LIMITS, BODY["trigger"])), \
             mock.patch.object(one_run, "do_step", side_effect=steps) as do: one_run.do_run(run)
        return database, [call.args[0]["n"] for call in do.call_args_list]

    def test_it_goes_on_after_its_last_step(self):
        first, _ = self.go(A_RUN, [DONE, DONE])
        reached = first.was_asked("core_reached")[0]
        database, done = self.go(A_RUN._replace(step=reached["step"], kept=reached["kept"]), [DONE])
        self.assertEqual(done, [2])
        self.assertEqual(database.was_asked("core_finish_run")[0]["result"], {"state": "done", "wrote": 2})

    def test_of_many_it_says_how_many_were_refused_and_why(self):
        """Some things were not written. Its Keeper reads that, also when another Worker ended the run; what went well stays."""
        each = Automation("notes", 3, {**BODY, "steps": [{"op": "make", "n": 1, "each": {"items": ["a", "b", "c", "d"]}}, {"op": "map", "n": 2}]}, "group", "collection", None, "notes")
        with mock.patch(f"{__name__}.NOTES", each), mock.patch.object(one_run.steps, "for_each", lambda step, so_far: step.get("each")):
            first, _ = self.go(A_RUN, [DONE, Refusal(403, "not_allowed"), Refusal(413, "too_big"), DONE, {**DONE, "refused": {"not_allowed": 1}}])
            reached = first.was_asked("core_reached")[0]
            second, _ = self.go(A_RUN._replace(step=reached["step"], kept=json.loads(json.dumps(reached["kept"]))), [{**DONE, "refused": {"not_allowed": 1}}])
        for database in (first, second):
            self.assertEqual(database.was_asked("core_finish_run")[0]["result"], {"state": "done", "why": "3 refused: 2 not allowed, 1 too big", "wrote": 3})

    def test_it_goes_on_for_whom_it_was(self):
        """A Step said for whom. Whoever takes the run up works for the same person, by the same Grant, and the database asks whether that lives."""
        anna = {"person": "anna", "grant": "her-grant"}
        first, _ = self.go(A_RUN, [{**DONE, "for": anna}, DONE])
        reached = first.was_asked("core_reached")[0]
        for_whom = []
        self.go(A_RUN._replace(step=reached["step"], kept=reached["kept"]), lambda step, so_far, who: for_whom.append(so_far["trigger"]) or DONE)
        self.assertEqual(for_whom, [anna])

    def test_tried_again_it_goes_by_the_same_clock(self):
        """Else a service is asked something else by the same number, and the Broker refuses it for good."""
        began, clocks = NOW - datetime.timedelta(minutes=2), []
        self.go(A_RUN._replace(tries=2, began=began), lambda step, so_far, who: clocks.append(so_far["now"]) or DONE)
        self.assertEqual(clocks, [began] * 2)

    def test_whether_it_may_begin_is_judged_by_the_time_it_is(self):
        """It waited, and meanwhile its time was over."""
        late = Automation("notes", 3, {**BODY, "when": {"op": "future", "args": ["2030-01-07T08:59:00Z"]}}, "group", "collection", None, "notes")
        with mock.patch(f"{__name__}.NOTES", late): _, done = self.go(A_RUN._replace(tries=2, began=NOW - datetime.timedelta(minutes=2)), [DONE, DONE])
        self.assertEqual(done, [])

    def test_what_each_is_about_is_looked_for_in_the_group_it_works_in(self):
        """A name in the Group of a person leads to the same Node, whether a Step writes to it or goes through what is linked to it."""
        work = one_run.Work(A_RUN, NOTES, LIMITS, {"trigger": None}, "sales")
        with mock.patch.object(one_run, "node_at", return_value="list") as at, mock.patch.object(one_run, "all_linked", return_value=[{"id": "town"}]):
            self.assertEqual(one_run._all_of(work, {"linked": {"node": {"name": "towns"}}}), [("town", {"id": "town"})])
        self.assertEqual(at.call_args.args[1]["through"], work.who(0, "")["through"])
        self.assertEqual(work.through["group"], "sales")

    def works_in(self, lies_in, stands, narrower=None):
        """-> (the Group this run works in, how it ended). narrower: what the database says of two that are not the same."""
        bark = NOTES._replace(group="all", lies_in=lies_in)
        with mock.patch(f"{__name__}.NOTES", bark), mock.patch.object(one_run, "open_node", return_value={"stands_in": stands, "rev": 3, "body": {}}):
            groups = []
            database, _ = self.go(A_RUN._replace(input={**SAID, "node": "node"}), lambda step, so_far, who: groups.append(who["caller"].group) or DONE, core_narrower=[narrower])
        return (groups or [None])[0], database.was_asked("core_finish_run")[0]["result"]

    def test_one_of_all_works_where_its_node_stands(self):
        self.assertEqual(self.works_in(None, "sales")[0], "sales")
        self.assertEqual(self.works_in(None, "all")[0], "all")

    def test_one_that_lies_in_a_closed_group_works_there_when_a_service_begins_it(self):
        """Else it would not find again what it wrote there."""
        self.assertEqual(self.works_in("vexa users", "all", narrower="vexa users")[0], "vexa users")
        self.assertEqual(self.works_in("vexa users", "vexa users")[0], "vexa users")

    def test_where_neither_group_is_inside_the_other_it_does_not_run_and_says_so(self):
        self.assertEqual(self.works_in("vexa users", "sales", narrower=None), (None, {"state": "refused", "why": "groups_apart", "wrote": 0}))

    def test_once_lost_it_says_nothing(self):
        database, _ = self.go(A_RUN, [Refusal(409, "over")], mine=False)
        self.assertEqual((database.was_asked("core_finish_run"), database.was_asked("core_reached")), ([], []))

    def test_busy_waits_and_the_last_try_ends_it(self):
        database, _ = self.go(A_RUN, [Refusal(503, "busy")])
        self.assertEqual((len(database.was_asked("core_try_later")), database.was_asked("core_finish_run")), (1, []))
        database, _ = self.go(A_RUN._replace(tries=5), [Refusal(503, "busy")])
        self.assertEqual(database.was_asked("core_finish_run")[0]["result"], {"state": "failed", "why": "too_many_tries", "step": 0, "wrote": 0})

    def test_a_busy_database_does_not_make_what_is_done_failed(self):
        busy = [Refusal(503, "busy"), Refusal(503, "busy")]

        def end(**_):
            if busy: raise busy.pop()
            return [None]

        with mock.patch.object(queue.STOPPING, "wait"):
            database, _ = self.go(A_RUN._replace(until=NOW + datetime.timedelta(hours=1)), [DONE, DONE], core_finish_run=end)
        self.assertEqual([asked["result"]["state"] for asked in database.was_asked("core_finish_run")], ["done"] * 3)

    def test_what_did_not_begin_is_no_try(self):
        database = use(core_give_back=[True])
        for no in (Refusal(503, "busy"), NotNow()):
            with mock.patch.object(one_run, "may_begin", side_effect=no), mock.patch.object(queue.STOPPING, "wait"): one_run.do_run(A_RUN)
        self.assertEqual(len(database.was_asked("core_give_back")), 2)

    def test_stopped_in_the_midst_of_a_step_it_was_a_try(self):
        """It may have asked a service already. Given back as if nobody had tried it, it would begin anew, and ask by another clock."""
        database = use(core_still_mine=[True], core_try_later=[None], core_give_back=[True])
        with mock.patch.dict(threads.GOING, {mock.Mock(is_alive=lambda: True): A_RUN}, clear=True): threads.give_all_back(0)
        self.assertEqual((len(database.was_asked("core_try_later")), database.was_asked("core_give_back")), (1, []))


class SignOfLife(unittest.TestCase):
    def test_it_comes_from_a_process_that_does_not_lead_and_not_for_ever(self):
        """Without it a second one goes beside a run that goes; with it for ever, one whose thread hangs is never taken by anybody."""
        database, hour = use(core_hold_runs=[1]), datetime.timedelta(hours=1)
        goes, hangs = A_RUN._replace(id="goes", until=NOW + hour), A_RUN._replace(id="hangs", until=NOW - hour)
        [(name, do)] = [(name, do) for name, do, _, _ in worker.LOOPS if do is threads.sign_of_life]
        with mock.patch.dict(threads.GOING, {1: goes, 2: hangs}, clear=True), mock.patch.object(worker.leader, "lead", return_value=False): worker._turn(name, do)
        self.assertEqual([asked["runs"] for asked in database.was_asked("core_hold_runs")], [["goes"]])


class Ring(unittest.TestCase):
    def chain(self, seen=()): return Chain({"automation": "notes", "chain": {"id": "c", "by": "anna", "seen": list(seen)}}, LIMITS)

    def test_the_same_write_again_in_one_chain_ends_it(self):
        cause = self.chain().seen_before("0", "")("node", ["done"])
        with self.assertRaises(Ended) as ended: self.chain(cause["chain"]["seen"]).seen_before("0", "")("node", ["done"])
        self.assertEqual((ended.exception.state, ended.exception.why), ("refused", "ring"))

    def test_one_that_writes_something_new_each_time_ends_too(self):
        seen = []
        for turn in range(LIMITS["ring_again"]): seen = self.chain(seen).seen_before("0", "")("node", [turn])["chain"]["seen"]
        with self.assertRaises(Ended): self.chain(seen).seen_before("0", "")("node", ["new"])


if __name__ == "__main__": unittest.main()
