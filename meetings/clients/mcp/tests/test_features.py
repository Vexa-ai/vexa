"""VEXA_FEATURES at the edge: a release install (empty) lists no tool of an unproven feature.

``browser_bots`` off ⇒ browser_session_open, bot_accounts_list and bot_account_verify are not registered.
``all`` (or the feature's name) serves them as before. Every service carries a
copy of the parse; the cases below are its rules.
"""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from vexa_mcp import create_app
from vexa_mcp import features

from conftest import GATEWAY_URL, meetings_assembly


def _tools(raw):
    env = {} if raw is None else {"VEXA_FEATURES": raw}
    app = create_app(GATEWAY_URL, transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})),
                     features_env=env, **meetings_assembly())
    return app, {t.name for t in app.state.mcp.tools}


@pytest.mark.parametrize("raw,name,on", [
    (None, "calls", False), ("", "browser_bots", False), ("all", "calls", True), ("calls", "calls", True),
    ("calls", "browser_bots", False), ("browser_bots, calls", "browser_bots", True),
    ("all,-calls", "calls", False), ("all,-calls", "browser_bots", True), ("-calls,all", "calls", True),
])
def test_the_parse(raw, name, on):
    assert features.switched_on(name, {} if raw is None else {"VEXA_FEATURES": raw}) is on


@pytest.mark.parametrize("raw", [None, "", "calls"])
def test_off_the_bot_account_tools_are_not_listed_or_served(raw):
    app, names = _tools(raw)
    assert not names & features.BOT_ACCOUNT_TOOLS
    assert "request_meeting_bot" in names
    assert "Signed-in bots:" not in app.state.mcp.server.instructions
    assert TestClient(app).get("/bot-accounts", headers={"Authorization": "Bearer k"}).status_code in (404, 405)


@pytest.mark.parametrize("raw", ["all", "browser_bots"])
def test_on_the_bot_account_tools_are_listed(raw):
    app, names = _tools(raw)
    assert features.BOT_ACCOUNT_TOOLS <= names
    assert "Signed-in bots:" in app.state.mcp.server.instructions
