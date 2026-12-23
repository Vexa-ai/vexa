"""A catch-all tail is a path UNDER the prefix it matched, and nothing else.

A forwarded domain's `/account/{path:path}` goes to its service's `/api/<path>` and `/mcp/{path:path}` to the MCP's
`/mcp/<path>`. Starlette hands the tail over percent-DECODED, and httpx resolves a dot segment
against the downstream base, so a tail carrying `..` would leave the prefix on the downstream hop.
The edge refuses a `.`/`..` segment — written plainly or encoded — and an encoded slash or
backslash with 400, before authentication and before any forward, and re-encodes every other
segment so it stays data.

TestClient (httpx) normalises dot segments out of a URL before it sends one, which is exactly the
behaviour under test on the far side; these requests are therefore driven into the ASGI app with
the raw target a real server would hand it.
"""
from urllib.parse import unquote

import httpx
import pytest

from vexa_gateway import create_app
from conftest import forwarding  # noqa: F401 (a fixture)
from conftest import VALID_KEY, FakeAuthorizer, FakeDownstream, FakeRedis


@pytest.fixture
def edge(forwarding):
    downstream = FakeDownstream()
    return forwarding(downstream), downstream


async def _send(app, method: str, raw_target: str) -> int:
    """One request, as uvicorn would deliver it: `path` is the decoded target, dot segments and
    all; `raw_path` is the bytes on the wire."""
    raw = raw_target.encode("latin-1")
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "root_path": "", "query_string": b"",
        "path": unquote(raw_target), "raw_path": raw,
        "headers": [(b"host", b"testserver"), (b"x-api-key", VALID_KEY.encode()),
                    (b"content-type", b"application/json")],
        "client": ("127.0.0.1", 50000), "server": ("testserver", 80),
    }
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


REFUSED = [
    "/account/../invocations",
    "/account/%2E%2E/invocations",
    "/account/%2e%2e/events",
    "/account/.%2E/invocations",
    "/account/workspace/../../invocations",
    "/account/workspace/./tree",
    "/account/./sessions",
    "/account/..",
    "/account/workspace%2F..%2F..%2Finvocations",
    "/account/workspace%2ftree",
    "/account/workspace%5C..%5Cinvocations",
]


@pytest.mark.parametrize("target", REFUSED)
@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE"])
async def test_a_dot_segment_or_encoded_separator_in_a_forwarded_tail_is_400_before_any_forward(
        edge, method, target):
    app, downstream = edge
    assert await _send(app, method, target) == 400
    assert downstream.last is None


@pytest.mark.parametrize("target", [
    "/mcp/../tools/report_issue",
    "/mcp/%2E%2E/tools/report_issue",
    "/mcp/x%2F..%2F..%2Ftools",
])
@pytest.mark.parametrize("method", ["GET", "POST"])
async def test_the_mcp_tail_is_held_to_the_same_rule(edge, method, target):
    app, downstream = edge
    assert await _send(app, method, target) == 400
    assert downstream.last is None


async def test_a_double_encoded_dot_segment_stays_data_under_the_prefix(edge):
    """`%252E%252E` decodes ONCE at the edge to the text `%2E%2E`; it is re-encoded and arrives
    downstream as that text, not as a segment httpx would resolve."""
    app, downstream = edge
    assert await _send(app, "POST", "/account/%252E%252E/invocations") == 200
    url = downstream.last["url"]
    assert url == "http://account-api/api/%252E%252E/invocations"
    assert httpx.URL(url).raw_path == b"/api/%252E%252E/invocations"


async def test_ordinary_tails_forward_unchanged_and_odd_characters_stay_in_their_segment(edge):
    app, downstream = edge
    assert await _send(app, "GET", "/account/workspace/tree") == 200
    assert downstream.last["url"] == "http://account-api/api/workspace/tree"
    assert await _send(app, "GET", "/account/sessions/meet-12/history") == 200
    assert downstream.last["url"] == "http://account-api/api/sessions/meet-12/history"
    assert await _send(app, "GET", "/account/flows/name@1.md") == 200
    assert httpx.URL(downstream.last["url"]).path == "/api/flows/name@1.md"
    assert await _send(app, "GET", "/account/workspace/a%3Fb%23c") == 200
    assert httpx.URL(downstream.last["url"]).path == "/api/workspace/a?b#c"
    assert httpx.URL(downstream.last["url"]).query == b""
