"""The mark that keeps a tape: set by the service for a call that ended with a fault, and by an admin."""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.spawn import mint_meeting_token
from vexa_meeting_api.machinery.read_log.tests.test_raw_copy import ADMIN, LIST, _world
from vexa_meeting_api.machinery.read_log.tests.whole_app import MEETING, OWNER, STRANGER
from vexa_meeting_api.outputs.recordings import SIGNAL_PROMOTED_MARKER, build_router, signal_tape_prefix
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
from vexa_meeting_api.outputs.recordings.signal_tape_marks import fault_of

MARK = f"{LIST}/sess/mark"


def _inside(minutes):
    return [{"to": "active", "timestamp": "2027-01-01T10:00:00Z"},
            {"to": "completed", "timestamp": f"2027-01-01T10:{minutes:02d}:00Z"}]


LONG = {"status_transition": _inside(5)}


@pytest.mark.parametrize("status, data, words, why", (
    ("completed", LONG, False, "no_words"),
    ("completed", LONG, True, None),
    ("completed", {"status_transition": _inside(4)}, False, None),
    ("completed", {**LONG, "transcribe_enabled": False, "stt_fault": {"kind": "x"}}, False, None),
    ("completed", {}, False, None),
    ("completed", {**LONG, "stt_fault": {"kind": "x"}}, True, "words_missing"),
    ("completed", {**LONG, "transcript_gaps": [{"start": 0, "end": 6}, {"start": 9, "end": 13}]}, True, "words_missing"),
    ("completed", {**LONG, "transcript_gaps": [{"start": 0, "end": 9}]}, True, None),
    ("completed", {**LONG, "stt_fault": {"kind": "x"}, "completion_history": [{}]}, True, None),
    ("completed", {**LONG, "completion_reason": "max_bot_time_exceeded"}, True, "cut_off"),
    ("completed", {**LONG, "completion_reason": "evicted"}, True, None),
    ("failed", {"completion_reason": "awaiting_admission_timeout"}, False, "not_let_in"),
    ("failed", {"completion_reason": "awaiting_admission_rejected"}, False, None),
    ("failed", {"completion_reason": "join_failure"}, False, "ended_badly"),
    ("failed", {"completion_reason": "join_failure", "stop_requested": True}, False, None),
    ("failed", {}, False, "ended_badly"),
    ("active", LONG, False, None),
))
def test_what_counts_as_a_fault(status, data, words, why):
    assert fault_of(status=status, data=data, words=words) == why


def _upload(repo, storage, *, days, part="captured-signal"):
    app = FastAPI()
    app.include_router(build_router(repo, storage, token_secret="s", tape_fault_days=days))
    token = mint_meeting_token(1, 7, "google_meet", "abc", secret="s", session_uid="sess")
    return TestClient(app).post(
        "/internal/recordings/upload", headers={"Authorization": f"Bearer {token}"},
        files={"file": ("x", b"{}", "application/x-ndjson")},
        data={"metadata": json.dumps({"session_uid": "sess", "media_type": "signal", "part": part, "format": "jsonl"})})


def _call(status="failed", data=None):
    repo, storage = InMemoryRecordingRepo(), InMemoryStorage()
    repo.seed(meeting_id=1, user_id=7, session_uid="sess", status=status, data=data or {})
    return repo, storage, signal_tape_prefix(user_id=7, meeting_id=1, session_uid="sess") + SIGNAL_PROMOTED_MARKER


def test_the_tape_of_a_faulty_call_is_marked_as_it_arrives_and_the_mark_names_nobody():
    repo, storage, key = _call()
    assert _upload(repo, storage, days=30).status_code == 200
    mark = json.loads(storage.blobs[key])
    assert set(mark) == {"why", "until", "by"} and (mark["why"], mark["by"]) == ("ended_badly", "service")
    storage.blobs[key] = b""                                             # a later part leaves the mark that is there
    _upload(repo, storage, days=30, part="stt")
    assert storage.blobs[key] == b""


def test_nothing_is_marked_without_the_setting_or_a_fault_or_while_the_call_runs_or_for_an_earlier_bot():
    for days, status in ((None, "failed"), (30, "completed"), (30, "active")):
        repo, storage, key = _call(status)
        assert _upload(repo, storage, days=days).status_code == 200 and key not in storage.blobs
    repo, storage, key = _call()
    repo.seed(meeting_id=1, user_id=7, session_uid="next")
    assert _upload(repo, storage, days=30).status_code == 200 and key not in storage.blobs


