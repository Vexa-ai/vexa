"""The broker's side of inference.v1 (brain/shared/contracts/inference.v1), held to the contract's own examples: every accepted request is
answered, every refused one is refused as its example says, and all that is answered fits the schema. No core, no model."""
from __future__ import annotations

import base64
import inspect
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jsonschema import Draft202012Validator

from vexa_broker.connections import grants
from vexa_broker.calls import model as inference
from vexa_broker.connect import own_key as ok
from test_own_keys import KEY, model_setup, service, world  # noqa: F401  (fixtures)

CONTRACT = Path(__file__).resolve().parents[2] / "brain" / "shared" / "contracts" / "broker"
SCHEMA = json.loads((CONTRACT / "inference.schema.json").read_text())
GOLDEN = {p.stem: json.loads(p.read_text()) for p in sorted((CONTRACT / "golden" / "model").glob("*.json"))}


def named(verdict, part):
    return [pytest.param(g, id=n) for n, g in GOLDEN.items() if g["verdict"] == verdict and g["schema"].endswith("/" + part)]


def fits(part, value):
    errors = list(Draft202012Validator({**SCHEMA, "$ref": "#/$defs/" + part}).iter_errors(value))
    assert not errors, errors[0].message


def events(request):
    """what a model service streams back: text, or one call of the last tool it was offered"""
    tools = json.loads(request.content).get("tools")
    block = {"type": "tool_use", "id": "call_1", "name": tools[-1]["name"], "input": {}, "caller": {"type": "direct"}} if tools else {"type": "text", "text": ""}
    delta = {"type": "input_json_delta", "partial_json": "{}"} if tools else {"type": "text_delta", "text": "Hello"}
    return [
        {"type": "message_start", "message": {"usage": {"input_tokens": 10}}},
        {"type": "content_block_start", "index": 0, "content_block": block},
        {"type": "content_block_delta", "index": 0, "delta": delta},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use" if tools else "end_turn"}, "usage": {"output_tokens": 5}},
        {"type": "message_stop"}]


def answered(request):
    asked = json.loads(request.content)
    if asked.get("stream"):
        raw = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events(request))
    else:
        content, usage = [{"type": "text", "text": "Hello"}], {"input_tokens": 10, "output_tokens": 5}
        if asked.get("tools"):
            url = "https://example.org/news"
            usage["server_tool_use"] = {"web_search_requests": 1}
            content = [{"type": "server_tool_use", "id": "s1", "name": "web_search"},
                       {"type": "web_search_tool_result", "tool_use_id": "s1", "content": [{"type": "web_search_result", "url": url}]},
                       {"type": "text", "text": "News.", "citations": [{"type": "web_search_result_location", "url": url}]}]
        raw = json.dumps({"content": content, "usage": usage, "stop_reason": "end_turn"}).encode()
    return httpx.Response(200, stream=httpx.ByteStream(raw))


@pytest.fixture
def ask(world, service):  # noqa: F811
    """send one example, with only what is this run's own put in: the record, the times and the consent's revision"""
    rid, made = model_setup(world, {"unit": 1000, "month": 1000}, "chat_both_tools", for_all=True)
    revision = world.view(rid).json()["saved"]["consent_revision"]
    core = Ed25519PrivateKey.generate()
    world.door_.pub = core.public_key()
    service.answer = answered
    service.seen.clear()

    def send(value):
        value = json.loads(json.dumps(value))
        value.update(record=rid, sent_at=datetime.now(timezone.utc).isoformat())
        if value["args"]:
            value["args"]["created"] = made["created"]
        if "consent_revision" in value["args"]:
            value["args"]["consent_revision"] = revision
        raw = json.dumps(value).encode()
        signature = base64.urlsafe_b64encode(core.sign(raw)).decode().rstrip("=")
        return world.http.post("/own", content=raw, headers={"brain-signature": "ed25519=" + signature})
    return send


def said(response):
    """a JSON answer, or the lines of a stream, as the contract writes them down; never the key"""
    assert KEY not in response.text
    if response.headers["content-type"].startswith("application/x-ndjson"):
        *drafts, last = [json.loads(line) for line in response.iter_lines()]
        fits("stream", {"drafts": drafts, "last": last})
        return last
    fits("response", {"http": response.status_code, "body": response.json()})
    return response.json()


