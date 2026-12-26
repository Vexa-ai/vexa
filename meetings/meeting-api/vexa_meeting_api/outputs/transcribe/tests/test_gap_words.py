"""Sound that was never transcribed live gets its words from the recording: that sound only, once, and for nobody's account."""
from __future__ import annotations

import io
import math
import shutil
import struct
import wave
from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
from vexa_meeting_api.outputs.transcribe import gap_ranges, gap_words
from vexa_meeting_api.outputs.transcribe.gap_words import GapWords
from vexa_meeting_api.outputs.transcribe.service import TranscribeFault, transcribe_meeting
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.outputs.upload.audio import UploadFault

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                  reason="cuts a real recording: needs ffmpeg + ffprobe")

START = 1_800_000_000.0        # when the recording began, by the bot's clock


def gap(a, b, speaker="Ann", reason="stt refused the window at stop"):
    return {"start": START + a, "end": START + b, "speaker": speaker, "reason": reason}


def said(a, b, text="live words", speaker="Ben"):
    return {"segment_id": f"s{a}", "start": START + a, "end": START + b, "text": text, "speaker": speaker,
            "source": "audio", "language": "de"}


# --- the arithmetic

def test_overlapping_gaps_are_one_stretch_and_a_long_one_is_taken_in_parts():
    gaps = [gap(10, 20), gap(15, 30, "Ben"), gap(100, 1000)]
    first, upto = gap_ranges.next_stretches(gaps, 0, 120)
    assert first == [(START + 10, START + 30), (START + 100, START + 200)]
    second, _ = gap_ranges.next_stretches(gaps, upto, 120)
    assert second == [(START + 200, START + 320)]


def test_what_was_heard_leaves_the_gaps_and_the_rest_stays():
    left = gap_ranges.without([gap(0, 10), gap(20, 30)], [(START + 0, START + 10), (START + 24, START + 26)])
    assert [(g["start"] - START, g["end"] - START) for g in left] == [(20, 24), (26, 30)]
    assert left[0]["reason"] and left[0]["absolute_end_time"].endswith("Z")


def test_a_name_is_given_only_when_one_person_was_missing():
    gaps = [gap(0, 10), gap(8, 20, "Ben"), gap(30, 40, "Speaker")]
    assert gap_ranges.speaker_in(gaps, START + 1, START + 5) == "Ann"
    assert gap_ranges.speaker_in(gaps, START + 7, START + 12) is None
    assert gap_ranges.speaker_in(gaps, START + 31, START + 35) is None


def test_words_the_transcript_has_are_not_added_again():
    spoken = [(START + 2, START + 6, "Ben")]
    segments = [{"start": START + 2.1, "end": START + 5.9, "text": "Ben again"},
                {"start": START + 7, "end": START + 9, "text": "Ann, missing"},
                {"start": START + 30, "end": START + 31, "text": "outside"}]
    assert [s["text"] for s in gap_ranges.new_words(segments, (START, START + 10), spoken)] == ["Ann, missing"]


# --- the pass

def tone(seconds) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 20))) for i in range(int(seconds * 16000))))
    return out.getvalue()


class Backend:
    """Answers every window with one segment over all of it."""

    def __init__(self, fails=None):
        self.windows, self.languages, self.fails = [], [], fails

    def __call__(self, language):
        async def ask(pcm):
            if self.fails:
                raise self.fails
            seconds = len(pcm) / 32000
            self.windows.append(round(seconds, 1))
            self.languages.append(language)
            return [{"start": 0.0, "end": seconds, "text": f"words {len(self.windows)}", "language": "de"}]
        return ask


async def world(gaps, *, rows=(), seconds=60, clock=START, backend=None, **data):
    store = InMemoryTranscriptStore()
    media = {"id": 1, "type": "audio", "format": "wav", "storage_path": "recordings/7/1/audio/000000.wav",
             "chunk_count": 1}
    if clock:
        media["capture_started_at_ms"] = clock * 1000
    recordings = [{"id": 1, "media_files": [media], "created_at": "2027-01-15T08:00:00Z"}] if seconds else []
    mid = store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="abc", segments=list(rows),
                             status="completed", data={"transcript_gaps": gaps, "recordings": recordings,
                                                       "transcription_provider": "vexa", **data})
    repo, storage = InMemoryRecordingRepo(), InMemoryStorage()

    async def get_recordings(meeting_id):
        return recordings

    async def mutate_recordings(meeting_id, change):
        return change(recordings)[1]

    repo.get_recordings, repo.mutate_recordings = get_recordings, mutate_recordings
    if seconds:
        await storage.upload(media["storage_path"], tone(seconds), content_type="audio/wav")
    clock_now = {"at": datetime.now(timezone.utc)}
    backend = backend or Backend()
    one_pass = GapWords(store, repo, storage, backend, now=lambda: clock_now["at"])
    return store, mid, one_pass, backend, clock_now


