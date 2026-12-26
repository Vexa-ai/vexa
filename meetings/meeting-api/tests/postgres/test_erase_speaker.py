"""Taking one person's words out over a real Postgres: the rows, the row lock, and a writer that comes at that moment."""
from __future__ import annotations

import asyncio

import pytest

from tests.postgres.test_legal_hold import USER, db, every_hold, pytestmark  # noqa: F401 — the fixture and its skip
from vexa_meeting_api.meeting.retention.hold import LegalHoldActive
from vexa_meeting_api.outputs.transcripts.ports import SPEAKERS_ERASED_FIELD

LATE = [{"segment_id": "late", "start": 5, "end": 6, "text": "late words", "speaker": "Ann", "language": "en"}]


async def _meeting(db, status="completed", **data) -> int:  # noqa: F811
    mid = await db.meeting(status, **data)
    for sid, speaker, source in (("a1", "Ann", "audio"), ("a2", "Zoe\u0308", "audio"), ("b1", "Bob", "audio"),
                                 ("chat:1", "Ann", "chat")):
        await db.sql("INSERT INTO transcriptions (meeting_id, start_time, end_time, text, segment_id, speaker, source) "
                     "VALUES (:m, 1, 2, 'said', :s, :who, :src)", m=mid, s=sid, who=speaker, src=source)
    return mid


async def _erase(db, mid, name="Ann", *, user=USER, everyone=False, run=None, account=False):  # noqa: F811
    return await db.store.erase_speaker(user, mid, name, all_with_this_name=everyone, run=run or {}, versions={},
                                        version_segments=0, scrubbed_before=False, account=account)


async def _ids(db, mid) -> set:  # noqa: F811
    return {r[0] for r in await db.sql("SELECT segment_id FROM transcriptions WHERE meeting_id = :m", m=mid)}


async def test_only_that_persons_rows_of_that_meeting_go(db):  # noqa: F811
    mid, other = await _meeting(db), await _meeting(db)
    assert (await db.store.begin_speaker_erase(USER, mid, "Ann", all_with_this_name=False)) == {"run": {}}
    done = await _erase(db, mid)
    assert (done["segments"], done["chat_messages"], set(done["segment_ids"])) == (1, 1, {"a1", "chat:1"})
    assert done["segments_without_speaker"] == 1 and done["marked"]
    assert await _ids(db, mid) == {"s1", "a2", "b1"} and len(await _ids(db, other)) == 5
    assert await db.store.speaker_was_erased(mid) and not await db.store.speaker_was_erased(other)

    again = await _erase(db, mid)
    assert again["segments"] == again["chat_messages"] == 0 and again["segment_ids"] == []
    assert (await _erase(db, mid, "Zo\u00eb"))["segments"] == 1


async def test_the_name_leaves_the_row_and_is_not_kept_in_the_mark(db):  # noqa: F811
    mid = await _meeting(db, participants=[{"name": "Ann"}, {"name": "Bob"}], retained_context={
        "participants": [{"participant_key": "p1", "display_name": "Ann"}],
        "speaker_events": [{"participant_key": "p1"}]})
    await _erase(db, mid)
    data = (await db.sql("SELECT data FROM meetings WHERE id = :m", m=mid))[0][0]
    assert "Ann" not in repr(data) and data["participants"] == [{"name": "Bob"}]
    assert set(data[SPEAKERS_ERASED_FIELD][0]) == {"at", "segments"}


async def test_another_accounts_meeting_and_a_running_one_are_refused(db):  # noqa: F811
    mid, live = await _meeting(db), await _meeting(db, "active")
    assert await _erase(db, mid, user=USER + 1) == {"refused": "not_found"}
    assert await _erase(db, 10**6) == {"refused": "not_found"}
    assert await _erase(db, live) == {"refused": "not_completed"}
    assert await _erase(db, mid, run={"id": "r1"}) == {"refused": "changed"}
    assert len(await _ids(db, mid)) == len(await _ids(db, live)) == 5


async def test_a_rooms_meeting_is_reached_for_the_account_and_not_by_the_payer_as_owner(db):  # noqa: F811
    mid = await _meeting(db, room_principal={"principal": 90, "principal_workspace": "ws_1"})
    assert await _erase(db, mid) == {"refused": "not_found"}
    assert await _erase(db, mid, user=USER + 1, account=True) == {"refused": "not_found"}
    assert (await db.store.begin_speaker_erase(USER, mid, "Ann", all_with_this_name=True, account=True)) == {"run": {}}
    assert (await _erase(db, mid, account=True))["segments"] == 1 and "a1" not in await _ids(db, mid)