def test_a_mark_that_cannot_be_set_does_not_fail_the_upload(monkeypatch, capsys):
    repo, storage, key = _call()

    async def down(session_uid):
        raise OSError("down")
    monkeypatch.setattr(repo, "how_it_ended", down)
    assert _upload(repo, storage, days=30).status_code == 200 and key not in storage.blobs
    assert "signal_tape_mark_failed" in capsys.readouterr().out


def test_an_admin_marks_a_tape_changes_the_mark_and_takes_it_off(capsys):
    world = _world()
    done = world.ask("PUT", MARK, user=ADMIN, json={"why": "wrong_speaker", "days": 90})
    logged = next(line for line in capsys.readouterr().out.splitlines() if "signal_tape_marked" in line)
    assert f'"admin":{ADMIN}' in logged.replace(" ", "")
    mark = next(blob for key, blob in world.storage.blobs.items() if key.endswith("PROMOTED"))
    assert set(json.loads(mark)) == {"why", "until", "by"}
    assert done.status_code == 200 and done.json()["why"] == "wrong_speaker"
    (tape,) = world.ask("GET", LIST, user=ADMIN).json()["tapes"]
    assert (tape["promoted"], tape["why"], tape["until"]) == (True, "wrong_speaker", done.json()["until"])
    assert world.ask("DELETE", MARK, user=ADMIN).json()["promoted"] is False
    (tape,) = world.ask("GET", LIST, user=ADMIN).json()["tapes"]
    assert (tape["promoted"], tape["why"], tape["until"]) == (False, None, None)
    assert world.written() == []


@pytest.mark.parametrize("body", ({"why": "Ana said no", "days": 9}, {"why": "example"}, {"why": "example", "days": 0},
                                  {"why": "example", "days": 367}, {"why": "example", "days": 9, "note": "x"}))
def test_a_mark_takes_a_known_reason_and_an_end_within_a_year_and_nothing_else(body):
    assert _world().ask("PUT", MARK, user=ADMIN, json=body).status_code == 422


def test_nobody_else_marks_one_and_only_a_tape_that_is_there_is_marked():
    world, body = _world(), {"why": "example", "days": 9}
    before = dict(world.storage.blobs)
    for user in (OWNER, STRANGER):
        assert world.ask("PUT", MARK, user=user, json=body).status_code == 403
        assert world.ask("DELETE", MARK, user=user).status_code == 403
    for path in (f"{LIST}/other/mark", "/meetings/999/signal-tapes/sess/mark"):
        assert world.ask("PUT", path, user=ADMIN, json=body).status_code == 404
        assert world.ask("DELETE", path, user=ADMIN).status_code == 404
    assert world.storage.blobs == before


def test_a_meeting_deleted_meanwhile_gets_no_mark():
    from vexa_meeting_api.outputs.recordings.errors import SessionNotFound
    from vexa_meeting_api.outputs.recordings.signal_tape_marks import set_mark

    repo, storage, key = _call()
    repo.erase(1)
    with pytest.raises(SessionNotFound):
        asyncio.run(set_mark(repo, storage, user_id=7, meeting_id=1, session_uid="sess", why="example", days=1, by="admin"))
    assert storage.blobs == {}


def test_a_mark_is_not_kept_on_a_tape_that_went_meanwhile():
    repo, storage, key = _call()
    from vexa_meeting_api.outputs.recordings.errors import SessionNotFound
    from vexa_meeting_api.outputs.recordings.signal_tape_marks import set_mark
    with pytest.raises(SessionNotFound):
        asyncio.run(set_mark(repo, storage, user_id=7, meeting_id=1, session_uid="sess", why="example", days=3, by="admin"))
    assert key not in storage.blobs


def test_a_store_that_does_not_say_whether_a_tape_is_marked_keeps_it():
    from vexa_meeting_api.outputs.recordings.signal_tape_budget import sweep_signal_tapes

    class Down(InMemoryStorage):
        async def list(self, prefix):
            raise RuntimeError("storage is down")

    storage = Down()
    asyncio.run(storage.upload("signal/7/1/sess/captured-signal.jsonl", b"x" * 9, content_type="x"))
    counts = asyncio.run(sweep_signal_tapes(storage, deleting=InMemoryRecordingRepo().deleting, budget_bytes=1,
                                            min_age_s=0, now=9e9))
    assert counts["evicted"] == 0 and storage.blobs
