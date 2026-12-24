"""Every meeting tool in ``tools/list`` says what kind of action it is."""
from __future__ import annotations

import pathlib
import re

from fastapi.testclient import TestClient

from conftest import MEETINGS_MANIFEST
from test_tool_visibility import _app, _list, _session
from vexa_mcp.annotations import ANNOTATIONS

PACKAGE = pathlib.Path(__file__).parents[1] / "vexa_mcp"
DESTRUCTIVE = {"stop_bot", "speak_in_meeting", "delete_meeting"}


def test_the_listed_meeting_tools_carry_a_title_and_all_four_hints():
    with TestClient(_app([])) as client:
        listed = {t["name"]: t for t in _list(client, _session(client))}
    for name in set(ANNOTATIONS) & set(listed):
        a = listed[name]["annotations"]
        assert listed[name]["title"] == a["title"]
        assert all(isinstance(a[h], bool) for h in
                   ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")), name
        assert a["destructiveHint"] is (name in DESTRUCTIVE), name
        assert not (a["readOnlyHint"] and a["destructiveHint"]), name
    assert listed["get_meeting_transcript"]["annotations"]["readOnlyHint"] is True
    # A tool of another domain keeps the specification's cautious defaults.
    assert not listed["flows_list"].get("annotations")


def test_no_meeting_tool_is_left_out():
    shipped = set(re.findall(
        r'operation_id="([a-z_]+)"', "".join(p.read_text() for p in sorted(PACKAGE.glob("*.py")))))
    shipped |= {t["name"] for t in MEETINGS_MANIFEST["tools"]}
    assert shipped == set(ANNOTATIONS)