async def test_a_silencing_is_kept_with_the_words_and_changed_under_the_row_lock(db):  # noqa: F811
    from datetime import datetime, timezone

    from vexa_meeting_api.outputs.silence import record

    t0 = 1_790_000_000
    mid = await db.meeting(recordings=[{
        "id": 5, "user_id": USER, "session_uid": "s", "status": "completed",
        "completed_at": datetime.fromtimestamp(t0 + 60, timezone.utc).isoformat(),
        "media_files": [{"type": "audio", "format": "webm", "storage_backend": "s3", "capture_started_at_ms": t0 * 1000,
                         "storage_path": f"recordings/{USER}/5/s/audio/000000.webm"}]}])
    await db.sql("DELETE FROM transcriptions WHERE meeting_id = :m", m=mid)
    for sid, who, start in (("a1", "Ann", 10), ("b1", "Bob", 30)):
        await db.sql("INSERT INTO transcriptions (meeting_id, start_time, end_time, text, segment_id, speaker, source) "
                     "VALUES (:m, :a, :b, 'said', :s, :who, 'audio')", m=mid, a=t0 + start, b=t0 + start + 5, s=sid, who=who)
    begun = await db.store.begin_speaker_erase(USER, mid, "Ann", all_with_this_name=False,
                                               silence={"store": "s3", "earlier": []})
    assert await db.store.find_silencings() == [], "the words are still there"
    done = await db.store.erase_speaker(USER, mid, "Ann", all_with_this_name=False, run={}, versions={},
                                        version_segments=0, scrubbed_before=False, silencing=begun["silencing"])
    assert done["silencing"]["state"] == "waiting" and await _ids(db, mid) == {"b1"}
    assert await db.store.find_silencings() == [mid]

    step = await db.store.change_silencing(mid, lambda data: record.begun(data, datetime.now(timezone.utc)))
    assert step["times"]["doubt"] == [[10_000, 15_001]] and step["times"]["others"] == [[30_000, 35_001]]
    swap = lambda data: record.swapped(  # noqa: E731
        data, datetime.now(timezone.utc), step["silencing"], before=step["recording"], media={"storage_path": "new"},
        silenced_ms=55_000, others_words_ms=0)
    await db.hold("meeting", mid)
    with pytest.raises(LegalHoldActive):
        await db.store.change_silencing(mid, swap, destroys=True)
    assert await db.store.change_silencing(mid, swap) is True
    data = (await db.sql("SELECT data FROM meetings WHERE id = :m", m=mid))[0][0]
    assert record.TIMES not in data and data[record.FIELD]["state"] == "removing"
    assert data["recordings"][0]["media_files"][0]["storage_path"] == "new"
    assert await db.store.change_silencing(10**6, swap) is None


@every_hold
async def test_a_hold_refuses_it(db, scope, target):  # noqa: F811
    mid = await _meeting(db)
    await db.hold(scope, target or mid)
    with pytest.raises(LegalHoldActive):
        await db.store.begin_speaker_erase(USER, mid, "Ann", all_with_this_name=False)
    with pytest.raises(LegalHoldActive):
        await _erase(db, mid)
    assert len(await _ids(db, mid)) == 5


async def test_a_late_batch_is_not_stored(db):  # noqa: F811
    mid = await _meeting(db)
    assert await db.store.upsert_segments(mid, LATE) is True
    await _erase(db, mid)
    assert await db.store.upsert_segments(mid, LATE) is False
    assert "late" not in await _ids(db, mid)


async def test_a_batch_that_waits_for_the_erase_is_not_stored(db):  # noqa: F811
    """The writer asks for the row while an erase holds it, and reads it as the erase left it."""
    from sqlalchemy import text

    mid = await _meeting(db)
    async with db._session_factory() as erasing:
        await erasing.execute(text("SELECT id FROM meetings WHERE id = :m FOR UPDATE"), {"m": mid})
        writer = asyncio.create_task(db.store.upsert_segments(mid, LATE))
        await asyncio.sleep(0.3)
        assert not writer.done()
        await erasing.execute(text("UPDATE meetings SET data = data || CAST(:d AS jsonb) WHERE id = :m"),
                              {"m": mid, "d": '{"speakers_erased": [{"at": "now", "segments": 1}]}'})
        await erasing.commit()
    assert await asyncio.wait_for(writer, 5) is False
    assert "late" not in await _ids(db, mid)


async def test_who_asked_to_be_left_out_is_kept_until_it_is_done(db):  # noqa: F811
    mid = await _meeting(db, "active", retained_context={"participants": [{"display_name": "ANN"}]})
    await db.store.remember_refusal(mid, "ann")
    await db.store.remember_refusal(mid, "Ann")
    await db.store.remember_refusal(10**6, "Ann")
    assert mid in await db.store.refusals_noted(search=True)
    asked = await db.store.refusals_of(mid)
    assert (asked["user_id"], asked["status"], asked["names"]) == (USER, "active", ["ann"])
    assert asked["seen"] >= {"Ann", "Bob", "ANN"}
    await db.store.forget_refusal(mid, "ann")
    await db.store.refusals_settled(mid)
    assert mid not in await db.store.refusals_noted(search=True)
    assert await db.store.refusals_of(10**6) is None


async def test_a_search_after_the_erase_finds_nothing_of_that_person(db):  # noqa: F811
    mid = await db.meeting("completed")
    for sid, speaker, text in (("a1", "Ann", "the pineapple budget"), ("b1", "Bob", "the pineapple contract")):
        await db.sql("INSERT INTO transcriptions (meeting_id, start_time, end_time, text, segment_id, speaker, source) "
                     "VALUES (:m, 1, 2, :t, :s, :who, 'audio')", m=mid, t=text, s=sid, who=speaker)
    assert len(await db.store.search_transcripts(USER, "pineapple")) == 2
    await db.store.begin_speaker_erase(USER, mid, "Ann", all_with_this_name=False)
    await _erase(db, mid)
    hits = await db.store.search_transcripts(USER, "pineapple")
    assert [h["speaker"] for h in hits] == ["Bob"] and "budget" not in repr(hits)
