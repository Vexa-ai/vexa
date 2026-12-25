"""A tool that a text of ours names is a tool the client is served.

An agent told to call a tool that is not there loses its first step, so every text it reads (the server's
instructions, the prompts, each tool's own description and arguments, the Claude Code plugin's skills) and
the README's lists are held to the served list, with the switchable features on and off.

Any snake_case word in those texts must be a served tool, an argument of one, or a word listed below.
"""
from __future__ import annotations

import json
import pathlib
import re

import httpx
import pytest

from conftest import GATEWAY_URL, meetings_assembly
from vexa_mcp import create_app
from vexa_mcp.prompts import PROMPTS, get_prompt_result

MCP = pathlib.Path(__file__).resolve().parents[1]
PLUGIN = MCP.parent / "claude-plugin"
IDENTITY = MCP.parents[1] / "identity" / "vexa_identity"

#: Words of the texts that are no tool and no argument: fields of an answer, and values.
NOT_TOOLS = set("""
    already_exists check_id completion_reason expires_at has_more listener_state listener_ts new_lines next_index
    opened_by session_id ui_action verified_at view_path vnc_password ws_path
    browser_bots google_meet nextcloud_talk open_browser_session signed_out vexa_call voice_note
    mail_join mail_minutes mail_prep mail_rsvp crm_deal your_key your_value
    vexa_api_key vexa_mcp_url guest_prelobby_failure guest_retry retry_signed_in
""".split())

WORD = re.compile(r"(?<![\w./{-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w/])")


def _identity(request: httpx.Request) -> httpx.Response:
    found = {"/.well-known/mcp-tools.json": "mcp.tools.v1.json", "/openapi.json": "mcp.tools.v1.openapi.json"}
    name = found.get(request.url.path) if request.url.host == "identity.test" else None
    return httpx.Response(200, json=json.loads((IDENTITY / name).read_text())) if name else httpx.Response(404)


def _served(features: str):
    """The surface of a deployment of ours: this service, Identity and the Meeting API."""
    return create_app(GATEWAY_URL, transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})),
                      features_env={"VEXA_FEATURES": features}, **meetings_assembly(answer=_identity)).state.mcp


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key in ("description", "title", "properties", "items", "anyOf", "$defs"):
            yield from _strings(value.get(key))
        if "type" not in value:
            for inner in value.values():
                if isinstance(inner, dict):
                    yield from _strings(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _strings(inner)


def _arguments(schema) -> set:
    if isinstance(schema, dict):
        return set(schema.get("properties") or {}).union(*map(_arguments, schema.values()))
    return set().union(*map(_arguments, schema)) if isinstance(schema, list) else set()


def _missing(texts, mcp, every) -> dict:
    """The words of `texts` that read as a tool and are none that `mcp` serves. `every` is the whole surface:
    a tool that is only switched off is missing too."""
    served = {t.name for t in mcp.tools}
    words = set().union(*(_arguments(t.inputSchema) for t in every.tools)) | NOT_TOOLS
    switched_off = {t.name for t in every.tools} - served
    words -= switched_off
    return {name: bad for name, text in texts.items() if (bad := sorted(set(WORD.findall(text)) - served - words))}


@pytest.mark.parametrize("features", ["all", ""], ids=["features on", "features off"])
def test_what_the_server_says_names_only_tools_it_serves(features):
    mcp = _served(features)
    texts = {"instructions": mcp.server.instructions}
    for name in PROMPTS:
        texts[f"prompt {name}"] = get_prompt_result(name, {}).messages[0].content.text
    for tool in mcp.tools:
        texts[f"tool {tool.name}"] = "\n".join([tool.description or "", *_strings(tool.inputSchema)])
    assert _missing(texts, mcp, _served("all")) == {}


def test_the_plugin_names_only_tools_that_are_served_with_no_feature_on():
    texts = {str(f.relative_to(PLUGIN)): f.read_text() for f in PLUGIN.rglob("*.md")}
    assert "skills/meetings/SKILL.md" in texts
    assert _missing(texts, _served(""), _served("all")) == {}


def test_the_readme_lists_the_served_tools():
    section = (MCP / "README.md").read_text().split("## Built-in tools", 1)[1].split("\n## ", 1)[0]
    served = _served("all")
    assert _missing({"README": section}, served, served) == {}
    assert {t.name for t in served.tools} - set(re.findall(r"`([a-z_]+)`", section)) == set()


def test_a_tool_that_is_gone_is_found():
    mcp = _served("all")
    assert _missing({"text": "Start with whats_waiting, then `list_meetings`."}, mcp, mcp) == {"text": ["whats_waiting"]}


def test_the_first_step_is_a_tool_every_deployment_serves():
    mcp = _served("")
    first = WORD.search(mcp.server.instructions).group()
    assert first == "list_meetings" and first in {t.name for t in mcp.tools}