@pytest.mark.parametrize("golden", named("accept", "request"))
def test_an_accepted_request_is_answered(ask, service, golden):  # noqa: F811
    args = golden["value"]["args"]
    response = ask(golden["value"])
    answer = said(response)
    assert answer["status"] == "ok", answer
    assert response.headers["content-type"].startswith("application/x-ndjson") == ("stream" in args)
    if golden["value"]["call"] == "spent":
        assert not service.seen and answer["answer"] == {"provider": answer["answer"]["provider"], "today": 0, "month": 0, "full_until": None}
    elif "messages" in args:
        assert len(service.seen) == 1 and answer["answer"]["usage"]["model"] == args["model"]["name"]
    else:
        assert not service.seen and answer["answer"] == {"ready": True, "model": args["model"]["name"]}


@pytest.mark.parametrize("golden", named("refuse", "request"))
def test_a_refused_request_reaches_no_model(ask, service, golden):  # noqa: F811
    response = ask(golden["value"])
    answer = said(response)
    if "http" in golden["answered"]:
        assert response.status_code == golden["answered"]["http"]
    else:
        assert answer == {"status": "failed" if response.status_code == 200 else "refused", **golden["answered"]}
    assert not service.seen


@pytest.mark.parametrize("golden", named("accept", "response"))
def test_a_refusal_is_said_as_the_contract_says(golden):
    code, body = golden["value"]["http"], golden["value"]["body"]
    if "reason" not in body:
        return                                       # an answer: made by the broker itself in the tests above

    def fail():
        raise grants.Refused(body["reason"], body.get("needs")) if body["status"] == "refused" else grants.Failed(body["reason"], body["retry_after"])
    response = ok._answered(fail)
    assert (response.status_code, json.loads(response.body)) == (code, body)


def test_a_body_over_the_doors_size(ask):
    golden = GOLDEN["accept-03-one-turn-of-live-notes"]["value"]
    response = ask({**golden, "args": {**golden["args"], "messages": [{"role": "user", "content": "x" * ok.MAX_BODY}]}})
    said(response)
    assert response.status_code == 413


def test_a_broken_stream_ends_with_a_reason(ask, service):  # noqa: F811
    service.answer = lambda request: httpx.Response(200, stream=httpx.ByteStream(b'data: {"type": "surprise"}\n\n'))
    assert said(ask(GOLDEN["accept-05-a-chat-reply-streamed"]["value"])) == {"status": "failed", "reason": "bad_model_response"}


def test_every_reason_of_a_model_call_is_in_the_contract():
    keys = ok.OwnKeys     # what a model call passes of the module that keeps the keys
    source = "".join(inspect.getsource(part) for part in (
        inference, keys._kept, keys._take, keys._check_tool_consent, keys._tool_stream, keys._for_all, keys.call))
    refused, failed = (set(re.findall(name + r'\("(\w+)"', source)) for name in ("Refused", "Failed"))
    reasons = SCHEMA["$defs"]
    assert refused - {"not_found"} <= set(reasons["refused_reason"]["enum"])     # not_found has a status of its own, 404
    assert failed <= set(reasons["failed_reason"]["enum"])


def test_the_contract_names_no_one_who_serves_a_model():
    text = " ".join(p.read_text() for p in CONTRACT.rglob("*") if p.is_file()).lower()
    assert httpx.URL(inference.URL).host.split(".")[-2] not in text


FIRST_ROUND = GOLDEN["accept-07-the-first-round-with-tools"]["value"]


@pytest.mark.parametrize("extra, passes", [
    ({"caller": {"type": "direct"}}, True), ({}, True),
    ({"caller": {"type": "code_execution_20260120", "tool_id": "srvtoolu_1"}}, False), ({"caller": None}, False), ({"other": 1}, False)])
def test_who_made_a_streamed_call(ask, service, extra, passes):  # noqa: F811
    """a call the model makes itself passes, with no word of who made it; any other caller or field ends the turn"""
    def answer(request):
        stream = events(request)
        stream[1]["content_block"].pop("caller")
        stream[1]["content_block"].update(extra)
        return httpx.Response(200, stream=httpx.ByteStream(b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in stream)))
    service.answer = answer
    last = said(ask(FIRST_ROUND))
    if passes:
        call, = last["answer"]["content"]
        assert set(call) == {"type", "id", "name", "input"}
    else:
        assert last == {"status": "failed", "reason": "bad_model_response"}
