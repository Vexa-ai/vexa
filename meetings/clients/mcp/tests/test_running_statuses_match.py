"""The MCP's list of statuses in which a bot is in the meeting is meeting-api's running statuses without
``stopping``, so a 409 for a bot that is there always comes back with its meeting."""
from __future__ import annotations

import ast
import pathlib

from vexa_mcp.builtin_tools import BOT_IN_MEETING_STATUSES

STATUSES = (pathlib.Path(__file__).resolve().parents[4]
            / "meetings/meeting-api/vexa_meeting_api/meeting/tables/statuses.py")


def _running() -> set[str]:
    for node in ast.parse(STATUSES.read_text()).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "BOT_RUNNING_STATUSES" for t in node.targets):
            return set(ast.literal_eval(node.value.args[0]))
    raise AssertionError("meeting-api no longer names BOT_RUNNING_STATUSES")


def test_the_mcp_knows_every_status_of_a_bot_in_the_meeting():
    assert BOT_IN_MEETING_STATUSES == _running() - {"stopping"}
