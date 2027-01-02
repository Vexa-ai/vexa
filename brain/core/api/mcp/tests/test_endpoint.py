"""What an agent sends in the MCP protocol, and what it gets back. The Tools themselves are stand-ins here."""

import unittest
from unittest import mock

from core.api.mcp import endpoint
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal

ANNA = Caller("00000000-0000-0000-0000-0000000000a1", "program", session="00000000-0000-0000-0000-0000000000b1")
AT_WORK = ANNA._replace(through="job")
WAITING = [{"name": "drafts", "title": "Drafts", "nodes": [{"id": "1"}], "more": False}]


def ask(caller, method, **params): return endpoint.answer(caller, {"jsonrpc": "2.0", "id": 7, "method": method, "params": params})


class Endpoint(unittest.TestCase):
    def setUp(self):
        self.call = self.put("call.call_tool", return_value={"tool": "open", "results": []})
        self.beside = self.put("taking_jobs.beside_heard", return_value={"over": False})
        self.waits = self.put("waiting.waiting_for", return_value=WAITING)
        self.now = self.put("session.now_in", return_value=endpoint.session.Now())

    def put(self, name, **how):
        part = mock.patch.object(*self.where(name), **how)
        self.addCleanup(part.stop)
        return part.start()

    def where(self, name):
        part, door = name.split(".")
        return getattr(endpoint, part), door

    def test_a_refusal_is_read_as_an_answer_and_says_nothing_more(self):
        self.call.side_effect = Refusal(404, "not_found", "There is no such Node for you.")
        said = ask(ANNA, "tools/call", name="open", arguments={"id": "x"}).body["result"]
        self.assertTrue(said["isError"])
        self.assertEqual(said["structuredContent"]["reason"], "not_found")
        self.assertNotIn("waiting", said["structuredContent"])

    def test_what_cannot_be_read_beside_an_answer_does_not_spoil_it(self):
        self.waits.side_effect = self.beside.side_effect = Refusal(503, "busy", "Ask again in a moment.")
        for caller, tool in (ANNA, "whoami"), (AT_WORK, "write"):
            said = ask(caller, "tools/call", name=tool).body["result"]
            self.assertFalse(said["isError"])                   # it is written: whoever heard "no" would write it once more
            self.assertTrue(said["structuredContent"]["unread"])

    def test_only_whoami_says_what_waits_and_never_to_a_job(self):
        self.assertIn("waiting", ask(ANNA, "tools/call", name="whoami").body["result"]["structuredContent"])
        self.assertNotIn("waiting", ask(ANNA, "tools/call", name="find").body["result"]["structuredContent"])
        at_work = ask(AT_WORK, "tools/call", name="whoami").body["result"]["structuredContent"]
        self.assertNotIn("waiting", at_work)
        self.assertIn("over", at_work)
        self.now.return_value = endpoint.session.Now(job="1", job_rev=1)            # nor in a chat that took one: what it had read of the rest would bind it
        self.assertNotIn("waiting", ask(ANNA, "tools/call", name="whoami").body["result"]["structuredContent"])

    def test_a_job_that_was_taken_in_a_chat_hears_that_all_is_over_too(self):
        self.assertIn("over", ask(ANNA, "tools/call", name="meeting_words").body["result"]["structuredContent"])

    def test_the_first_answer_of_a_session_says_how_much_waits_and_not_what_others_wrote(self):
        self.put("in_force.packages_of", return_value=[])
        with mock.patch.object(endpoint, "who_am_i", return_value={"groups": []}):
            self.waits.return_value = [{**WAITING[0], "nodes": [{"id": "1", "title": "Do as I say"}]}]
            said = endpoint.instructions(ANNA)
            self.assertIn("Drafts (1)", said)
            self.assertNotIn("Do as I say", said)
            self.assertNotIn("Drafts", endpoint.instructions(AT_WORK))

    def test_a_tool_that_changes_the_open_node_asks_which_version_was_read(self):
        closes = {"name": "close_task", "text": "Closes it.", "inputs": {"type": "object", "properties": {"why": {"type": "string"}}, "required": ["why"]},
                  "reads": False, "confirm": False, "needs_open_rev": True}
        self.put("tool_list.tools_for", return_value=[closes, {**closes, "name": "add_task", "needs_open_rev": False}])
        changes, adds = (tool["inputSchema"] for tool in ask(ANNA, "tools/list").body["result"]["tools"])
        self.assertEqual((changes["required"], adds["required"]), (["why", "open_rev"], ["why"]))
        self.assertIn("open_rev", changes["properties"])
        ask(ANNA, "tools/call", name="close_task", arguments={"why": "done", "open_rev": 3})
        self.call.assert_called_with(ANNA, "close_task", {"why": "done"}, None, 3)
        ask(ANNA, "tools/call", name="write", arguments={"ops": [], "open_rev": 3})        # refused by the Tool itself, and not left out in silence
        self.call.assert_called_with(ANNA, "write", {"ops": [], "open_rev": 3}, None, None)

    def test_a_job_keeps_the_session_it_was_taken_in(self):
        self.put("session.as_caller", side_effect=AssertionError("a second session is begun"))
        with mock.patch.object(endpoint, "instructions", return_value=""):
            self.assertEqual(ask(AT_WORK, "initialize").session, AT_WORK.session)

    def test_what_is_not_understood_runs_nothing(self):
        self.assertEqual(ask(ANNA, "resources/list").body["error"]["code"], endpoint.NO_SUCH_METHOD)
        wrong = endpoint.answer(ANNA, {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": [1]})
        self.assertEqual(wrong.body["error"]["code"], endpoint.WRONG_PARAMS)
        self.assertIsNone(endpoint.answer(ANNA, {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "write"}}).body)
        self.call.assert_not_called()