def rows_of(store, mid):
    return store._meetings[mid]["segments"]


def data_of(store, mid):
    return store._meetings[mid]["data"]


@needs_ffmpeg
async def test_the_missing_sound_and_nothing_else_is_transcribed_and_added():
    live = said(20, 25)
    store, mid, one_pass, backend, _ = await world([gap(5, 15), gap(40, 45, "Ben")], rows=[live])
    await one_pass()
    assert backend.windows == [10.0, 5.0] and backend.languages == ["de", "de"]
    rows = rows_of(store, mid)
    assert rows["s20"]["text"] == "live words"
    new = sorted((r for r in rows.values() if r["source"] == "recording"), key=lambda r: r["start"])
    assert [(r["start"] - START, r["end"] - START, r["speaker"]) for r in new] == [(5, 15, "Ann"), (40, 45, "Ben")]
    assert data_of(store, mid)["transcript_gaps"] == []
    assert data_of(store, mid)["gap_fill"]["seconds"] == 15.0


@needs_ffmpeg
async def test_a_recording_is_never_held_in_memory_whole():
    store, mid, one_pass, backend, _ = await world([gap(5, 15)])
    whole = one_pass.storage.get

    async def get(key):
        assert not key.endswith("/master.wav"), "the playable file is read in pieces"
        return await whole(key)

    one_pass.storage.get = get
    await one_pass()
    assert backend.windows == [10.0] and data_of(store, mid)["gap_fill"]["done"]


@needs_ffmpeg
async def test_an_empty_recording_is_left_alone():
    store, mid, one_pass, backend, _ = await world([gap(5, 15)])

    async def size(key):
        return 0

    one_pass.storage.size = size
    await one_pass()
    assert backend.windows == [] and data_of(store, mid)["transcript_gaps"]


@needs_ffmpeg
async def test_a_filled_meeting_is_never_sent_again():
    store, mid, one_pass, backend, now = await world([gap(5, 15)])
    await one_pass()
    now["at"] += timedelta(hours=1)
    await one_pass()
    assert backend.windows == [10.0]


@needs_ffmpeg
async def test_a_long_outage_goes_on_where_it_stopped(monkeypatch):
    monkeypatch.setattr(gap_words, "STEP_SEC", 20)
    store, mid, one_pass, backend, _ = await world([gap(0, 50)])
    await one_pass()
    assert data_of(store, mid)["transcript_gaps"][0]["start"] == START + 20
    await one_pass()
    await one_pass()
    await one_pass()
    assert sum(backend.windows) == 50.0 and data_of(store, mid)["gap_fill"]["done"] is True


@pytest.mark.parametrize("change", [
    {"transcript_gaps": []}, {"recordings": []}, {"transcription_provider": "customer"},
    {"transcription_provider": "none"}, {"artifact_deletion": {"state": "done"}}, {"gap_fill": {"done": True}},
])
async def test_a_meeting_without_missing_sound_or_not_ours_to_send_is_not_touched(change):
    store, mid, one_pass, backend, _ = await world([gap(5, 15)])
    data_of(store, mid).update(change)
    before = dict(data_of(store, mid))
    await one_pass()
    assert backend.windows == [] and data_of(store, mid) == before


async def test_a_refusing_backend_is_asked_again_later_and_not_for_ever():
    backend = Backend(fails=UploadFault("stt", "unavailable"))
    store, mid, one_pass, _, now = await world([gap(5, 15)], backend=backend)
    await one_pass()
    assert data_of(store, mid)["gap_fill"]["tries"] == 1 and rows_of(store, mid) == {}
    await one_pass()
    assert data_of(store, mid)["gap_fill"]["tries"] == 1        # not due yet
    for _ in range(6):
        now["at"] += timedelta(minutes=11)
        await one_pass()
    assert data_of(store, mid)["gap_fill"] == {**data_of(store, mid)["gap_fill"], "tries": 4, "done": True}
    assert data_of(store, mid)["transcript_gaps"] == [gap(5, 15)]


@needs_ffmpeg
async def test_a_step_that_failed_once_succeeds_later():
    backend = Backend(fails=UploadFault("stt", "unavailable"))
    store, mid, one_pass, _, now = await world([gap(5, 15)], backend=backend)
    await one_pass()
    backend.fails = None
    now["at"] += timedelta(minutes=11)
    await one_pass()
    assert len(rows_of(store, mid)) == 1 and "tries" not in data_of(store, mid)["gap_fill"]


