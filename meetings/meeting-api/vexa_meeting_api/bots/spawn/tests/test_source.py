"""Which source a bot uses."""
import pytest

from vexa_meeting_api.bots.spawn import admission_queue, request_bot
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.invocation import build_invocation
from vexa_meeting_api.bots.spawn.source import SourceRefused, read_source
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest, may_queue
from vexa_meeting_api.bots.spawn.tests.bots_client import (
    HEADERS, SECRET, USER, bots_client, spawn_env, spawned_invocation)

SOURCES = {"jitsi_bridge": "jitsi"}


def _invocation(**more):
    return build_invocation(meeting_id=1, platform="jitsi", meeting_url="https://meet.example.org/weekly", bot_name="Vexa",
                            token="t", native_meeting_id="1", connection_id="c", redis_url="redis://r", **more)


@pytest.mark.parametrize("value", [None, "browser"])
def test_the_browser_bot_stays_the_default(value):
    assert read_source(value, "jitsi", SOURCES) is None


def test_a_source_of_this_platform_is_taken():
    assert read_source("jitsi_bridge", "jitsi", SOURCES) == "jitsi_bridge"


@pytest.mark.parametrize("platform, sources", [("teams", SOURCES), ("jitsi", {})])
def test_an_official_source_that_cannot_be_used_is_refused(platform, sources):
    with pytest.raises(SourceRefused):
        read_source("jitsi_bridge", platform, sources)


@pytest.mark.parametrize("value", ["secret-looking-word", "", 7, ["jitsi_bridge"], {"kind": "jitsi_bridge"}])
def test_a_value_that_names_no_official_source_is_ignored_and_not_written_down(value, caplog):
    caplog.set_level("INFO")
    assert read_source(value, "jitsi", SOURCES) is None
    assert "is ignored" in caplog.text and "secret-looking-word" not in caplog.text


def test_a_start_with_a_source_of_the_callers_own_still_sends_a_browser_bot(monkeypatch):
    spawn_env(monkeypatch)
    runtime = FakeRuntimeClient()
    sent = bots_client(runtime=runtime).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "abc-defg-hij", "source": "my-own-label"})
    assert sent.status_code == 201, sent.text
    assert "source" not in spawned_invocation(runtime)


def test_a_launch_without_a_source_is_as_before():
    assert "source" not in _invocation()
    assert _invocation(source=None) == _invocation()


def test_the_launch_names_the_source_and_its_grant():
    source = {"kind": "jitsi_bridge", "grant": {"signature": "s"}}
    assert _invocation(source=source)["source"] == source


def test_a_start_with_an_official_source_never_waits_in_the_queue(monkeypatch):
    monkeypatch.setattr(admission_queue, "enabled", lambda _: True)
    asked = dict(user_id=1, platform="jitsi", native_meeting_id="1", key_id=1, queue_when_full=True)
    assert may_queue(SpawnRequest(**asked), {})
    assert not may_queue(SpawnRequest(**asked, source={"kind": "jitsi_bridge"}), {})


def test_an_official_source_opens_no_browser():
    ask = SpawnRequest(user_id=1, platform="jitsi", native_meeting_id="1", recording_enabled=True,
                       source={"kind": "jitsi_bridge"})
    assert ask.no_browser and ask.own_login and not ask.no_page
    assert ask.checked().recording_enabled is False
    assert not SpawnRequest(user_id=1, platform="jitsi", native_meeting_id="1").no_browser


async def test_the_row_says_which_source_the_run_used_and_never_its_grant(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    asked = dict(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", redis_url="redis://r",
                 meeting_api_url="http://meeting-api:8080", token_secret=SECRET)
    first = await request_bot(repo, runtime, **asked, source={"kind": "invented", "grant": {"token": "one-meeting"}})
    row = await repo.get_meeting(first["id"])
    assert row["data"]["source"] == "invented" and "one-meeting" not in str(row)
    repo.set_status(first["id"], "completed")
    again = await request_bot(repo, runtime, **asked, continue_meeting=True)
    assert again["id"] == first["id"] and not (await repo.get_meeting(first["id"]))["data"].get("source")
