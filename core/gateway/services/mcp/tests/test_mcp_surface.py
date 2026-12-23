"""L1 — the MCP surface: the /mcp mount exists, exactly the 18 built-in tools are exposed (plus
meetings' own when meetings is deployed), and the 4 prompts render."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import MEETINGS_TOOLS, meetings_assembly
from vexa_mcp import create_app
from vexa_mcp.prompts import PROMPTS, get_prompt_result

EXPECTED_TOOLS = {
    "parse_meeting_link",
    "request_meeting_bot",
    "update_bot_config",
    "stop_bot",
    "list_meetings",
    "get_meeting_transcript",
    "list_recordings",
    "report_issue",
    "annotate_meeting",
    "speak_in_meeting",
    "get_meeting_chat",
    "search_transcripts",
    # Vexa-ai/vexa#1783: the control rig's meeting_info / meeting_participants, served here.
    "get_meeting",
    "get_meeting_participants",
    "delete_meeting",
    "browser_session_open",
    "bot_accounts_list",
    "bot_account_verify",
}


def test_mcp_mounted_and_tools_match():
    app = create_app("http://gateway.test", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    mcp = app.state.mcp
    assert {t.name for t in mcp.tools} == EXPECTED_TOOLS
    assert not EXPECTED_TOOLS & MEETINGS_TOOLS, "a meetings-manifest tool is still an edge built-in"
    assembled = create_app("http://gateway.test", transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={})), **meetings_assembly())
    assert {t.name for t in assembled.state.mcp.tools} == EXPECTED_TOOLS | MEETINGS_TOOLS
    # The MCP transport is mounted on the app at /mcp.
    assert any(getattr(r, "path", "") == "/mcp" for r in app.routes)


def test_prompt_catalog():
    assert set(PROMPTS) == {
        "vexa.meeting_prep",
        "vexa.during_meeting",
        "vexa.post_meeting",
        "vexa.teams_link_help",
    }


@pytest.mark.parametrize("name", sorted(PROMPTS))
def test_prompts_render(name):
    result = get_prompt_result(name, {
        "meeting_url": "https://teams.live.com/meet/9300000000021?p=x",
        "meeting_platform": "teams",
        "meeting_id": "9300000000021",
        "notes": "quarterly sync",
    })
    assert result.messages, name
    text = result.messages[0].content.text
    assert text.strip()


def test_prompts_only_reference_ported_tools():
    """A prompt must not instruct a tool that was NOT ported (README: blocked on API parity)."""
    skipped = {
        "get_meeting_bundle", "create_transcript_share_link", "update_meeting_data",
        "delete_meeting", "delete_recording", "get_recording_media_download",
        "get_recording_config", "update_recording_config",
    }
    for name in PROMPTS:
        text = get_prompt_result(name, {}).messages[0].content.text
        for tool in skipped:
            assert f"`{tool}`" not in text, f"prompt {name} references skipped tool {tool}"


def test_unknown_prompt_raises():
    with pytest.raises(ValueError):
        get_prompt_result("vexa.nope")


# --- orientation at connect time ---------------------------------------------
# A client that connects should not have to infer what Vexa is from nine tool descriptions.
# `instructions` is the MCP field for that, and it shipped empty.

def test_server_ships_instructions():
    app = create_app("http://gateway.test", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    instructions = app.state.mcp.server.instructions
    assert instructions, "MCP server must ship `instructions` — a connecting client gets no map without it"
    # The canonical flow and the identity vocabulary are the two things it exists to say.
    for expected in ("parse_meeting_link", "request_meeting_bot", "get_meeting_transcript", "native_meeting_id"):
        assert expected in instructions


# --- a tool must refuse an argument it does not declare ----------------------
# Without additionalProperties, fastapi-mcp DROPS an unknown argument before the HTTP call, so a
# server-side guard never sees it and the tool answers 200 as if it had been honoured. Verified
# live: `get_meeting_transcript(limit=2)` returned a transcript with `limit` silently ignored.

def test_every_tool_schema_is_closed():
    app = create_app("http://gateway.test",
                     transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    open_schemas = [
        t.name for t in app.state.mcp.tools
        if isinstance(getattr(t, "inputSchema", None), dict)
        and t.inputSchema.get("type") == "object"
        and t.inputSchema.get("additionalProperties") is not False
    ]
    assert not open_schemas, (
        "these tools accept undeclared arguments and will silently drop them: "
        f"{open_schemas}"
    )


@pytest.mark.parametrize("given, sent", [({}, None), ({"voice_agent_enabled": True}, True)])
def test_a_bot_can_be_sent_able_to_speak(given, sent):
    """speak_in_meeting answers 409 for a bot sent without the switch, so this tool must carry it (#1866)."""
    bodies = []

    def gateway(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(201, json={"id": 1})

    app = create_app("http://gateway.test", transport=httpx.MockTransport(gateway))
    r = TestClient(app).post("/request-meeting-bot", headers={"Authorization": "Bearer k"},
                             json={"native_meeting_id": "abc-defg-hij", **given})
    assert r.status_code < 300, r.text
    assert bodies[0].get("voice_agent_enabled") is sent
