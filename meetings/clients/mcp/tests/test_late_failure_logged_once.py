"""A pending domain that answers but cannot be served is logged once, not on every refresh round.

The refresher keeps asking it every round. A new failure, the same one after the domain went
silent, and the same one an hour later are logged again."""
from __future__ import annotations

import logging

import httpx

from vexa_mcp.late import REPEAT_FAILURE_SECONDS, LateDomains

MANIFEST = {"tools": []}


class _Errors(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.messages: list = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def _late(state: dict) -> LateDomains:
    state.setdefault("asked", 0)

    def answer(request: httpx.Request) -> httpx.Response:
        state["asked"] += 1
        if state["flows"] == "down":
            raise httpx.ConnectError("connection refused")
        if request.url.path == "/.well-known/mcp-tools.json":
            return httpx.Response(200, json=MANIFEST)
        return httpx.Response(404)            # a manifest with no OpenAPI beside it

    def client() -> httpx.Client:
        if state["flows"].startswith("raise:"):
            raise RuntimeError(state["flows"][len("raise:"):])
        return httpx.Client(transport=httpx.MockTransport(answer))

    late = LateDomains(None, None, pending={"flows": "http://flows.test"}, bases={}, env={},
                       client=client, transport=None, gateway_url="http://gateway.test")
    late._clock = lambda: state.get("now", 0.0)
    return late


def _errors_while(fn) -> list:
    handler = _Errors()
    log = logging.getLogger("vexa_mcp.late")
    log.addHandler(handler)
    try:
        fn()
    finally:
        log.removeHandler(handler)
    return handler.messages


def test_the_same_failure_is_logged_once_and_still_retried():
    state = {"flows": "no-openapi"}
    late = _late(state)
    errors = _errors_while(lambda: [late.poll_once() for _ in range(3)])
    assert len(errors) == 1, errors
    assert "flows" in errors[0]
    assert state["asked"] == 6                # manifest and OpenAPI, asked on each of 3 rounds
    assert late.pending == {"flows": "http://flows.test"}


def test_a_changed_failure_is_logged_again():
    state = {"flows": "no-openapi"}
    late = _late(state)

    def rounds() -> None:
        late.poll_once()
        late.poll_once()
        state["flows"] = "down"               # silent: not an error, and it clears what was logged
        late.poll_once()
        state["flows"] = "no-openapi"
        late.poll_once()
        late.poll_once()

    errors = _errors_while(rounds)
    assert len(errors) == 2, errors


def test_an_unexpected_failure_is_logged_again_when_its_text_changes():
    state = {"flows": "raise:one"}
    late = _late(state)

    def rounds() -> None:
        late.poll_once()
        late.poll_once()
        state["flows"] = "raise:two"
        late.poll_once()

    errors = _errors_while(rounds)
    assert len(errors) == 2, errors
    assert all("RuntimeError" in e and "one" not in e and "two" not in e for e in errors), errors


def test_the_same_failure_is_logged_again_after_an_hour():
    state = {"flows": "no-openapi", "now": 0.0}
    late = _late(state)

    def rounds() -> None:
        late.poll_once()
        state["now"] = REPEAT_FAILURE_SECONDS - 1
        late.poll_once()
        state["now"] = REPEAT_FAILURE_SECONDS
        late.poll_once()

    errors = _errors_while(rounds)
    assert len(errors) == 2, errors
