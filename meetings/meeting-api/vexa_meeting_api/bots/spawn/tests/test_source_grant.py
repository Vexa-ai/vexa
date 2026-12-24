"""An official source is prepared for one meeting, and hears once that the meeting is over."""
from __future__ import annotations

import json

import pytest

from vexa_meeting_api.bots.spawn import request_bot, SpawnFailed
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn import source as source_module
from vexa_meeting_api.bots.spawn.source import SourceGrant, SourceGrantFailed
from vexa_meeting_api.bots.spawn.steps import forget_source
from vexa_meeting_api.bots.spawn.steps.source_grant import KEEP_KEY
from vexa_meeting_api.bots.spawn.tests.bots_client import SECRET, USER
from vexa_meeting_api.meeting.record.projection import project_response_data

KIND = "invented_source"


class Source:
    def __init__(self, *, fails=None, forget_fails=False):
        self.fails, self.forget_fails, self.asked, self.forgotten = fails, forget_fails, [], []

    async def make(self, ask):
        self.asked.append(ask)
        if self.fails:
            raise self.fails
        return SourceGrant(grant={"token": "one-meeting-token"}, keep={"identity": "id-1"})

    async def forget(self, keep):
        self.forgotten.append(dict(keep))
        if self.forget_fails:
            raise RuntimeError("the platform is away")


@pytest.fixture(autouse=True)
def stt(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")


async def start(repo, runtime, source, *, named=True, grant=None):
    return await request_bot(
        repo, runtime, user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", bot_name="Vexa",
        redis_url="redis://r", meeting_api_url="http://meeting-api:8080", token_secret=SECRET,
        source={"kind": KIND, **({"grant": grant} if grant else {})} if named else None,
        source_grants={KIND: source})


def launched(runtime):
    return json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])


async def test_the_grant_goes_to_the_bot_and_only_the_mark_to_the_row():
    repo, runtime, source = InMemoryMeetingRepo(), FakeRuntimeClient(), Source()
    meeting = await start(repo, runtime, source)
    assert launched(runtime)["source"] == {"kind": KIND, "grant": {"token": "one-meeting-token"}}
    assert source.asked[0].meeting_id == meeting["id"]
    row = await repo.get_meeting(meeting["id"])
    assert row["data"][KEEP_KEY] == {"kind": KIND, "run": source.asked[0].session_uid, "keep": {"identity": "id-1"}}
    assert "one-meeting-token" not in json.dumps(row, default=str)
    assert KEEP_KEY not in json.dumps(meeting, default=str)
    assert KEEP_KEY not in project_response_data(row["data"], viewer_is_owner=True)


async def test_without_a_source_nothing_is_prepared():
    repo, runtime, source = InMemoryMeetingRepo(), FakeRuntimeClient(), Source()
    await start(repo, runtime, source, named=False)
    assert source.asked == [] and "source" not in launched(runtime)


async def test_a_grant_already_in_hand_is_used_as_it_is():
    repo, runtime, source = InMemoryMeetingRepo(), FakeRuntimeClient(), Source()
    await start(repo, runtime, source, grant={"stream": "s"})
    assert source.asked == [] and launched(runtime)["source"]["grant"] == {"stream": "s"}


@pytest.mark.parametrize("error, code", [
    (SourceGrantFailed("host_said_no"), "host_said_no"),
    (SourceGrantFailed("Token abc is wrong"), "source_not_ready"),
    (RuntimeError("answer with a secret"), "source_not_ready"),
])
async def test_a_source_that_is_not_ready_starts_no_bot(error, code):
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    with pytest.raises(SourceGrantFailed) as failed:
        await start(repo, runtime, Source(fails=error))
    assert failed.value.code == code and runtime.specs == []
    row = next(iter(repo._meetings.values()))
    assert row["status"] == "failed"
    assert "secret" not in json.dumps(row, default=str) and "abc is" not in json.dumps(row, default=str)


async def test_a_failed_launch_tells_the_source():
    repo, source = InMemoryMeetingRepo(), Source()

    class Refuses(FakeRuntimeClient):
        async def create_workload(self, spec):
            raise SpawnFailed(reference=spec["workloadId"])

    with pytest.raises(SpawnFailed):
        await start(repo, Refuses(), source)
    assert source.forgotten == [{"identity": "id-1"}]


@pytest.mark.parametrize("forget_fails", [False, True])
async def test_the_end_tells_the_source_once(forget_fails):
    repo, source = InMemoryMeetingRepo(), Source(forget_fails=forget_fails)
    meeting = await start(repo, FakeRuntimeClient(), source)
    row = await forget_source(repo, {KIND: source}, await repo.get_meeting(meeting["id"]), run=source.asked[0].session_uid)
    assert KEEP_KEY not in row["data"]
    await forget_source(repo, {KIND: source}, await repo.get_meeting(meeting["id"]), run=source.asked[0].session_uid)
    assert source.forgotten == [{"identity": "id-1"}]


async def test_the_mark_of_a_newer_run_stays_when_an_older_one_ends():
    repo, source = InMemoryMeetingRepo(), Source()
    meeting = await start(repo, FakeRuntimeClient(), source)
    ended = json.loads(json.dumps(await repo.get_meeting(meeting["id"]), default=str))
    newer = {"kind": KIND, "run": "newer", "keep": {"identity": "id-2"}}
    await repo.merge_meeting_data(meeting["id"], {KEEP_KEY: newer})
    await forget_source(repo, {KIND: source}, ended, run=source.asked[0].session_uid)
    await forget_source(repo, {KIND: source}, await repo.get_meeting(meeting["id"]), run=source.asked[0].session_uid)
    assert source.forgotten == [{"identity": "id-1"}]
    assert (await repo.get_meeting(meeting["id"]))["data"][KEEP_KEY] == newer


async def test_a_row_without_a_source_is_left_alone():
    row = {"id": 1, "data": {"title": "x"}}
    assert await forget_source(None, {}, row, run="any") is row


def test_a_deployment_offers_only_what_it_can_prepare(monkeypatch):
    monkeypatch.setattr(source_module, "OFFICIAL_SOURCES", {"one": "zoom", "two": "teams"})
    assert source_module.offered({"two": object()}) == {"two": "teams"}
    assert source_module.offered(None) == {}
