"""One call is one write; what a person must say yes to is not done before; and a Tool never does more than it was offered for."""

import contextlib
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

from core.api.request import outside
from core.api.request.forms import ALL, Caller
from core.api.request.refusal import Refusal
from core.api.tools import call, doing, general, session
from core.api.tools.list import Tool, part_of

ANNA, TASK, OTHER, SESSION = ("00000000-0000-4000-8000-0000000000%s" % end for end in ("a1", "b1", "b2", "d1"))
IN_CHAT = Caller(ANNA, "program", session=SESSION)
OPEN = session.OpenNode(TASK, "Task", 3, {"kind": "Task", "state": "open"}, {}, True)


def tool(**body):
    said = {"kind": "Tool", "name": "close_task", "on": "Task", "input_schema": {"properties": {"task": {"type": "string"}}},
            "steps": [{"op": "edit"}, {"op": "add_fact"}]}
    return Tool("00000000-0000-4000-8000-0000000000e1", 1, {**said, **body}, None, "Tasks", ALL, 1, True)


def gathers(step, so_far, who):
    """A stand-in for steps: each Step wants to write one thing."""
    who["gather"].append({"op": step["op"], "id": TASK, "rev": 3})
    return {"answer": {}, "made": [], "wrote": 0}


class Calls(unittest.TestCase):
    def setUp(self):
        base, self.kept = mock.Mock(), {}
        base.execute.return_value = [(True,)]
        here = mock.patch.object(outside, "_in_use", outside.Outside(clock=lambda: 1_800_000_000.0, chance=bytes))
        here.start()
        self.addCleanup(here.stop)
        self.asked, self.written = mock.Mock(return_value={"waits": "w", "confirm": "https://confirm.example/r/w"}), []
        self.now, self.job, self.tool, self.looks, self.took = session.Now(open=TASK), None, tool(), [OPEN, OPEN], []

        def write(caller, ops, request=None, try_only=False, sent=None, first=None, last=None):
            if first: first(base)
            results = [{"id": op.get("id"), "rev": 4} for op in ops]
            if last: last(base, results)
            self.written.append(ops)
            self.kept[request] = results
            return {"results": results}

        def once(caller, do, request=None, sent=None):
            self.kept[request] = do(base, 0)
            return {"results": self.kept[request]}

        def take(base, session, node, rev, terms):
            self.took.append((node, rev, terms, len(self.written)))
            self.now = self.now._replace(job=node, job_rev=rev)
            return SimpleNamespace(until=datetime(2030, 1, 1, 10, tzinfo=timezone.utc), place=None)

        for where, name, does in (
                (call, "as_caller", lambda caller: contextlib.nullcontext(base)), (call, "tools_of", lambda caller: [self.tool]),
                (doing, "as_caller", lambda caller: contextlib.nullcontext(base)), (doing, "do_step", gathers),
                (call, "answered", lambda base, request, sent: self.kept.get(request)), (doing, "once", once),
                (doing, "read_lines", lambda *a: {}), (call, "look_at", lambda caller, node, tools: OPEN if node == TASK else None),
                (doing.language, "for_each", lambda step, so_far: None), (doing.language, "alone", lambda step: step),
                (doing.settings, "values", lambda *a, **k: {}), (doing.taking_jobs, "take", take),
                (doing.write, "write", write), (call.yes, "ask", self.asked), (call.yes, "how_it_stands", lambda *a: None),
                (session, "now_in", lambda caller: self.now), (session, "job_of", lambda caller, now: self.job),
                (session, "look", lambda base, node, facts: self.looks.pop()),
                (session, "open_node", lambda caller, session, node: {"open": node})):
            patched = mock.patch.object(where, name, does)
            patched.start()
            self.addCleanup(patched.stop)

    def refused(self, *args, **more):
        with self.assertRaises(Refusal) as said: call.call_tool(*args, **more)
        self.assertEqual(self.written, [])
        return said.exception.why

    def test_all_steps_are_one_write(self):
        given = call.call_tool(IN_CHAT, "close_task", {}, open_rev=3)
        self.assertEqual([len(ops) for ops in self.written], [2])
        self.assertEqual(len(given["results"]), 2)

    def test_what_changed_in_between_is_not_written_over(self):
        self.looks = [OPEN._replace(rev=4)]
        self.assertEqual(self.refused(IN_CHAT, "close_task", {}, open_rev=3), "changed")

    def test_what_changed_since_it_was_read_is_not_written_over(self):
        self.assertEqual(self.refused(IN_CHAT, "close_task", {}, open_rev=2), "changed")
        self.assertEqual(self.refused(IN_CHAT, "close_task", {}), "invalid")

    def test_a_tool_that_does_not_fit_is_not_called(self):
        self.now = session.Now()
        self.assertEqual(self.refused(IN_CHAT, "close_task", {}), "does_not_fit")

    def test_what_a_person_confirms_only_waits(self):
        self.tool = tool(confirm=True)
        self.assertEqual(call.call_tool(IN_CHAT, "close_task", {}, open_rev=3)["waits"], "w")
        self.assertEqual(self.written, [])
        self.assertEqual(self.asked.call_args.args[3]["seen"], {"tool": self.tool.id, "rev": 1, "open": {"id": TASK, "rev": 3}})

    def test_nobody_brings_a_yes_of_their_own(self):
        seen = {"tool": self.tool.id, "rev": 1, "open": {"id": TASK, "rev": 3}}
        self.assertEqual(self.refused(IN_CHAT, "close_task", {}, seen=seen, first=lambda base: None), "not_pressed")

    def test_a_yes_holds_for_what_was_seen_and_is_noted_in_the_write(self):
        pressed, noted = Caller(ANNA, "confirm"), []
        self.now, self.tool = session.Now(), tool(confirm=True)
        seen = {"tool": self.tool.id, "rev": 1, "open": {"id": TASK, "rev": 3}}
        self.assertEqual(self.refused(pressed, "close_task", {}, seen={**seen, "rev": 2}, first=noted.append), "changed")
        call.call_tool(pressed, "close_task", {}, seen=seen, first=noted.append)
        self.assertEqual((len(noted), len(self.written)), (1, 1))

    def test_a_yes_to_what_is_there_already_closes_the_question(self):
        self.now, self.tool, noted = session.Now(), tool(confirm=True), []
        seen = {"tool": self.tool.id, "rev": 1, "open": {"id": TASK, "rev": 3}}
        with mock.patch.object(doing.write, "write", lambda *a, **k: {"results": [{"id": OTHER}], "already": True}):
            call.call_tool(Caller(ANNA, "confirm"), self.tool.id, {}, request="number-0001", seen=seen, first=noted.append)
        self.assertEqual((len(noted), self.kept["number-0001"]), (1, [{"id": OTHER}]))

    def test_whoever_asked_hears_what_was_done_after_the_yes(self):
        self.tool = tool(confirm=True)
        with mock.patch.object(call.yes, "how_it_stands", lambda *a: {"done": [{"id": TASK}]}):
            given = call.call_tool(IN_CHAT, "close_task", {}, request="number-0001")
        self.assertEqual((given["results"], given["again"]), ([{"id": TASK}], True))
        self.assertFalse(self.asked.called or self.written)

    def test_the_yes_is_done_in_the_group_it_was_asked_in(self):
        self.job = session.Job({"asks_first": True, "tools": {}})
        with mock.patch.object(session.job_form, "part_in_job", lambda work, name: None):
            call.call_tool(IN_CHAT._replace(group=OTHER), "write", {"ops": [{"op": "end", "id": TASK}]}, request="number-0001")
        _, _, _, does, sent = self.asked.call_args.args
        self.now, self.job = session.Now(), None
        with mock.patch.object(call.general, "write", return_value={"results": []}) as wrote:
            call.call_tool(Caller(ANNA, "confirm"), **does, request="number-0001", first=lambda base: None)
        self.assertEqual((wrote.call_args.args[0].group, wrote.call_args.args[3]), (OTHER, sent))

    def test_a_job_that_asks_first_asks_for_write_too(self):
        self.job = session.Job({"asks_first": True, "tools": {}})
        with mock.patch.object(session.job_form, "part_in_job", lambda work, name: None):
            for name, inputs in (("close_task", {}), ("write", {"ops": [{"op": "end", "id": TASK}]})):
                self.assertEqual(call.call_tool(IN_CHAT, name, inputs, open_rev=3)["waits"], "w")
        self.assertEqual(self.written, [])

    def test_a_job_is_taken_in_the_write_and_once(self):
        self.tool, self.looks = tool(lease="take"), [OPEN]
        self.assertEqual(self.refused(IN_CHAT._replace(session=None), "close_task", {}), "invalid")
        with mock.patch.object(doing.taking_jobs, "terms_in_chat", lambda caller, node: {"ends": "made-up"}):
            first, second = (call.call_tool(IN_CHAT, "close_task", {}, request="number-0001", open_rev=3) for _ in range(2))
        self.assertEqual(self.took, [(TASK, 3, {"ends": "made-up"}, 0)])        # once, as it was read, and before the Tool's own words
        self.assertEqual((first["job"], second["job"], second["again"], len(self.written)), (TASK, TASK, True, 1))

    def test_the_last_word_of_a_job_is_answered_though_its_key_has_ended(self):
        self.job = session.Job({})
        ended = Refusal(401, "sign_in")
        with mock.patch.object(session.job_form, "part_in_job", lambda work, name: "done"), \
                mock.patch.object(session, "now_in", side_effect=[session.Now(job=TASK, job_rev=3), ended]):
            given = call.call_tool(IN_CHAT._replace(through="job"), "close_task", {})
        self.assertEqual((given["job"], len(self.written)), (None, 1))

    def test_what_was_written_is_never_answered_with_a_no(self):
        """Or whoever called would do it a second time."""
        self.tool, self.looks = tool(lease="take", opens=True), [OPEN]
        busy = Refusal(503, "busy")
        with mock.patch.object(doing.taking_jobs, "terms_in_chat", lambda caller, node: {}), mock.patch.object(session, "open_node", side_effect=busy), \
                mock.patch.object(session, "now_in", side_effect=[self.now, busy]):
            given = call.call_tool(IN_CHAT, "close_task", {"task": TASK}, open_rev=3)
        self.assertEqual((given["open"], "job" in given, len(self.written)), (None, False, 1))

    def test_the_key_of_a_job_takes_no_other(self):
        self.job, self.tool = session.Job({}), tool(lease="take")
        with mock.patch.object(session.job_form, "part_in_job", lambda work, name: None):
            self.assertEqual(self.refused(IN_CHAT._replace(through="job"), "close_task", {}), "does_not_fit")

    def test_a_tool_of_the_job_is_for_the_job_whatever_is_open(self):
        self.now, self.job = session.Now(open=OTHER, job=TASK, job_rev=3), session.Job({})
        with mock.patch.object(session.job_form, "part_in_job", lambda work, name: "rules"):
            call.call_tool(IN_CHAT, "close_task", {})
        self.assertEqual(len(self.written), 1)

    def test_a_person_at_the_browser_has_no_session_and_makes_what_a_tool_would_open(self):
        call._refuse_for_the_session(IN_CHAT._replace(session=None), tool(opens=True), False)
        with self.assertRaises(Refusal):
            call._refuse_for_the_session(IN_CHAT._replace(session=None), tool(lease="take"), False)

    # ---- a Setting

    def change(self, **now):
        self.made = []
        before = call.change_setting.Now(ANNA, 1, 1, "how long", "none", None)._replace(**now)
        with mock.patch.object(call.change_setting, "look", lambda *a: before), mock.patch.object(call.change_setting, "make", lambda *a: self.made.append(a) or {"value": 2}):
            return call.call_tool(IN_CHAT, "change_setting", {"key": "made_up", "value": 2})

    def test_a_setting_waits_for_a_yes_though_it_risks_nothing(self):
        self.assertEqual((self.change()["waits"], self.made), ("w", []))
        self.assertEqual(self.asked.call_args.args[3]["seen"], {"open": None, "was": {"value": 1, "set_at": None}})

    def test_nobody_is_asked_for_what_is_so_already(self):
        self.assertTrue(self.change(value=2, set_at=ANNA)["already"])
        self.asked.assert_not_called()