@needs_ffmpeg
@pytest.mark.parametrize("world_of", [{"clock": None}, {"seconds": 3}])
async def test_sound_the_recording_does_not_hold_stays_reported_as_missing(world_of):
    store, mid, one_pass, backend, _ = await world([gap(5, 15)], **world_of)
    await one_pass()
    assert backend.windows == [] and data_of(store, mid)["transcript_gaps"] == [gap(5, 15)]
    assert data_of(store, mid)["gap_fill"]["done"] is True


async def test_a_meeting_deleted_meanwhile_gets_no_words():
    store, mid, one_pass, backend, _ = await world([gap(5, 15)])

    def delete_and_answer(language):
        async def ask(pcm):
            data_of(store, mid)["artifact_deletion"] = {"state": "running"}
            return [{"start": 0.0, "end": 10.0, "text": "gone", "language": "de"}]
        return ask

    one_pass.ask_in = delete_and_answer
    await one_pass()
    assert rows_of(store, mid) == {}


async def test_somebody_elses_run_is_left_alone():
    store, mid, one_pass, backend, _ = await world([gap(5, 15)])
    await store.start_transcription_run(7, mid, lease_sec=600)
    await one_pass()
    assert backend.windows == [] and "gap_fill" not in data_of(store, mid)


@needs_ffmpeg
async def test_a_step_shows_on_no_answer_and_leaves_no_run_behind():
    store, mid, one_pass, _, _ = await world([gap(5, 15)], transcription_run={"id": "asked", "state": "done",
                                                                              "started_at": "2027-01-15T09:00:00Z"})
    seen = []

    def look(language):
        async def ask(pcm):
            seen.append(dict(data_of(store, mid)["transcription_run"]))
            return [{"start": 0.0, "end": 10.0, "text": "words", "language": "de"}]
        return ask

    one_pass.ask_in, asked = look, dict(data_of(store, mid)["transcription_run"])
    # The invented run lies in the past of the step, as a person's earlier one does.
    data_of(store, mid)["transcription_run"]["started_at"] = asked["started_at"] = "2020-01-01T00:00:00Z"
    await one_pass()
    assert seen == [asked] and data_of(store, mid)["transcription_run"] == asked
    assert len(rows_of(store, mid)) == 1 and "run" not in data_of(store, mid)["gap_fill"]


@needs_ffmpeg
async def test_a_person_who_asks_meanwhile_is_not_refused_and_the_step_gives_way():
    store, mid, one_pass, _, now = await world([gap(5, 15)])
    started = []

    def ask_too(language):
        async def ask(pcm):
            started.append(await store.start_transcription_run(7, mid, lease_sec=600))
            return [{"start": 0.0, "end": 10.0, "text": "words", "language": "de"}]
        return ask

    one_pass.ask_in = ask_too
    await one_pass()
    assert "run_id" in started[0] and rows_of(store, mid) == {}
    assert data_of(store, mid)["transcription_run"]["id"] == started[0]["run_id"]


@needs_ffmpeg
async def test_a_recording_deleted_meanwhile_gives_no_words():
    store, mid, one_pass, _, _ = await world([gap(5, 15)])

    def delete_and_answer(language):
        async def ask(pcm):
            data_of(store, mid)["recordings"] = []
            return [{"start": 0.0, "end": 10.0, "text": "gone", "language": "de"}]
        return ask

    one_pass.ask_in = delete_and_answer
    await one_pass()
    assert rows_of(store, mid) == {}


def from_the_recording():
    return {"segment_id": "deferred:0:5.000", "start": 5.0, "end": 15.0, "text": "all of it", "speaker": None,
            "language": "de", "source": "deferred"}


async def test_a_transcript_made_from_the_recording_gets_no_words_twice():
    store, mid, one_pass, backend, now = await world([gap(5, 15)], rows=[from_the_recording()])
    await one_pass()
    assert backend.windows == [] and [r["text"] for r in rows_of(store, mid).values()] == ["all of it"]
    assert data_of(store, mid)["gap_fill"]["done"] is True


@needs_ffmpeg
async def test_a_transcript_made_before_the_missing_sound_was_said_stops_nothing():
    before = {**from_the_recording(), "created_at": datetime.fromtimestamp(START - 60, timezone.utc)}
    store, mid, one_pass, backend, _ = await world([gap(5, 15)], rows=[before])
    await one_pass()
    assert backend.windows == [10.0] and len(rows_of(store, mid)) == 2


@needs_ffmpeg
async def test_a_transcript_made_from_the_recording_meanwhile_gets_no_words_twice():
    store, mid, one_pass, _, now = await world([gap(5, 15)])

    def meanwhile(language):
        async def ask(pcm):
            await store.upsert_segments(mid, [from_the_recording()])
            return [{"start": 0.0, "end": 10.0, "text": "again", "language": "de"}]
        return ask

    one_pass.ask_in = meanwhile
    await one_pass()
    assert [r["text"] for r in rows_of(store, mid).values()] == ["all of it"]
    now["at"] += timedelta(minutes=13)
    await one_pass()
    assert data_of(store, mid)["gap_fill"]["done"] is True and len(rows_of(store, mid)) == 1


