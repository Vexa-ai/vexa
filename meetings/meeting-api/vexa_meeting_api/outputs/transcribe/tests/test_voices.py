"""Voices in a recording from one microphone: labels on its lines, the «no», and what is never kept."""
from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcribe import TranscribeFault
from vexa_meeting_api.outputs.transcribe.voices import (
    CONSENT, HttpSeparator, make_labels, refuse_voices, rename_voice, voice_of,
)
from vexa_meeting_api.outputs.transcribe.voices_router import build_voices_router, switched_on
from vexa_meeting_api.outputs.transcripts import transcription_run
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

LINES = [
    {"segment_id": "a", "start": 0.0, "end": 4.0, "text": "hello there", "speaker": "Phone", "source": "audio"},
    {"segment_id": "b", "start": 4.0, "end": 8.0, "text": "hi, how are you", "speaker": "Phone", "source": "audio"},
    {"segment_id": "c", "start": 8.0, "end": 10.0, "text": "both at once", "speaker": "Phone", "source": "audio"},
    {"segment_id": "d", "start": 20.0, "end": 22.0, "text": "silence here", "speaker": "Phone", "source": "audio"},
    {"segment_id": "chat:1", "start": 1.0, "end": 1.0, "text": "a link", "source": "chat"},
]
#: Times that only the separator's answer holds; they must not be stored or logged.
PIECES = [{"start": 0.1173, "end": 4.1337, "voice": 1}, {"start": 4.1771, "end": 9.9713, "voice": 2},
          {"start": 8.0317, "end": 9.9131, "voice": 1}]


class Separator:
    def __init__(self, answer=PIECES, gate=None):
        self.answer, self.calls, self.gate = answer, 0, gate

    async def pieces(self, master):
        self.calls += 1
        if self.gate is not None:
            await self.gate()
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


async def one_master(meeting_id):
    yield 0.0, None, b"RIFF"


async def no_master(meeting_id):
    raise TranscribeFault("no_recording", "none")
    yield  # pragma: no cover


def seeded(**kw):
    store = InMemoryTranscriptStore()
    kw.setdefault("status", "completed")
    return store, store.seed_meeting(user_id=7, platform="voice_note", native_meeting_id="n1",
                                     segments=[dict(l) for l in LINES], **kw)


def speakers(store, mid):
    return {sid: s.get("speaker") for sid, s in store._meetings[mid]["segments"].items()}


def texts(store, mid):
    return {sid: (s["text"], s["start"], s["end"]) for sid, s in store._meetings[mid]["segments"].items()}


async def label(store, mid, separator=None, every_master=one_master, confirm=CONSENT["id"], user_id=7):
    return await make_labels(store=store, separator=separator or Separator(), every_master=every_master,
                             user_id=user_id, meeting_id=mid, confirm=confirm)


async def kind_of(coro):
    with pytest.raises(TranscribeFault) as e:
        await coro
    return e.value.kind


def test_a_line_takes_the_voice_heard_most_and_two_at_once_is_marked():
    spans = [(0.0, 4.0, 1), (4.0, 10.0, 2), (8.0, 10.0, 1)]
    assert voice_of(0, 4, spans) == "Voice 1"
    assert voice_of(4, 8, spans) == "Voice 2"
    assert voice_of(8, 10, spans) == "Voice 1 and Voice 2"
    assert voice_of(20, 22, spans) is None


async def test_lines_are_labelled_and_words_and_times_stay():
    store, mid = seeded()
    before = texts(store, mid)
    result = await label(store, mid)
    assert (result["voices"], result["lines_labelled"], result["two_at_once"]) == (2, 3, 1)
    assert speakers(store, mid) == {"a": "Voice 1", "b": "Voice 2", "c": "Voice 1 and Voice 2", "d": "Phone",
                                    "chat:1": None}
    assert texts(store, mid) == before
    assert "Beta" in result["beta"]


async def test_without_the_confirmation_nothing_is_asked_or_labelled():
    store, mid = seeded()
    sep = Separator()
    assert await kind_of(label(store, mid, sep, confirm=None)) == "consent_required"
    assert await kind_of(label(store, mid, sep, confirm="yes")) == "consent_required"
    assert sep.calls == 0 and set(speakers(store, mid).values()) == {"Phone", None}
    assert "Illinois, Texas or Colorado" in CONSENT["text"]


async def test_nothing_of_the_separator_is_kept_logged_or_answered(caplog):
    caplog.set_level(logging.DEBUG)
    store, mid = seeded()
    result = await label(store, mid)
    kept = json.dumps(store._meetings[mid], default=str) + json.dumps(result)
    for p in PIECES:
        for t in (p["start"], p["end"]):
            assert str(t) not in kept
            assert all(str(t) not in r.getMessage() for r in caplog.records)
    assert set(store._meetings[mid]["data"]["voices"]) == {
        "state", "consent", "labels", "before", "voices", "two_at_once"}


async def test_one_no_removes_the_labels_at_once_and_none_come_again():
    store, mid = seeded()
    await label(store, mid)
    await rename_voice(store=store, user_id=7, meeting_id=mid, voice=1, name="Anna")
    done = await refuse_voices(store=store, user_id=7, meeting_id=mid)
    assert done["lines_restored"] == 3
    assert set(speakers(store, mid).values()) == {"Phone", None}
    sep = Separator()
    assert await kind_of(label(store, mid, sep)) == "refused"
    assert sep.calls == 0


