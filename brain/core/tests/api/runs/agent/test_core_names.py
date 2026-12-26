"""The names the agent uses of the real core exist and take the arguments the agent gives them. No database."""
import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

import inspect
import unittest

os.environ.setdefault("BRAIN_OPERATOR", "00000000-0000-0000-0000-000000000000")
from core.api.request import errors
from core.api.server import app


def takes(function, *args, **kw):
    inspect.signature(function).bind(*args, **kw)


class CoreNamesTest(unittest.TestCase):
    def test_functions(self):
        s = app.agent_core()
        takes(app.main, on_worker=None)
        takes(s.not_ended, "me")
        takes(s.thread_state)
        takes(s.take_thread_state, None)
        takes(s.core_setting, "worker_on")
        takes(s.session_submission, "me", "tool", {}, 1)
        takes(s.audience_allows, None, set(), set(), False)
        takes(s.R, {}, "id")
        takes(s.mcp.call_tool, "me", "tool", {}, session="s", guard=None)
        takes(s.mcp.handle, "me", {}, session="s")
        takes(s.mcp.declared, "me")
        takes(s.mcp.unwrap, "tool", {})
        takes(s.toolsession.new_session, "me")
        takes(s.toolsession.check_session, "me", "s")
        takes(s.toolsession.lease_of, "me", "s")
        takes(s.toolsession.open_in_session, "me", "s", "id")
        takes(s.toolsession.input_key_text, "tool", {})
        takes(s.toolsession.is_read_tool, [])
        takes(s.seedkeys.sid, "key")
        takes(s.seedkeys.key_id, "me", "key")
        takes(s.seedkeys.space_key_id, "space", "key")
        takes(s.connections.door_settings)
        takes(s.connections.node_owner, "me", "id", {})
        takes(s.worker.signed, "/own", {})
        takes(s.changes.subscribe, print)
        takes(s.changes.up)
        takes(s.changes.kinds, "me", ["id"])

    def test_values(self):
        server = app.agent_core()
        for holder, name in ((server, "AGENT"), (server, "KIND_NAMES"), (server, "SESSION_WORKERS"), (server.mcpauth, "AGENT"),
                             (server.worker, "OPENER"), (server.seedkeys, "OPERATOR")):
            self.assertTrue(hasattr(holder, name), name)
        self.assertTrue(issubclass(errors.Fail, Exception))


if __name__ == "__main__":
    unittest.main()
