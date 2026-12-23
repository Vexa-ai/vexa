"""Speaker names carried from the replaced rows to the new ones by overlap in time."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from vexa_meeting_api.outputs.recordings.fakes import InMemoryStorage
from vexa_meeting_api.outputs.transcribe import every_master_resolver
from vexa_meeting_api.outputs.transcribe.speakers import speaker_of, spoken_spans

from vexa_meeting_api.outputs.transcribe.tests.test_retranscribe import Repo, Stt, heard, recording, run, seeded

T0 = 1_781_000_000.0  # the meeting's own clock, epoch seconds


@pytest.mark.parametrize("spans, expected", [
    ([(0, 10, "Ann")], "Ann"),
    ([(0, 4, "Ann"), (4, 10, "Bo")], "Bo"),                              # two speakers in one row: the longer
    ([(0, 3, "Ann"), (3, 7, "Bo"), (7, 10, "Ann")], "Ann"),              # adds up over a speaker's rows
    ([(0, 5, "Ann"), (5, 10, "Bo")], None),                              # a tie
    ([(0, 5.0000001, "Ann"), (5, 10, "Bo")], None),                      # a tie but for float noise
    ([(-5, 0, "Ann"), (10, 15, "Bo")], None),                            # touching is not overlapping
    ([(20, 30, "Ann")], None),
    ([], None),
    ([(0, 6, ""), (6, 10, "Ann")], None),                                # mostly someone unknown
    ([(0, 4, "Ann"), (1, 4, "Ann"), (2, 4, "Ann"), (4, 10, "Bo")], "Bo"),  # a moment counts once
    ([(-100, 100, "Ann"), (2, 5, "Bo")], "Ann"),                         # both talk; the longer
])
def test_the_largest_overlap_names_a_row(spans, expected):
    assert speaker_of(0, 10, sorted(spans)) == expected


def kept(*rows, started_at=T0):
    return {"rows": [{"start": s, "end": e, "speaker": who, "source": source} for s, e, who, source in rows],
            "run": {}, "started_at": started_at}


def test_every_form_of_a_stored_time_lands_on_one_clock():
    rows = [(T0 + 1, T0 + 2, "live", "audio"), (3, 4, "imported", None), (5, 6, "again", "deferred"),
            (T0 + 65, T0 + 66, "again", "deferred")]
    assert spoken_spans(kept(*rows)) == [
        (T0 + 1, T0 + 2, "live"), (T0 + 3, T0 + 4, "imported"), (T0 + 65, T0 + 66, "again")]
    # An offset from an unknown moment names nobody.
    assert spoken_spans(kept(*rows, started_at=None)) == [
        (T0 + 1, T0 + 2, "live"), (T0 + 65, T0 + 66, "again")]


async def test_a_recording_without_the_bots_clock_keeps_its_offsets_and_carries_no_name():
    store, mid = seeded(segments=[
        {"segment_id": "s1", "start": T0, "end": T0 + 100, "text": "old", "speaker": "Ann", "source": "audio"}])
    await run(store, mid, Stt(heard("new")))
    (row,) = (await store.speech_rows(mid))["rows"]
    assert (row["start"], row["end"], row["speaker"]) == (0.0, 1.0, None)


async def test_recordings_that_start_after_the_meeting_keep_names_times_and_order(monkeypatch):
    from vexa_meeting_api.outputs.recordings import finalize as recordings

    async def finalize(repo, storage, *, meeting_id, recording_id, media_type):
        return f"m/{recording_id}"

    monkeypatch.setattr(recordings, "finalize_master", finalize)
    storage = InMemoryStorage()
    for rid in (1, 2):
        await storage.upload(f"m/{rid}", b"x", content_type="audio/wav")

    # The bot records from 30 s into the meeting, leaves, and is sent again at 100 s.
    def said(sid, at, who):
        return {"segment_id": sid, "start": T0 + at, "end": T0 + at + 1, "text": sid, "speaker": who, "source": "audio"}

    store, mid = seeded(start_time=datetime.fromtimestamp(T0, timezone.utc).isoformat(), segments=[
        {**said("a link", 100.5, "Bo"), "source": "chat"},
        said("before the recording", 0, "Zed"), said("a", 30, "Ann"), said("b", 31, "Bo"),
        said("c", 100, "Cy"), said("d", 101, "Ann"),
    ])
    masters = every_master_resolver(
        Repo(recording(2, (T0 + 100) * 1000), recording(1, (T0 + 30) * 1000)), storage)

    async def names():
        rows = (await store.speech_rows(mid))["rows"]
        return [(r["start"], r["speaker"]) for r in sorted(rows, key=lambda r: r["start"])]

    expected = [(T0 + 30, "Ann"), (T0 + 31, "Bo"), (T0 + 100, "Cy"), (T0 + 101, "Ann"), (T0 + 102, None)]
    stt = [heard("one", "two"), heard("three", "four", "nobody was heard here")]
    await run(store, mid, Stt(*stt), every_master=masters)
    assert await names() == expected
    read = (await store.get_transcript_by_id(7, mid))["segments"]
    assert [s["text"] for s in read] == ["one", "two", "three", "a link", "four", "nobody was heard here"]
    # Another run finds who spoke in the rows of the first.
    await run(store, mid, Stt(*stt), every_master=masters)
    assert await names() == expected