async def test_a_no_during_a_run_wins_and_the_run_writes_nothing():
    store, mid = seeded()

    async def meanwhile():
        await refuse_voices(store=store, user_id=7, meeting_id=mid)

    assert await kind_of(label(store, mid, Separator(gate=meanwhile))) == "not_found"
    assert set(speakers(store, mid).values()) == {"Phone", None}
    assert store._meetings[mid]["data"]["voices"]["state"] == "refused"


async def test_a_no_comes_only_from_the_owner():
    store, mid = seeded()
    await label(store, mid)
    assert await kind_of(refuse_voices(store=store, user_id=8, meeting_id=mid)) == "not_found"
    assert speakers(store, mid)["a"] == "Voice 1"


async def test_a_recording_deleted_or_not_kept_gives_no_labels():
    store, mid = seeded()
    assert await kind_of(label(store, mid, every_master=no_master)) == "not_kept"
    assert set(speakers(store, mid).values()) == {"Phone", None}


async def test_an_erased_meeting_gives_no_labels():
    store, mid = seeded()
    store._meetings[mid]["data"]["artifact_deletion"] = {"state": "running"}
    sep = Separator()
    assert await kind_of(label(store, mid, sep)) == "not_found"
    assert sep.calls == 0


@pytest.mark.parametrize("failure", [TranscribeFault("voices_failed", "x"), RuntimeError("crash")])
async def test_a_failed_separator_leaves_the_text_as_it_is_and_says_so(failure):
    store, mid = seeded()
    before = (texts(store, mid), speakers(store, mid))
    with pytest.raises(BaseException):
        await label(store, mid, Separator(failure))
    assert (texts(store, mid), speakers(store, mid)) == before
    run = store._meetings[mid]["data"][transcription_run.FIELD]
    assert run["state"] == "failed"


async def test_a_name_is_for_this_meeting_and_can_be_taken_back():
    store, mid = seeded()
    await label(store, mid)
    await rename_voice(store=store, user_id=7, meeting_id=mid, voice=2, name="Ben")
    assert speakers(store, mid)["b"] == "Ben" and speakers(store, mid)["c"] == "Voice 1 and Voice 2"
    await rename_voice(store=store, user_id=7, meeting_id=mid, voice=2, name=None)
    assert speakers(store, mid)["b"] == "Voice 2"
    assert await kind_of(rename_voice(store=store, user_id=7, meeting_id=mid, voice=2, name="a\nb")) == "bad_name"


async def test_a_meeting_still_running_is_not_labelled():
    store, mid = seeded(status="active")
    assert await kind_of(label(store, mid)) == "not_completed"


def test_the_feature_is_on_only_by_its_own_name():
    assert not switched_on({})
    assert not switched_on({"VEXA_FEATURES": "all"})
    assert switched_on({"VEXA_FEATURES": "all,room_voices"})
    assert not switched_on({"VEXA_FEATURES": "room_voices,-room_voices"})


def client(store, monkeypatch, on=True):
    monkeypatch.setenv("VEXA_FEATURES", "room_voices" if on else "all")

    async def separator_for(user_id):
        return Separator()

    app = FastAPI()
    app.include_router(build_voices_router(store, separator_for, one_master))
    return TestClient(app, headers={"X-User-Id": "7"})


def test_routes_off_refuse_but_a_no_is_always_taken(monkeypatch):
    store, mid = seeded()
    c = client(store, monkeypatch, on=False)
    assert c.post(f"/meetings/{mid}/voices", json={"confirm": CONSENT["id"]}).status_code == 403
    assert c.delete(f"/meetings/{mid}/voices").status_code == 200


def test_routes_on(monkeypatch):
    store, mid = seeded()
    c = client(store, monkeypatch)
    r = c.post(f"/meetings/{mid}/voices", json={})
    assert r.status_code == 428 and r.json()["detail"]["consent"]["id"] == CONSENT["id"]
    r = c.post(f"/meetings/{mid}/voices", json={"confirm": CONSENT["id"]})
    assert r.status_code == 200 and r.json()["lines_labelled"] == 3
    assert c.put(f"/meetings/{mid}/voices/1", json={"name": "Anna"}).json()["lines_changed"] == 1
    assert c.delete(f"/meetings/{mid}/voices").json()["lines_restored"] == 3
    assert c.post(f"/meetings/{mid}/voices", json={"confirm": CONSENT["id"]}).status_code == 409


async def test_the_http_separator_reads_times_and_numbers_and_fails_typed():
    async def decode(master, target):
        target.write_bytes(b"\0\0" * 1600)

    def answering(status, body):
        return httpx.MockTransport(lambda req: httpx.Response(status, json=body))

    ok = HttpSeparator("http://stt:8000/v1/audio/transcriptions", transport=answering(200, {"pieces": PIECES}),
                       decode=decode)
    assert ok._endpoint() == "http://stt:8000/v1/audio/voices"
    assert await ok.pieces(b"RIFF") == PIECES
    for transport in (answering(404, {"detail": "voices_off"}), answering(200, {"no": 1})):
        assert await kind_of(HttpSeparator("http://stt:8000", transport=transport, decode=decode).pieces(b"x")) \
            == "voices_failed"
