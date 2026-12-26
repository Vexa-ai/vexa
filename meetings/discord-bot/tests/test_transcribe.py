"""The transcription client over a real httpx client with a canned transport."""

import json
import re
from pathlib import Path

import httpx
import pytest

from discord_bot.adapters.transcribe_http import endpoint, transcribe


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def _no_sleep(_s):
    return None


def test_the_endpoint_path_is_added_once():
    assert endpoint("http://stt:8000/") == "http://stt:8000/v1/audio/transcriptions"
    assert endpoint("https://x.test/v1/audio/transcriptions") == "https://x.test/v1/audio/transcriptions"


async def test_it_sends_the_token_the_model_and_the_language():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"text": " hello "})

    text = await transcribe(b"RIFF", url="http://stt:8000", client=_client(handler), token="t0k", language="de", model="m1")
    assert text == "hello"
    assert str(seen[0].url) == "http://stt:8000/v1/audio/transcriptions"
    assert seen[0].headers["authorization"] == "Bearer t0k"
    assert b"m1" in seen[0].content and b"de" in seen[0].content


async def test_a_refused_connection_is_tried_again_and_a_timeout_is_not():
    calls = []

    def flaky(req):
        calls.append(req)
        if len(calls) < 3:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json={"text": "ok"})

    assert await transcribe(b"", url="http://stt", client=_client(flaky), sleep=_no_sleep) == "ok"
    calls.clear()

    def slow(req):
        calls.append(req)
        raise httpx.ReadTimeout("slow")

    assert await transcribe(b"", url="http://stt", client=_client(slow), sleep=_no_sleep, log=lambda m: None) is None
    assert len(calls) == 1


@pytest.mark.parametrize("status, headers, pauses", [
    (429, {"retry-after": "3"}, [3.0]), (429, {}, [2.0]), (503, {"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}, [2.0]),
    (500, {}, [2.0]),
])
async def test_a_busy_service_is_asked_again(status, headers, pauses):
    calls, slept = [], []

    def handler(req):
        calls.append(req)
        return httpx.Response(200, json={"text": "ok"}) if len(calls) > 1 else httpx.Response(status, headers=headers)

    async def sleep(s):
        slept.append(s)

    assert await transcribe(b"", url="http://stt", client=_client(handler), sleep=sleep) == "ok"
    assert slept == pauses


@pytest.mark.parametrize("status, headers, calls_made", [
    (503, {}, 3), (429, {"retry-after": "10"}, 2), (429, {"retry-after": "3600"}, 1), (429, {"retry-after": "nan"}, 3),
    (401, {}, 1), (404, {}, 1),
])
async def test_it_gives_up_before_it_holds_the_next_utterance_long(status, headers, calls_made):
    calls, slept, logs = [], [], []

    def handler(req):
        calls.append(req)
        return httpx.Response(status, headers=headers)

    async def sleep(s):
        slept.append(s)

    assert await transcribe(b"", url="http://stt", client=_client(handler), sleep=sleep, log=logs.append) is None
    assert len(calls) == calls_made and sum(slept) <= 15 and f"HTTP {status}" in logs[-1]


@pytest.mark.parametrize("addresses", [["10.0.0.5"], ["169.254.169.254"], ["127.0.0.1"], ["::ffff:10.0.0.5"],
                                       ["64:ff9b::a00:5"], ["64:ff9b:1::a00:5"], ["2002:a00:5::1"],
                                       ["93.184.216.34", "10.0.0.5"], []])
async def test_a_customers_endpoint_inside_the_network_is_never_called(addresses):
    async def resolve(host, port):
        return addresses

    def handler(req):
        raise AssertionError("must not be called")

    logs = []
    assert await transcribe(b"", url="https://stt.example", client=_client(handler), public_only=True,
                            resolve=resolve, log=logs.append) is None
    assert "public address" in logs[0]


async def test_a_customers_public_endpoint_is_called_at_the_checked_address():
    seen = []

    async def resolve(host, port):
        assert (host, port) == ("stt.example", 443)
        return ["93.184.216.34"]

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"text": "ok"})

    assert await transcribe(b"", url="https://stt.example", client=_client(handler), public_only=True, resolve=resolve) == "ok"
    assert seen[0].url.host == "93.184.216.34"
    assert seen[0].headers["host"] == "stt.example"
    assert seen[0].extensions["sni_hostname"] == "stt.example"


CONTRACT = Path(__file__).resolve().parents[2] / "shared" / "contracts" / "transcription.v1"


@pytest.mark.parametrize("name", ["segments", "text-only", "empty"])
async def test_it_sends_the_contracts_form_and_reads_its_answers(name):
    answer = json.loads((CONTRACT / "golden" / f"Answer.{name}.json").read_text())
    known = json.loads((CONTRACT / "transcription.schema.json").read_text())["$defs"]["Request"]["properties"]["fields"]
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json=answer)

    assert await transcribe(b"RIFF", url="http://stt", client=_client(handler), language="en") == answer["text"]
    parts = {n.decode() for n in re.findall(rb'form-data; name="(\w+)"', seen[0].content)}
    assert parts == {"file", "model", "language"} and parts - {"file"} <= set(known["properties"])


async def test_a_busy_service_costs_the_utterance_and_not_the_bot():
    busy = json.loads((CONTRACT / "golden" / "Error.busy.json").read_text())
    client = _client(lambda _req: httpx.Response(busy["status"], json=busy["body"]))
    assert await transcribe(b"RIFF", url="http://stt", client=client, log=lambda m: None) is None
