"""Voices in a voice note: labels on its lines, the «no», and what is never kept or shown."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.meeting.record.projection import SENSITIVE_OMIT_KEYS
from vexa_meeting_api.outputs.transcribe import TranscribeFault
from vexa_meeting_api.outputs.transcribe import voices as voices_mod
from vexa_meeting_api.outputs.transcribe.voices import (
    IN_PERSON, HttpSeparator, IdentitySwitch, after_note_ends, make_labels, refuse_voices, rename_voice, voice_of,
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
#: Times that only the separator's answer holds; they must not be stored, logged or answered.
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


async def on(user_id):
    return True


async def off(user_id):
    return False


def seeded(platform="voice_note", **kw):
    store = InMemoryTranscriptStore()
    kw.setdefault("status", "completed")
    kw.setdefault("start_time", datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
    if platform == "voice_note":
        kw.setdefault("data", {"voice_note": {"max_duration_sec": 1800, "in_person": IN_PERSON}})
    mid = store.seed_meeting(user_id=7, platform=platform, native_meeting_id="vn-1",
                             segments=[dict(l) for l in LINES], **kw)
    return store, mid


def speakers(store, mid):
    return {sid: s.get("speaker") for sid, s in store._meetings[mid]["segments"].items()}


def texts(store, mid):
    return {sid: (s["text"], s["start"], s["end"]) for sid, s in store._meetings[mid]["segments"].items()}


async def label(store, mid, separator=None, every_master=one_master, switch=on, user_id=7, now=None):
    return await make_labels(store=store, separator=separator or Separator(), every_master=every_master,
                             switch=switch, user_id=user_id, meeting_id=mid, now=now)


async def kind_of(coro):
    with pytest.raises(TranscribeFault) as e:
        await coro
    return e.value.kind


def shown(store, mid):
    return store._meetings[mid]["data"].get("voices")


def test_a_line_takes_the_voice_heard_most_and_two_at_once_is_marked():
    spans = [(0.0, 4.0, 1), (4.0, 10.0, 2), (8.0, 10.0, 1)]
    assert [voice_of(0, 4, spans), voice_of(4, 8, spans), voice_of(8, 10, spans), voice_of(20, 22, spans)] == \
        ["1", "2", "1+2", None]
    # turns one after the other in a line are not two at once: the line goes to the voice heard longest
    assert voice_of(0, 4, [(0.0, 1.5, 1), (1.5, 4.0, 2)]) == "2"
    assert voice_of(0, 4, [(0.0, 0.5, 1)]) is None


async def test_lines_are_labelled_and_words_and_times_stay():
    store, mid = seeded()
    before = texts(store, mid)
    result = await label(store, mid)
    assert (result["voices"], result["lines_labelled"], result["two_at_once"]) == (2, 3, 1)
    assert speakers(store, mid) == {"a": "Voice 1", "b": "Voice 2", "c": "Voice 1 and Voice 2", "d": "Phone",
                                    "chat:1": None}
    assert texts(store, mid) == before
    assert shown(store, mid) == {"state": "done", "names": {}, "voices": 2}
    assert result["beta"] is True


async def test_the_lines_read_carry_the_voice_and_where_the_name_came_from():
    store, mid = seeded()
    await label(store, mid)
    await rename_voice(store=store, user_id=7, meeting_id=mid, voice="2", name="Ben")
    segs = {s["segment_id"]: s for s in (await store.get_transcript_by_id(7, mid))["segments"]}
    assert (segs["a"]["speaker_key"], segs["a"]["speaker_from"], segs["a"]["speaker"]) == ("voice:1", "voice", "Voice 1")
    assert (segs["b"]["speaker_key"], segs["b"]["speaker_from"], segs["b"]["speaker"]) == ("voice:2", "person", "Ben")
    assert segs["c"]["speaker_key"] == "voice:both" and "speaker_key" not in segs["d"]


async def test_off_until_the_owner_switches_it_on():
    store, mid = seeded()
    sep = Separator()
    assert await kind_of(label(store, mid, sep, switch=off)) == "switch_off"
    assert sep.calls == 0 and set(speakers(store, mid).values()) == {"Phone", None} and shown(store, mid) is None


async def test_only_a_recording_from_one_microphone():
    store, mid = seeded(platform="google_meet")
    assert await kind_of(label(store, mid)) == "not_one_microphone"


async def test_nothing_of_the_separator_is_kept_logged_or_answered(caplog):
    caplog.set_level(logging.DEBUG)
    store, mid = seeded()
    result = await label(store, mid)
    kept = json.dumps(store._meetings[mid], default=str) + json.dumps(result)
    for p in PIECES:
        for t in (p["start"], p["end"]):
            assert str(t) not in kept
            assert all(str(t) not in r.getMessage() for r in caplog.records)
    assert set(store._meetings[mid]["data"]["voices_lines"]) == {"labels", "before"}


def test_the_bookkeeping_is_never_in_a_meeting_answer():
    assert "voices_lines" in SENSITIVE_OMIT_KEYS and "voices" not in SENSITIVE_OMIT_KEYS


async def test_one_no_removes_the_labels_at_once_and_none_come_again():
    store, mid = seeded()
    await label(store, mid)
    await rename_voice(store=store, user_id=7, meeting_id=mid, voice="1", name="Anna")
    done = await refuse_voices(store=store, user_id=7, meeting_id=mid)
    assert done["lines_restored"] == 3 and done["voices"]["state"] == "withdrawn"
    assert set(speakers(store, mid).values()) == {"Phone", None}
    assert "voices_lines" not in store._meetings[mid]["data"]
    segs = (await store.get_transcript_by_id(7, mid))["segments"]
    assert not any("speaker_key" in s for s in segs)
    sep = Separator()
    assert await kind_of(label(store, mid, sep)) == "withdrawn"
    assert sep.calls == 0


async def test_a_no_before_anything_was_made_holds_too():
    store, mid = seeded(status="active")
    assert (await refuse_voices(store=store, user_id=7, meeting_id=mid))["voices"]["state"] == "withdrawn"
    store._meetings[mid]["status"] = "completed"
    assert await kind_of(label(store, mid)) == "withdrawn"


async def test_a_no_during_a_run_wins_and_the_run_writes_nothing():
    store, mid = seeded()

    async def meanwhile():
        await refuse_voices(store=store, user_id=7, meeting_id=mid)

    assert await kind_of(label(store, mid, Separator(gate=meanwhile))) == "withdrawn"
    assert set(speakers(store, mid).values()) == {"Phone", None}
    assert shown(store, mid)["state"] == "withdrawn"


async def test_a_no_wins_whatever_the_clocks_of_the_two_processes_say():
    store, mid = seeded()

    async def meanwhile():
        await refuse_voices(store=store, user_id=7, meeting_id=mid)
        # the process that took the «no» runs behind the one that started the run
        store._meetings[mid]["data"]["voices"]["at"] = "2000-01-01T00:00:00Z"

    assert await kind_of(label(store, mid, Separator(gate=meanwhile))) == "withdrawn"
    assert set(speakers(store, mid).values()) == {"Phone", None}
    assert shown(store, mid)["state"] == "withdrawn" and "voices_lines" not in store._meetings[mid]["data"]


async def test_a_no_does_not_stop_a_transcription_of_the_meeting():
    store, mid = seeded()
    run = await store.start_transcription_run(7, mid, lease_sec=60)
    await refuse_voices(store=store, user_id=7, meeting_id=mid)
    rows = (await store.speech_rows(mid))["rows"]
    assert await store.replace_transcript(mid, run["run_id"], rows, replaced=rows, outcome={}) is None


def test_a_no_is_taken_only_on_a_voice_note(monkeypatch):
    store, mid = seeded(platform="google_meet")
    store._meetings[mid]["native_meeting_id"] = "vn-1"
    r = client(store, monkeypatch).delete(f"/meetings/voice_note/vn-1/voices?meeting_id={mid}")
    assert r.status_code == 404 and shown(store, mid) is None


async def test_a_run_that_could_not_write_does_not_stay_working():
    store, mid = seeded()

    async def meanwhile():
        store._meetings[mid]["segments"]["a"]["text"] = "changed meanwhile"

    assert await kind_of(label(store, mid, Separator(gate=meanwhile))) == "changed"
    assert shown(store, mid)["state"] == "failed"


async def test_a_later_failure_keeps_the_labels_already_made():
    store, mid = seeded()
    await label(store, mid)
    assert await kind_of(label(store, mid, Separator(RuntimeError("crash")))) == "voices_failed"
    assert shown(store, mid)["state"] == "done" and speakers(store, mid)["a"] == "Voice 1"
    segs = (await store.get_transcript_by_id(7, mid))["segments"]
    assert any(s.get("speaker_key") == "voice:1" for s in segs)


async def test_a_note_that_ends_just_before_midnight_is_still_labelled_after_it():
    ended = datetime(2026, 12, 24, 23, 59, 50, tzinfo=timezone.utc)
    store, mid = seeded(end_time=ended.isoformat().replace("+00:00", "Z"))
    got = await label(store, mid, now=ended + timedelta(seconds=40))
    assert got["lines_labelled"] == 3


async def test_a_note_recorded_while_the_setting_was_off_gets_no_labels_later():
    store, mid = seeded(data={"voice_note": {"max_duration_sec": 1800}})
    sep = Separator()
    assert await kind_of(label(store, mid, sep)) == "off_when_recorded"
    assert sep.calls == 0 and shown(store, mid) is None


def test_the_separator_is_only_the_one_the_operator_names(monkeypatch):
    monkeypatch.delenv("VOICES_SERVICE_URL", raising=False)
    with pytest.raises(TranscribeFault) as e:
        voices_mod.separator_from_env()
    assert e.value.kind == "voices_off"
    monkeypatch.setenv("VOICES_SERVICE_URL", "http://voices:8000")
    monkeypatch.setenv("VOICES_SERVICE_TOKEN", "t")
    sep = voices_mod.separator_from_env()
    assert sep._endpoint() == "http://voices:8000/v1/audio/voices" and sep.token == "t"


async def test_a_no_comes_only_from_the_owner():
    store, mid = seeded()
    await label(store, mid)
    assert await kind_of(refuse_voices(store=store, user_id=8, meeting_id=mid)) == "not_found"
    assert speakers(store, mid)["a"] == "Voice 1"


async def test_a_recording_deleted_or_not_kept_gives_no_labels():
    store, mid = seeded()
    assert await kind_of(label(store, mid, every_master=no_master)) == "not_kept"
    assert set(speakers(store, mid).values()) == {"Phone", None}
    assert shown(store, mid)["state"] == "failed"


async def test_a_recording_from_before_today_gives_no_labels():
    store, mid = seeded()
    sep = Separator()
    later = datetime.now(timezone.utc) + timedelta(days=2)
    assert await kind_of(label(store, mid, sep, now=later)) == "not_kept"
    assert sep.calls == 0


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
    assert await kind_of(label(store, mid, Separator(failure))) == "voices_failed"
    assert (texts(store, mid), speakers(store, mid)) == before
    assert shown(store, mid)["state"] == "failed"
    assert store._meetings[mid]["data"][transcription_run.FIELD]["state"] == "failed"


async def test_a_name_is_for_this_meeting_and_can_be_taken_back():
    store, mid = seeded()
    assert await kind_of(rename_voice(store=store, user_id=7, meeting_id=mid, voice="1", name="Anna")) == "not_done"
    await label(store, mid)
    got = await rename_voice(store=store, user_id=7, meeting_id=mid, voice="2", name="  Ben ")
    assert got["voices"]["names"] == {"2": "Ben"}
    assert speakers(store, mid)["b"] == "Ben" and speakers(store, mid)["c"] == "Voice 1 and Ben"
    await rename_voice(store=store, user_id=7, meeting_id=mid, voice="2", name=None)
    assert speakers(store, mid)["b"] == "Voice 2"
    for bad in ("a\nb", "x" * 65):
        assert await kind_of(rename_voice(store=store, user_id=7, meeting_id=mid, voice="2", name=bad)) == "bad_name"


async def test_labelling_again_keeps_the_names_and_the_speakers_before():
    store, mid = seeded()
    await label(store, mid)
    await rename_voice(store=store, user_id=7, meeting_id=mid, voice="1", name="Anna")
    await label(store, mid)
    assert speakers(store, mid)["a"] == "Anna"
    await refuse_voices(store=store, user_id=7, meeting_id=mid)
    assert set(speakers(store, mid).values()) == {"Phone", None}


async def test_a_meeting_still_running_is_not_labelled():
    store, mid = seeded(status="active")
    assert await kind_of(label(store, mid)) == "not_completed"


async def test_after_a_note_ends_it_waits_for_its_lines_then_labels_them():
    store, mid = seeded(status="active")
    slept = []

    async def sleep(sec):
        slept.append(sec)
        store._meetings[mid]["status"] = "completed"

    async def separator_for(user_id):
        return Separator()

    result = await after_note_ends(store=store, separator_for=separator_for, every_master=one_master, switch=on,
                                   user_id=7, meeting_id=mid, sleep=sleep)
    assert slept == [voices_mod.AFTER_END_PAUSE_SEC] and result["lines_labelled"] == 3


async def test_after_a_note_ends_with_the_switch_off_nothing_is_made():
    store, mid = seeded()

    async def separator_for(user_id):
        return Separator()

    assert await after_note_ends(store=store, separator_for=separator_for, every_master=one_master, switch=off,
                                 user_id=7, meeting_id=mid) is None
    assert shown(store, mid) is None


def test_the_feature_is_on_only_by_its_own_name():
    assert not switched_on({})
    assert not switched_on({"VEXA_FEATURES": "all"})
    assert switched_on({"VEXA_FEATURES": "all,room_voices"})
    assert not switched_on({"VEXA_FEATURES": "room_voices,-room_voices"})


def client(store, monkeypatch, feature=True, switch=on):
    monkeypatch.setenv("VEXA_FEATURES", "room_voices" if feature else "all")

    async def separator_for(user_id):
        return Separator()

    app = FastAPI()
    app.include_router(build_voices_router(store, separator_for, one_master, switch))
    return TestClient(app, headers={"X-User-Id": "7"})


def test_routes_off_refuse_but_a_no_is_always_taken(monkeypatch):
    store, mid = seeded()
    c = client(store, monkeypatch, feature=False)
    assert c.post(f"/meetings/voice_note/vn-1/voices?meeting_id={mid}").status_code == 403
    assert c.delete(f"/meetings/voice_note/vn-1/voices?meeting_id={mid}").json()["voices"]["state"] == "withdrawn"


def test_routes_on(monkeypatch):
    store, mid = seeded()
    c = client(store, monkeypatch)
    q = f"?meeting_id={mid}"
    assert c.post(f"/meetings/voice_note/other/voices{q}").status_code == 404
    assert c.put(f"/meetings/voice_note/vn-1/voices/1{q}", json={"name": "Anna"}).status_code == 409
    r = c.post(f"/meetings/voice_note/vn-1/voices{q}")
    assert r.status_code == 200 and r.json()["lines_labelled"] == 3
    assert c.put(f"/meetings/voice_note/vn-1/voices/1{q}", json={"name": "Anna"}).json()["voices"]["names"] == {"1": "Anna"}
    stranger = TestClient(c.app, headers={"X-User-Id": "8"})
    assert stranger.delete(f"/meetings/voice_note/vn-1/voices{q}").status_code == 404
    assert c.delete(f"/meetings/voice_note/vn-1/voices{q}").json()["lines_restored"] == 3
    assert c.post(f"/meetings/voice_note/vn-1/voices{q}").status_code == 409


def test_with_the_switch_off_the_route_says_which_setting(monkeypatch):
    store, mid = seeded()
    r = client(store, monkeypatch, switch=off).post(f"/meetings/voice_note/vn-1/voices?meeting_id={mid}")
    assert r.status_code == 409 and r.json()["detail"]["setting"] == {"in_person": IN_PERSON}


async def test_the_switch_is_read_from_identity_and_anything_else_is_off():
    def answering(status, body):
        return httpx.MockTransport(lambda req: httpx.Response(status, json=body))

    assert await IdentitySwitch("http://id", "s", transport=answering(200, {"in_person": IN_PERSON}))(7)
    for status, body in ((200, {"in_person": ""}), (200, {"in_person": "in-person.v0"}), (404, {}), (200, [])):
        assert not await IdentitySwitch("http://id", "s", transport=answering(status, body))(7)
    assert not await IdentitySwitch("", "")(7)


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