class WhatIsPasted(unittest.TestCase):
    def test_an_address_of_this_brain_opens_its_node_and_no_other_does(self):
        here = outside.Outside(settings={"panel_origin": "https://brain.example"})
        with mock.patch.object(outside, "_in_use", here), mock.patch.object(general, "most_bytes", lambda: 1000), \
                mock.patch.object(general.read, "get_node", lambda caller, id, wants: {"id": id}):
            for pasted in ("https://brain.example/?job=" + TASK, "https://brain.example/page/%s#end" % TASK, TASK):
                self.assertEqual(general.open_one(Caller(ANNA, "program"), {"node": pasted}), {"id": TASK})
            for pasted in ("https://other.example/?job=" + TASK, "https://brain.example.other.example/" + TASK, "https://brain.example/"):
                with self.assertRaises(Refusal) as said: general.open_one(Caller(ANNA, "program"), {"node": pasted})
                self.assertEqual(said.exception.why, "invalid")


class TheJobOfASession(unittest.TestCase):
    def test_a_tool_of_the_same_name_from_another_package_has_no_part(self):
        job = session.Job({"package": "ours", "tools": {"reached": "close_task"}})
        ours, other, by_hand = (tool()._replace(id=id, package=id) for id in ("ours", "other", "by hand"))
        by_hand = by_hand._replace(trusted=False)
        self.assertEqual([part_of(job, one, [ours, other, by_hand]) for one in (ours, other, by_hand)], ["reached", None, None])
        self.assertEqual(part_of(job, other, [other, by_hand]), "reached")         # a job may name a Tool of a Package it stands on

    def test_a_key_whose_job_is_gone_opens_nothing(self):
        with self.assertRaises(Refusal) as said: session.job_of(Caller(ANNA, "job", session=SESSION), session.Now())
        self.assertEqual((said.exception.status, said.exception.why), (409, "over"))
        self.assertIsNone(session.job_of(IN_CHAT, session.Now()))


if __name__ == "__main__": unittest.main()
