"""The MCP tool call waits longer than the gateway's forward (Vexa-ai/vexa#1783).

When the two were equal (30 s each) the MCP client gave up a few milliseconds before the gateway
answered, so a slow service surfaced as this client's own anonymous timeout instead of the
gateway's answer naming the hop that was slow. The outer hop must outlast the inner one.
"""
from vexa_mcp import register

GATEWAY_FORWARD_TIMEOUT_S = 30.0  # vexa_gateway.forward.http.FORWARD_BUDGET_S


def test_the_tool_call_outlasts_the_gateway_forward():
    assert register.TOOL_TIMEOUT_S >= GATEWAY_FORWARD_TIMEOUT_S + 5


def test_a_built_in_tool_waits_as_long_as_an_assembled_one(client, gateway, auth):
    """A built-in tool such as request_meeting_bot reaches the gateway through Gateway.request."""
    gateway.routes[("POST", "/bots")] = (200, {"id": 1})
    client.post("/request-meeting-bot", headers=auth,
                json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
    hop = [q for q in gateway.requests if q.url.path == "/bots"][-1]
    assert hop.extensions["timeout"]["read"] == register.TOOL_TIMEOUT_S
