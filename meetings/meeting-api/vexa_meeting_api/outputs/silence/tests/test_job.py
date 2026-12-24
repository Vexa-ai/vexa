"""The steps that put a silenced file in a recording's place: what is left after each fault, and that it goes on."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.meeting.retention.hold import LegalHoldActive
from vexa_meeting_api.outputs.recordings.errors import MediaMetadataFault
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
from vexa_meeting_api.outputs.recordings.finalize import FINALIZED_BY, master_is_current
from vexa_meeting_api.outputs.silence import RecordingSilencer, record
from vexa_meeting_api.outputs.silence.cut import Silenced
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

USER, MEETING, T0 = 7, 41, 1_790_000_000
PREFIX = f"recordings/{USER}/9001/s/"
MASTER = f"{PREFIX}audio/master.webm"
CHUNKS = [f"{PREFIX}audio/00000{i}.webm" for i in range(2)]
TIMES = {"doubt": [[20_000, 25_000]], "others": [[0, 50_000]], "lines": [0, 50_000], "speaker_events": "none"}


def _iso(second):
    return datetime.fromtimestamp(T0 + second, timezone.utc).isoformat()


def _recording(**more) -> dict:
    return {"id": 9001, "user_id": USER, "session_uid": "s", "status": "completed", "completed_at": _iso(100),
            "playback_url": {"audio": "/recordings/9001/master?type=audio"},
            "media_files": [{
                "id": 5, "type": "audio", "format": "webm", "storage_path": MASTER, "storage_backend": "minio",
                "capture_started_at_ms": T0 * 1000, "chunk_count": 2, "assembled_chunk_count": 2, "is_final": True,
                "finalized_by": FINALIZED_BY, "finalized_at": _iso(101), "seekable_version": 1}], **more}


class World:
    """One meeting whose words were erased, its recording in storage, and the job over both."""

    def __init__(self, *, times=TIMES, recording=None, cut=None, **state):
        self.store, self.storage = InMemoryTranscriptStore(), InMemoryStorage()
        self.time = datetime(2027, 1, 1, tzinfo=timezone.utc)
        self.store.seed_meeting(meeting_id=MEETING, user_id=USER, platform="google_meet", native_meeting_id="room",
                                status="completed", segments=[], data={
                                    "title": "Plan", "recordings": [recording or _recording(), {"id": 1}],
                                    record.FIELD: {"id": "x", "recording_id": 9001, "state": "waiting", "attempts": 0,
                                                   "requested_at": _iso(200), **state}, record.TIMES: times})
        self.storage.blobs = {key: b"with the voice" for key in [MASTER, *CHUNKS]}
        self.storage.blobs["recordings/7/9002/s/audio/master.webm"] = b"another recording"
        self.asked, self.logged = [], []
        self.job = RecordingSilencer(self.store, InMemoryRecordingRepo(), self.storage, cut=cut or self.cut,
                                     log_event=lambda event, **f: self.logged.append(event) or {}, now=lambda: self.time)

    def cut(self, data, media_format, spans_for):
        self.asked.append((data, media_format, spans := spans_for(100_000)))
        return Silenced(b"without it", 100_000, spans)

    @property
    def data(self) -> dict:
        return self.store._meetings[MEETING]["data"]

    @property
    def state(self) -> dict:
        return self.data[record.FIELD]

    async def run(self, *, later=timedelta()):
        self.time += later
        await self.job.one_pass(search=True)

    def original_is_whole(self) -> bool:
        return all(self.storage.blobs.get(k) == b"with the voice" for k in [MASTER, *CHUNKS]) \
            and self.data["recordings"][0]["media_files"][0]["storage_path"] == MASTER


async def test_the_silenced_file_is_the_recording_and_nothing_with_the_voice_is_left():
    w = World()
    await w.run()
    assert w.asked[0][2]["silence"] == [[17_000, 28_000], [50_000, 100_000]]
    file = w.data["recordings"][0]["media_files"][0]
    assert [k for k in w.storage.blobs if k.startswith(PREFIX)] == [file["storage_path"]]
    assert w.storage.blobs[file["storage_path"]] == b"without it"
    assert "recordings/7/9002/s/audio/master.webm" in w.storage.blobs
    assert master_is_current(file) and file["id"] == 5 and file["capture_started_at_ms"] == T0 * 1000
    assert record.TIMES not in w.data
    assert (w.state["state"], w.state["silenced_seconds"], w.state["others_words_seconds"]) == ("done", 61.0, 11.0)
    assert await w.store.silencings_noted() == [] and w.logged == ["recording_silenced"]
    await w.run(later=timedelta(days=1))
    assert len(w.asked) == 1


async def test_a_file_that_is_not_read_back_leaves_the_original():
    w = World()
    real = w.storage.get

    async def get(key):
        return b"torn" if "silenced-" in key else await real(key)

    w.storage.get = get
    await w.run()
    assert w.original_is_whole() and w.state["state"] == "waiting" and w.state["reason"] == "storage_unavailable"
    assert w.data[record.TIMES] == TIMES
    w.storage.get = real
    await w.run()
    assert w.original_is_whole() and len(w.asked) == 1, "the next try has its time"
    await w.run(later=timedelta(minutes=2))
    assert w.state["state"] == "done"
    assert len([k for k in w.storage.blobs if k.startswith(PREFIX)]) == 1, "what the first try left is gone too"


async def test_a_fault_of_the_tool_is_tried_some_times_and_then_said():
    def broken(*_):
        raise MediaMetadataFault("ffmpeg", "failed")

    w = World(cut=broken)
    for _ in range(record.MAX_ATTEMPTS):
        await w.run(later=timedelta(days=1))
        assert w.state["state"] == "waiting" and w.original_is_whole()
    await w.run(later=timedelta(days=1))
    assert (w.state["state"], w.state["reason"]) == ("failed", "not_cut") and w.original_is_whole()
    assert record.TIMES not in w.data


async def test_a_process_that_dies_in_the_cut_does_not_come_back_to_it_for_ever():
    class Killed(BaseException):
        pass

    def dies(*_):
        raise Killed

    w = World(cut=dies)
    for _ in range(record.MAX_ATTEMPTS):
        with pytest.raises(Killed):
            await w.run(later=timedelta(days=1))
    await w.run(later=timedelta(days=1))
    assert (w.state["state"], w.state["reason"]) == ("failed", "interrupted") and w.original_is_whole()


@pytest.mark.parametrize("recording,reason", [
    (_recording(completed_at=_iso(150)), "recording_clock_mismatch"),
    (_recording(gaps=[{"start_ms": 1, "end_ms": 2}]), "recording_incomplete")])
async def test_times_that_turn_out_wrong_are_not_used(recording, reason):
    w = World(recording=recording)
    await w.run()
    assert (w.state["state"], w.state["reason"]) == ("failed", reason)
    assert w.original_is_whole() and record.TIMES not in w.data


async def test_a_delete_that_fails_is_done_by_the_next_pass_without_cutting_again():
    w = World()
    real = w.storage.delete

    async def refuses(key):
        raise OSError("away")

    w.storage.delete = refuses
    await w.run()
    assert w.state["state"] == "removing" and w.state["reason"] == "storage_unavailable"
    assert record.TIMES not in w.data and MASTER in w.storage.blobs
    w.storage.delete = real
    await w.run(later=timedelta(hours=1))
    assert w.state["state"] == "done" and MASTER not in w.storage.blobs and len(w.asked) == 1


async def test_the_earlier_files_stay_when_the_silenced_one_is_not_there():
    w = World()
    real = w.storage.delete

    async def refuses(key):
        raise OSError("away")

    w.storage.delete = refuses
    await w.run()
    w.storage.delete = real
    del w.storage.blobs[w.data["recordings"][0]["media_files"][0]["storage_path"]]
    await w.run(later=timedelta(hours=1))
    assert w.state["state"] == "removing" and MASTER in w.storage.blobs


async def test_a_held_meeting_is_not_cut_and_is_once_the_hold_is_lifted():
    w = World()
    hold = await w.store.place_hold("meeting", str(MEETING), reason="case", placed_by=1, placed_as="operator")
    for _ in range(record.MAX_ATTEMPTS + 2):
        await w.run(later=timedelta(hours=2))
    assert w.original_is_whole() and not w.asked and w.state["reason"] == "legal_hold"
    await w.store.lift_hold(hold["id"], lifted_by=1)
    await w.run(later=timedelta(hours=2))
    assert w.state["state"] == "done"


async def test_a_hold_placed_during_the_cut_keeps_the_original():
    w = World()

    def cut(data, media_format, spans_for):
        w.store._assert_not_held = held
        return World.cut(w, data, media_format, spans_for)

    def held(*_, **__):
        raise LegalHoldActive()

    w.job.cut = cut
    await w.run()
    assert w.original_is_whole() and w.state["state"] == "waiting" and w.data[record.TIMES] == TIMES


@pytest.mark.parametrize("change", ["deleted", "another chunk", "more times"])
async def test_what_changed_during_the_cut_is_not_written_over(change):
    w = World()

    def cut(data, media_format, spans_for):
        done = World.cut(w, data, media_format, spans_for)
        if change == "deleted":
            w.data["recordings"][0]["deletion_pending"] = True
        elif change == "another chunk":
            w.data["recordings"][0] = _recording(completed_at=_iso(101))
        else:
            w.data[record.FIELD] = {**w.state, "id": "y"}
        return done

    w.job.cut = cut
    await w.run()
    assert w.original_is_whole() and not [k for k in w.storage.blobs if "silenced-" in k]
    w.job.cut = w.cut
    await w.run(later=timedelta(hours=1))
    if change == "deleted":
        assert (w.state["state"], w.state["reason"]) == ("failed", "recording_deleted") and record.TIMES not in w.data
    else:
        assert w.state["state"] == "done"


async def test_a_deleted_meeting_is_left_alone():
    w = World()
    w.data["artifact_deletion"] = {"state": "pending"}
    await w.run()
    assert not w.asked and w.original_is_whole()


async def test_a_planned_cut_is_not_made():
    w = World(state="planned")
    await w.run()
    assert not w.asked and w.original_is_whole()