async def test_words_filled_in_while_the_recording_is_transcribed_on_request_do_not_come_twice():
    store, mid, _, _, _ = await world([gap(5, 15)])

    class Stt:
        async def transcribe(self, audio, language=None):
            await store.upsert_segments(mid, [{**said(5, 15), "source": "recording"}])
            return {"segments": [{"start": 5.0, "end": 15.0, "text": "again"}], "language": "de"}

    async def master(meeting_id):
        return b"sound"

    with pytest.raises(TranscribeFault) as refused:
        await transcribe_meeting(store=store, stt=Stt(), resolve_master=master, user_id=7, meeting_id=mid)
    assert refused.value.kind == "already_transcribed"
    assert [r["text"] for r in rows_of(store, mid).values()] == ["live words"]


async def test_two_passes_do_not_take_the_same_meeting():
    store, mid, _, _, now = await world([gap(5, 15)])
    assert await store.start_gap_fill(mid, now["at"], lease_sec=720)
    assert await store.start_gap_fill(mid, now["at"] + timedelta(minutes=11), lease_sec=720) is None
    assert await store.start_gap_fill(mid, now["at"] + timedelta(minutes=13), lease_sec=720)


@needs_ffmpeg
async def test_a_playable_file_made_again_during_the_copy_gives_the_step_back():
    """The size and the bytes are two reads; a shorter file made again between them fails the step."""
    store, mid, one_pass, backend, _ = await world([gap(5, 15)])
    storage = one_pass.storage
    ranged = storage.open_range

    async def open_range(key, start, end):
        if "/master." in key:
            storage.blobs[key] = storage.blobs[key][: len(storage.blobs[key]) // 2]
        return await ranged(key, start, end)

    storage.open_range = open_range
    await one_pass()
    assert backend.windows == []
    assert len(data_of(store, mid)["transcript_gaps"]) == 1


# --- somebody left out: the recording still has their voice, and words from it carry no name

LEFT_OUT = [{"speakers_erased": [{"at": "2027-01-15T09:00:00Z", "segments": 1}]}, {"refused_speakers": ["Ann"]}]


@pytest.mark.parametrize("change", LEFT_OUT)
async def test_a_gap_after_somebody_was_left_out_stays_a_gap(change):
    store, mid, one_pass, backend, _ = await world([gap(5, 15)])
    data_of(store, mid).update(change)
    before = dict(data_of(store, mid))
    await one_pass()
    assert backend.windows == [] and rows_of(store, mid) == {} and data_of(store, mid) == before


@pytest.mark.parametrize("change", LEFT_OUT)
async def test_a_step_at_work_when_somebody_is_left_out_stores_nothing(change):
    store, mid, one_pass, backend, _ = await world([gap(5, 15)])

    def leave_out_and_answer(language):
        async def ask(pcm):
            data_of(store, mid).update(change)
            return [{"start": 0.0, "end": 10.0, "text": "their words", "language": "de"}]
        return ask

    one_pass.ask_in = leave_out_and_answer
    await one_pass()
    assert rows_of(store, mid) == {}


class _Stt:
    def __init__(self, during=None):
        self.during, self.asked = during, 0

    async def transcribe(self, audio, language=None):
        self.asked += 1
        if self.during:
            self.during()
        return {"segments": [{"start": 5.0, "end": 15.0, "text": "their words"}], "language": "de"}


async def _master(meeting_id):
    return b"sound"


@pytest.mark.parametrize("change, kind", [(LEFT_OUT[0], "speaker_erased"), (LEFT_OUT[1], "speaker_refused")])
async def test_a_transcription_on_request_after_somebody_was_left_out_is_refused(change, kind):
    store, mid, _, _, _ = await world([gap(5, 15)])
    data_of(store, mid).update(change)
    stt = _Stt()
    with pytest.raises(TranscribeFault) as refused:
        await transcribe_meeting(store=store, stt=stt, resolve_master=_master, user_id=7, meeting_id=mid)
    assert refused.value.kind == kind and stt.asked == 0 and rows_of(store, mid) == {}


async def test_a_transcription_at_work_when_somebody_asks_to_be_left_out_stores_nothing():
    store, mid, _, _, _ = await world([gap(5, 15)])
    stt = _Stt(during=lambda: data_of(store, mid).update(LEFT_OUT[1]))
    with pytest.raises(TranscribeFault) as refused:
        await transcribe_meeting(store=store, stt=stt, resolve_master=_master, user_id=7, meeting_id=mid)
    assert refused.value.kind == "speaker_refused" and stt.asked == 1 and rows_of(store, mid) == {}
