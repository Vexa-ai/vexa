"""The one speech client (``vexa_meeting_api.machinery.infra.stt_client``) under the two routes that send with it."""
from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import jsonschema
import pytest

from vexa_meeting_api.machinery.infra import stt_client
from vexa_meeting_api.machinery.infra.stt_client import Backend, SttError
from vexa_meeting_api.outputs.transcribe.adapters import PATIENCE as CALLER_WAITS
from vexa_meeting_api.outputs.transcribe.service import _segments_of
from vexa_meeting_api.outputs.upload.audio import PATIENCE as BACKGROUND_JOB

OK = httpx.Response(200, json={"text": "", "segments": []})


async def asked(patience, *answers):
    """``(what came of it, requests sent, pauses)``; an answer that is a class is raised as a lost connection."""
    sent, slept = [], []

    def handler(request):
        answer = answers[min(len(sent), len(answers) - 1)]
        sent.append(request)
        if isinstance(answer, httpx.Response):
            return answer
        raise answer("lost", request=request)

    async def sleep(seconds):
        slept.append(seconds)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        try:
            got = await stt_client.send(client, Backend("http://stt.test/v1"), b"RIFF", filename="a.wav",
                                        content_type="audio/wav", language=None, patience=patience, sleep=sleep)
        except SttError as e:
            got = e.kind
    return got, len(sent), slept


@pytest.mark.parametrize("first,while_a_caller_waits,in_a_background_job", [
    (httpx.Response(503), "asks again", "asks again"),
    (httpx.Response(429), "asks again", "asks again"),
    (httpx.Response(500), "refused", "asks again"),
    (httpx.ConnectError, "unavailable", "asks again"),
    (httpx.Response(400), "refused", "refused"),
    (httpx.Response(302), "refused", "refused"),
    (httpx.Response(200, json=["not", "an", "object"]), "bad_answer", "bad_answer"),
])
async def test_what_each_route_asks_again(first, while_a_caller_waits, in_a_background_job):
    for patience, expected in ((CALLER_WAITS, while_a_caller_waits), (BACKGROUND_JOB, in_a_background_job)):
        got, sent, _ = await asked(patience, first, OK)
        assert (got, sent) == ((OK.json(), 2) if expected == "asks again" else (expected, 1))


async def test_a_backend_that_stays_busy_is_given_up_within_each_routes_bounds():
    busy = httpx.Response(503, headers={"Retry-After": "120"})
    got, sent, slept = await asked(CALLER_WAITS, busy)
    assert (got, sent, slept) == ("unavailable", 21, [15.0] * 20)
    got, sent, slept = await asked(BACKGROUND_JOB, busy)
    assert got == "unavailable" and set(slept) == {60.0} and sum(slept) <= 600


@pytest.mark.parametrize("retry_after", [None, "soon", "nan", "-5", "Wed, 21 Oct 2026 07:28:00 GMT"])
async def test_without_a_usable_retry_after_the_pauses_grow(retry_after):
    busy = httpx.Response(503, headers={"Retry-After": retry_after} if retry_after else {})
    assert (await asked(BACKGROUND_JOB, *[busy] * 7, OK))[2] == [1, 2, 4, 8, 16, 30, 30]


async def test_a_refused_credential_is_not_logged(capsys):
    await asked(CALLER_WAITS, httpx.Response(401, json={"error": {"message": "wrong key: sk-ab**yz"}}))
    logged = capsys.readouterr().out
    assert "stt_refused" in logged and "sk-ab" not in logged


CONTRACT = next(p for p in Path(__file__).resolve().parents if (p / "shared" / "contracts").is_dir()
                ) / "shared" / "contracts" / "transcription.v1"


async def test_the_form_and_the_answer_are_the_contracts():
    """The bots' contract with the same service (transcription.v1). A recording is sent with the same form
    parts, but no `timestamp_granularities`: a transcript's rows hold no words."""
    answer = json.loads((CONTRACT / "golden" / "Answer.segments.json").read_text())
    fields = json.loads((CONTRACT / "transcription.schema.json").read_text())["$defs"]["Request"]["properties"]["fields"]
    sent = []

    def handler(request):
        sent.append(request)
        return httpx.Response(200, json=answer)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        got = await stt_client.send(client, Backend("http://stt.test", token="t"), b"RIFF", filename="audio.wav",
                                    content_type="audio/wav", language="en", patience=CALLER_WAITS)
    form = {name.decode(): value.decode()
            for name, value in re.findall(rb'form-data; name="(\w+)"\r\n\r\n(.*?)\r\n', sent[0].content)}
    assert set(form) == {"model", "response_format", "language"}
    jsonschema.validate(form, {**fields, "required": ["model", "response_format"]})
    assert b'name="file"; filename="audio.wav"' in sent[0].content

    rows, language = _segments_of(got, None)
    assert language == answer["language"]
    assert [(r["start"], r["end"], r["text"].strip()) for r in rows] == [
        (s["start"], s["end"], s["text"].strip()) for s in answer["segments"]]
