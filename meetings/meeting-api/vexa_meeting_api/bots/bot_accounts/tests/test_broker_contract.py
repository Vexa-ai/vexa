"""The broker client against credential-broker.v1: what it sends, and what it makes of the answers.

The broker's own tests accept the same request goldens and answer in the same response shapes
(`meetings/credential-broker/tests/test_contract_conformance.py`), so a field renamed on either side fails
one of the two.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx

from vexa_meeting_api.bots.bot_accounts import HttpBrokerClient, broker_assertion

KEY = b"a-key-for-these-tests-0123456789abcdef"
GOLDEN = next(p for p in Path(__file__).resolve().parents if (p / "shared" / "contracts").is_dir()
              ) / "shared" / "contracts" / "credential-broker.v1" / "golden"


def _golden(name):
    return json.loads((GOLDEN / f"{name}.json").read_text())


def _broker(answer):
    """The real client, and the requests it made, each with a body its assertion covers."""
    sent = []

    def respond(request):
        encoded = request.headers[broker_assertion.HEADER].partition(".")[0]
        claims = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        assert claims["path"] == request.url.path and claims["role"] == "bots"
        assert claims["body"] == broker_assertion.body_digest(request.content)
        sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json=answer)

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    return HttpBrokerClient("http://credential-broker:8100", KEY, client=client), sent


def _files(body):
    return [(f["path"], base64.b64decode(f["data"])) for f in body["files"]]


async def test_list():
    request, answer = _golden("BotAccountRequest.list"), _golden("BotAccountResponse.list")
    broker, sent = _broker(answer)
    assert await broker.list(request["owners"], actor="user:42") == answer["accounts"]
    assert sent == [(_golden("SignedAssertionVector.bots-list")["claims"]["path"], request)]


async def test_get():
    answer = _golden("BotAccountResponse.get")
    broker, _ = _broker(answer)
    account, files = await broker.get(answer["accounts"][0]["id"], actor="meeting-api")
    assert account == answer["accounts"][0] and files == _files(answer)


async def test_put_after_a_sign_in_and_as_a_write_back():
    for name in ("BotAccountRequest.put", "BotAccountRequest.writeback"):
        request, answer = _golden(name), _golden("BotAccountResponse.get")
        broker, sent = _broker(answer)
        stored = await broker.put(request["id"], account=request["account"], files=_files(request),
                                  actor="meeting-api", if_verified_at=request.get("if_verified_at"))
        assert stored == answer["accounts"][0]
        assert sent[0][1] == request


async def test_set_the_default_of_a_platform():
    request = _golden("DefaultCredentialRequest.set")
    broker, sent = _broker({"defaults": {request["provider"]: request["id"]}})
    assert await broker.set_default(request["owner"], request["provider"], request["id"],
                                    actor=request["owner"]) == {request["provider"]: request["id"]}
    assert sent == [("/api/internal/default-credential", request)]
