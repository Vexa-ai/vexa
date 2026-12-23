"""Speaker names carried from the replaced rows to the new ones by overlap in time."""
from __future__ import annotations

import pytest

from meeting_api.recordings.fakes import InMemoryStorage
from meeting_api.transcribe import every_master_resolver
from meeting_api.transcribe.speakers import speaker_of, spoken_spans, with_names

from test_retranscribe import Repo, Stt, heard, recording, run, seeded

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


def kept(*rows, run=None, started_at=T0):
    return {"rows": [{"start": s, "end": e, "speaker": who, "source": source} for s, e, who, source in rows],
            "run": run or {}, "started_at": started_at}


def test_every_form_of_a_stored_time_lands_on_one_clock():
    rows = [(T0 + 1, T0 + 2, "live", "audio"), (3, 4, "imported", None), (5, 6, "again", "deferred")]
    assert spoken_spans(kept(*rows, run={"clock": T0 + 60})) == [
        (T0 + 1, T0 + 2, "live"), (T0 + 3, T0 + 4, "imported"), (T0 + 65, T0 + 66, "again")]
    # An offset from an unknown moment names nobody.
    assert spoken_spans(kept(*rows, started_at=None)) == [(T0 + 1, T0 + 2, "live")]


def test_a_recording_without_the_bots_clock_carries_no_name():
    rows = [{"start": 0.0, "end": 1.0, "text": "x"}]
    assert with_names(rows, None, kept((T0, T0 + 100, "Ann", "audio"))) == rows


async def test_recordings_that_start_after_the_meeting_keep_names_and_offsets_right(monkeypatch):
    from meeting_api.recordings import service as recordings

    async def finalize(repo, storage, *, meeting_id, recording_id, media_type):
        return f"m/{recording_id}"

    monkeypatch.setattr(recordings, "finalize_master", finalize)
    storage = InMemoryStorage()
    for rid in (1, 2):
        await storage.upload(f"m/{rid}", b"x", content_type="audio/wav")

    # The bot records from 30 s into the meeting, leaves, and is sent again at 100 s.
    def said(sid, at, who):
        return {"segment_id": sid, "start": T0 + at, "end": T0 + at + 1, "text": sid, "speaker": who, "source": "audio"}

    store, mid = seeded(segments=[
        said("before the recording", 0, "Zed"), said("a", 30, "Ann"), said("b", 31, "Bo"),
        said("c", 100, "Cy"), said("d", 101, "Ann"),
    ])
    masters = every_master_resolver(
        Repo(recording(2, (T0 + 100) * 1000), recording(1, (T0 + 30) * 1000)), storage)

    async def names():
        rows = (await store.speech_rows(mid))["rows"]
        return [(r["start"], r["speaker"]) for r in sorted(rows, key=lambda r: r["start"])]

    expected = [(0.0, "Ann"), (1.0, "Bo"), (70.0, "Cy"), (71.0, "Ann"), (72.0, None)]
    stt = [heard("one", "two"), heard("three", "four", "nobody was heard here")]
    await run(store, mid, Stt(*stt), every_master=masters)
    assert await names() == expected
    # The rows now count from the first recording; another run still finds who spoke.
    await run(store, mid, Stt(*stt), every_master=masters)
    assert await names() == expected
