"""The language a meeting bot transcribes in (transcription-language.v1), meeting-api's half.

Three things are pinned here:

  * THE READING — every golden of the sealed contract is accepted or refused here exactly as the
    contract's own validate.mjs decides, so meeting-api, identity and the contract agree;
  * THE TIERS — on every spawn path meeting-api serves (POST /bots, which the API, the terminal, the
    MCP and the invite-by-email flow all call, and the calendar sweep, which calls request_bot
    directly), the bot's invocation and the stored meeting carry the first tier that is set:
    meeting, then the person's default, then the deployment's, then auto;
  * THE LIVE CHANGE — PUT /bots/{platform}/{native}/config reaches the running bot as an acts.v1
    `reconfigure`, only the meeting's owner or an owner/contributor of its workspace may send it,
    and the stored setting changes only when a bot received it.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn import build_router
from vexa_meeting_api.bots.spawn import bot_context
from vexa_meeting_api.bots import transcription_language as tlang
from vexa_meeting_api.bots.spawn.auto_join.sweep import auto_join_tick
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.doors.outbound.workspace_roles import RoleUnavailable

USER = 7
URL = "https://meet.google.com/abc-defg-hij"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    monkeypatch.delenv(tlang.ENV_LANGUAGE, raising=False)
    monkeypatch.delenv(tlang.ENV_ALLOWED, raising=False)


# ── the reading: the contract's goldens ────────────────────────────────────────────────────────────

def _golden_dir() -> Path:
    rel = Path("meetings") / "shared" / "contracts" / "transcription-language.v1" / "golden"
    for parent in Path(__file__).resolve().parents:
        if (parent / rel).is_dir():
            return parent / rel
    raise FileNotFoundError(str(rel))


def _read(shape: str, value):
    """Run one golden through the reading meeting-api applies to that shape."""
    if shape == "SpawnFields":
        return tlang.spawn_tier(value.get("language"), value.get("allowed_languages"))
    if shape == "ConfigUpdate":
        return tlang.config_update(value)
    if shape == "DeploymentDefault":
        return tlang.deployment_tier(value)
    if shape in ("LanguageSetting", "UserPreference", "UserPreferenceUpdate"):
        return tlang.spawn_tier(value.get("language") or None, value.get("allowed_languages") or None)
    if shape == "EffectiveSetting":
        return tlang.spawn_tier(value["language"], value["allowed_languages"] or None)
    return None


READ_SHAPES = {"SpawnFields", "ConfigUpdate", "DeploymentDefault", "LanguageSetting",
               "UserPreference", "UserPreferenceUpdate", "EffectiveSetting"}


@pytest.mark.parametrize("path", sorted(_golden_dir().glob("*.json")), ids=lambda p: p.name)
def test_every_golden_is_read_as_the_contract_decides(path):
    doc = json.loads(path.read_text())
    shape = path.name.split(".")[0]
    if shape == "Refused":
        if doc["shape"] not in READ_SHAPES:
            pytest.skip(f"{doc['shape']} is not read by meeting-api")
        with pytest.raises(tlang.LanguageRefused):
            _read(doc["shape"], doc["value"])
    elif shape in READ_SHAPES:
        _read(shape, doc)


def test_precedence_is_whole_setting_and_first_tier_wins():
    meeting = tlang.LanguageSetting("en", ())
    user = tlang.LanguageSetting("de", ("de", "en"))
    deployment = tlang.LanguageSetting(None, ("fr",))
    assert tlang.resolve(meeting, user, deployment) == {
        "language": "en", "allowed_languages": [], "source": "meeting"}
    assert tlang.resolve(None, user, deployment)["source"] == "user"
    assert tlang.resolve(None, None, deployment) == {
        "language": None, "allowed_languages": ["fr"], "source": "deployment"}
    assert tlang.resolve(None, None, None) == {"language": None, "allowed_languages": [], "source": "auto"}


# ── the tiers through POST /bots ───────────────────────────────────────────────────────────────────

def _spawn_client(monkeypatch, context=None):
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()

    async def fetch(_user_id):
        return context or {}

    monkeypatch.setattr(bot_context, "fetch_bot_context", fetch)
    app = FastAPI()
    app.include_router(build_router(repo, runtime))
    return TestClient(app), repo, runtime


def _spawn(client, **body):
    return client.post("/bots", headers={"x-user-id": str(USER)}, json={
        "platform": "google_meet", "native_meeting_id": "abc-defg-hij", "meeting_url": URL, **body})


def _invocation(runtime) -> dict:
    return json.loads(runtime.specs[-1]["env"]["VEXA_BOT_CONFIG"])


def _stored(repo) -> dict:
    return next(iter(repo._meetings.values()))["data"]["transcription_language"]


DE_EN_USER = {"transcription_language": {"language": "de", "allowed_languages": ["de", "en"]}}


def test_the_deployment_default_reaches_the_bot_when_nobody_else_sets_one(monkeypatch):
    monkeypatch.setenv(tlang.ENV_LANGUAGE, "de")
    monkeypatch.setenv(tlang.ENV_ALLOWED, "de,en")
    client, repo, runtime = _spawn_client(monkeypatch)
    r = _spawn(client)
    assert r.status_code == 201, r.text
    inv = _invocation(runtime)
    assert inv["language"] == "de" and inv["allowedLanguages"] == ["de", "en"]
    assert _stored(repo) == {"language": "de", "allowed_languages": ["de", "en"], "source": "deployment"}
    assert r.json()["data"]["transcription_language"]["source"] == "deployment"


def test_the_persons_default_beats_the_deployments(monkeypatch):
    monkeypatch.setenv(tlang.ENV_LANGUAGE, "fr")
    client, repo, runtime = _spawn_client(monkeypatch, context=DE_EN_USER)
    assert _spawn(client).status_code == 201
    inv = _invocation(runtime)
    assert inv["language"] == "de" and inv["allowedLanguages"] == ["de", "en"]
    assert _stored(repo)["source"] == "user"


def test_the_meeting_beats_both_and_does_not_inherit_a_lower_tiers_list(monkeypatch):
    monkeypatch.setenv(tlang.ENV_ALLOWED, "de,en")
    client, repo, runtime = _spawn_client(monkeypatch, context=DE_EN_USER)
    assert _spawn(client, language="en").status_code == 201
    inv = _invocation(runtime)
    assert inv["language"] == "en" and "allowedLanguages" not in inv
    assert _stored(repo) == {"language": "en", "allowed_languages": [], "source": "meeting"}


def test_auto_on_the_request_overrides_every_default(monkeypatch):
    monkeypatch.setenv(tlang.ENV_LANGUAGE, "de")
    client, repo, runtime = _spawn_client(monkeypatch, context=DE_EN_USER)
    assert _spawn(client, language="auto").status_code == 201
    inv = _invocation(runtime)
    assert "language" not in inv and "allowedLanguages" not in inv
    assert _stored(repo)["source"] == "meeting"


def test_allowed_languages_on_the_request_reach_the_bot(monkeypatch):
    client, repo, runtime = _spawn_client(monkeypatch)
    assert _spawn(client, allowed_languages=["de", "en"]).status_code == 201
    assert _invocation(runtime)["allowedLanguages"] == ["de", "en"]


def test_nothing_set_anywhere_is_auto(monkeypatch):
    client, repo, runtime = _spawn_client(monkeypatch)
    assert _spawn(client).status_code == 201
    assert "language" not in _invocation(runtime)
    assert _stored(repo)["source"] == "auto"


@pytest.mark.parametrize("body", [
    {"language": "German", "allowed_languages": ["de"]},
    {"allowed_languages": "de,en"},
    {"language": "fr", "allowed_languages": ["de", "en"]},
    {"allowed_languages": ["de", "de"]},
    {"language": "auto", "allowed_languages": ["de"]},
])
def test_a_refused_language_is_a_422_before_any_row_or_bot(monkeypatch, body):
    client, repo, runtime = _spawn_client(monkeypatch)
    r = _spawn(client, **body)
    assert r.status_code == 422, r.text
    assert not repo._meetings and not runtime.specs


# ── 0.12 request shapes on POST /bots (prod compatibility) ─────────────────────────────────────────
# 0.12.28 forwarded `language` to the bot untouched, so these were accepted; 0.13 must accept them too
# and give the bot the code they name.

@pytest.mark.parametrize("sent,code", [
    ("en", "en"), ("en-US", "en"), ("en_GB", "en"), ("EN", "en"), ("De", "de"), ("pt-BR", "pt"),
    ("English", "en"), ("german", "de"), ("Portuguese", "pt"), ("iw", "he"), ("zh-Hant-TW", "zh"),
])
def test_a_0_12_language_value_spawns_with_the_code_it_names(monkeypatch, sent, code):
    client, repo, runtime = _spawn_client(monkeypatch)
    r = _spawn(client, language=sent)
    assert r.status_code == 201, r.text
    assert _invocation(runtime)["language"] == code
    assert _stored(repo) == {"language": code, "allowed_languages": [], "source": "meeting"}


@pytest.mark.parametrize("sent", ["AUTO", "Auto"])
def test_a_0_12_auto_in_any_case_is_auto(monkeypatch, sent):
    client, repo, _ = _spawn_client(monkeypatch)
    assert _spawn(client, language=sent).status_code == 201
    assert _stored(repo)["source"] == "meeting" and _stored(repo)["language"] is None


def test_a_0_12_language_value_naming_nothing_spawns_on_the_lower_tiers(monkeypatch):
    client, repo, runtime = _spawn_client(monkeypatch, context=DE_EN_USER)
    r = _spawn(client, language="Klingon (Qo'noS)")
    assert r.status_code == 201, r.text
    assert _stored(repo)["source"] == "user"


def test_the_legacy_reading_never_applies_with_allowed_languages():
    assert tlang.legacy_spawn_language("en-US", ["en"]) == ("en-US", None)
    with pytest.raises(tlang.LanguageRefused):
        tlang.spawn_tier(*tlang.legacy_spawn_language("en-US", ["en"]))


def test_an_unreadable_stored_default_does_not_stop_the_spawn(monkeypatch):
    client, repo, runtime = _spawn_client(
        monkeypatch, context={"transcription_language": {"language": "German", "allowed_languages": []}})
    assert _spawn(client).status_code == 201
    assert _stored(repo)["source"] == "auto"


# ── the calendar sweep (request_bot called directly) ───────────────────────────────────────────────

def test_the_calendar_sweep_applies_the_persons_and_the_deployments_defaults(monkeypatch):
    now = datetime(2026, 10, 11, 10, 0, tzinfo=timezone.utc)

    async def run(context):
        repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
        repo._meetings[1] = {
            "id": 1, "user_id": USER, "platform": "google_meet", "native_meeting_id": "abc-defg-hij",
            "platform_specific_id": "abc-defg-hij", "status": "scheduled", "bot_container_id": None,
            "start_time": None, "end_time": None, "created_at": "x", "updated_at": "x",
            "data": {"title": "t", "auto_join": True, "scheduled_at": now.isoformat(),
                     "constructed_meeting_url": URL},
        }

        async def fetch(_uid):
            return context

        monkeypatch.setattr(bot_context, "fetch_bot_context", fetch)
        counters = await auto_join_tick(repo, runtime, now=now,
                                        token_secret="s", redis_url="redis://r", allow_uncapped=True)
        assert counters["spawned"] == 1
        return _invocation(runtime), repo._meetings[1]["data"]["transcription_language"]

    monkeypatch.setenv(tlang.ENV_LANGUAGE, "de")
    inv, stored = asyncio.run(run({}))
    assert inv["language"] == "de" and stored["source"] == "deployment"
    inv, stored = asyncio.run(run(DE_EN_USER))
    assert inv["allowedLanguages"] == ["de", "en"] and stored["source"] == "user"


# ── the deployment default at boot ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("env", [
    {tlang.ENV_LANGUAGE: "German"},
    {tlang.ENV_ALLOWED: "de, en"},
    {tlang.ENV_LANGUAGE: "fr", tlang.ENV_ALLOWED: "de,en"},
])
def test_a_refused_deployment_default_stops_the_boot(env):
    from vexa_meeting_api.boot.settings import check_transcription_language
    from vexa_meeting_api.machinery.infra.declared_settings import ConfigError

    with pytest.raises(ConfigError, match="DEFAULT_TRANSCRIPTION"):
        check_transcription_language(env)


def test_a_valid_or_empty_deployment_default_boots():
    from vexa_meeting_api.boot.settings import check_transcription_language

    check_transcription_language({})
    check_transcription_language({tlang.ENV_LANGUAGE: "de", tlang.ENV_ALLOWED: "de,en"})


# ── the live change: PUT /bots/{platform}/{native}/config ──────────────────────────────────────────

class ListeningBus:
    """A command bus where each published channel has `receivers` subscribers."""

    def __init__(self, receivers: int = 1) -> None:
        self.receivers = receivers
        self.published: list[tuple[str, dict]] = []

    async def publish(self, channel: str, message: str) -> int:
        self.published.append((channel, json.loads(message)))
        return self.receivers


class Roles:
    def __init__(self, roles=None, down: bool = False) -> None:
        self.roles = roles or {}
        self.down = down

    async def role_of(self, user_id, workspace_id):
        if self.down:
            raise RoleUnavailable("identity down")
        return self.roles.get((user_id, workspace_id))


OWNER, MEMBER = 7, 8
WS = "ws_team"


def _seed(repo, *, status="active", workspace_id=None, native="abc-defg-hij"):
    data = {"transcription_language": {"language": None, "allowed_languages": [], "source": "auto"}}
    if workspace_id:
        data["workspace_id"] = workspace_id
    m = asyncio.run(repo.create_meeting(user_id=OWNER, platform="google_meet",
                                        native_meeting_id=native, data=data))
    sid = f"sess-{m['id']}"
    asyncio.run(repo.create_session(meeting_id=m["id"], session_uid=sid))
    if status != "requested":
        asyncio.run(repo.update_meeting_status(session_uid=sid, status=status))
    return m["id"]


def _live(bus=None, roles=None):
    repo = InMemoryMeetingRepo()
    bus = bus or ListeningBus()
    app = create_app(meeting_repo=repo, command_publisher=bus, workspace_roles=roles or Roles())
    return TestClient(app), repo, bus


def _put(client, body, user=OWNER, workspaces=None):
    headers = {"x-user-id": str(user)}
    if workspaces:
        headers["x-user-workspaces"] = workspaces
    return client.put("/bots/google_meet/abc-defg-hij/config", headers=headers, json=body)


def test_the_owner_switches_a_running_bot_to_german():
    client, repo, bus = _live()
    mid = _seed(repo)
    r = _put(client, {"language": "de"})
    assert r.status_code == 202, r.text
    assert r.json() == {"meeting_id": mid, "platform": "google_meet", "native_meeting_id": "abc-defg-hij",
                        "transcription_language": {"language": "de", "allowed_languages": [],
                                                   "source": "meeting"}}
    assert bus.published == [(f"bot_commands:meeting:{mid}",
                              {"action": "reconfigure", "language": "de", "allowedLanguages": []})]
    assert repo._meetings[mid]["data"]["transcription_language"]["language"] == "de"


def test_a_change_replaces_the_setting_and_both_nulls_is_auto():
    client, repo, bus = _live()
    mid = _seed(repo)
    assert _put(client, {"allowed_languages": ["de", "en"]}).status_code == 202
    assert bus.published[-1][1] == {"action": "reconfigure", "language": None,
                                    "allowedLanguages": ["de", "en"]}
    assert _put(client, {"language": None, "allowed_languages": None}).status_code == 202
    assert bus.published[-1][1] == {"action": "reconfigure", "language": None, "allowedLanguages": []}
    assert repo._meetings[mid]["data"]["transcription_language"] == {
        "language": None, "allowed_languages": [], "source": "meeting"}


def test_a_workspace_contributor_may_change_it():
    client, repo, bus = _live(roles=Roles({(MEMBER, WS): "contributor"}))
    mid = _seed(repo, workspace_id=WS)
    r = _put(client, {"language": "en"}, user=MEMBER, workspaces=WS)
    assert r.status_code == 202, r.text
    assert bus.published[0][0] == f"bot_commands:meeting:{mid}"


def test_a_workspace_reader_is_refused_and_nothing_is_sent():
    """DENY: a member who may read the meeting may not change how it is transcribed."""
    client, repo, bus = _live(roles=Roles({(MEMBER, WS): "reader"}))
    mid = _seed(repo, workspace_id=WS)
    r = _put(client, {"language": "en"}, user=MEMBER, workspaces=WS)
    assert r.status_code == 403, r.text
    assert "owner or contributor" in r.json()["detail"]
    assert bus.published == []
    assert repo._meetings[mid]["data"]["transcription_language"]["source"] == "auto"


def test_somebody_outside_the_meeting_cannot_see_it():
    """DENY: not the owner, not a member of its workspace — the same 404 as no meeting at all."""
    client, repo, bus = _live(roles=Roles({(MEMBER, "ws_other"): "owner"}))
    _seed(repo, workspace_id=WS)
    assert _put(client, {"language": "en"}, user=MEMBER, workspaces="ws_other").status_code == 404
    assert _put(client, {"language": "en"}, user=MEMBER).status_code == 404
    assert bus.published == []


def test_an_unconfirmable_role_is_a_503_never_a_guess():
    client, repo, bus = _live(roles=Roles(down=True))
    _seed(repo, workspace_id=WS)
    assert _put(client, {"language": "en"}, user=MEMBER, workspaces=WS).status_code == 503
    assert bus.published == []


def test_a_bot_that_is_not_listening_is_a_409_and_nothing_is_stored():
    client, repo, bus = _live(bus=ListeningBus(receivers=0))
    mid = _seed(repo, status="requested")
    r = _put(client, {"language": "de"})
    assert r.status_code == 409, r.text
    assert repo._meetings[mid]["data"]["transcription_language"]["source"] == "auto"


@pytest.mark.parametrize("status", ["needs_help", "needs_human_help"])
def test_a_bot_that_waits_for_help_is_told_the_change(status):
    client, repo, bus = _live()
    mid = _seed(repo, status=status)
    r = _put(client, {"language": "de"})
    assert r.status_code == 202, r.text
    assert bus.published[0][0] == f"bot_commands:meeting:{mid}"


def test_a_stopping_bot_is_not_told_the_change():
    client, repo, bus = _live()
    _seed(repo, status="stopping")
    assert _put(client, {"language": "de"}).status_code == 404
    assert bus.published == []


def test_a_bot_that_waits_for_help_and_was_asked_to_leave_is_not_told_the_change():
    client, repo, bus = _live()
    mid = _seed(repo, status="needs_help")
    repo._meetings[mid]["data"]["stop_requested"] = True
    assert _put(client, {"language": "de"}).status_code == 404
    assert bus.published == []
    assert repo._meetings[mid]["data"]["transcription_language"]["source"] == "auto"


def test_a_failed_store_after_the_bots_changed_is_logged_and_the_other_rows_are_written(capsys):
    client, repo, bus = _live()
    first, second = _seed(repo), _seed(repo)
    merge = repo.merge_meeting_data
    tried: list[int] = []

    async def failing_once(meeting_id, patch, **kw):
        tried.append(meeting_id)
        if len(tried) == 1:
            raise ConnectionError("database gone")
        return await merge(meeting_id, patch, **kw)

    repo.merge_meeting_data = failing_once
    capsys.readouterr()
    r = _put(client, {"language": "de"})
    assert r.status_code == 202, r.text
    assert len(bus.published) == 2
    assert sorted(tried) == sorted([first, second])
    written = [mid for mid in (first, second)
               if repo._meetings[mid]["data"]["transcription_language"]["language"] == "de"]
    assert written == [tried[1]]
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    failed = [line for line in lines if line.get("event") == "bot_language_store_failed"]
    assert len(failed) == 1 and failed[0]["meeting_id"] == str(tried[0])
    changed = [line for line in lines if line.get("event") == "bot_language_changed"]
    assert len(changed) == 1 and changed[0]["fields"]["bots"] == 2 and changed[0]["fields"]["not_stored"] == 1


def test_no_running_bot_is_a_404():
    client, repo, bus = _live()
    _seed(repo, status="completed")
    assert _put(client, {"language": "de"}).status_code == 404
    assert bus.published == []


@pytest.mark.parametrize("body", [
    {}, {"language": "German"}, {"language": "auto"}, {"language": "fr", "allowed_languages": ["de", "en"]},
    {"language": "de", "speaker": "x"}, {"allowed_languages": "de"},
])
def test_a_refused_change_is_a_422_and_nothing_is_sent(body):
    client, repo, bus = _live()
    _seed(repo)
    assert _put(client, body).status_code == 422
    assert bus.published == []


# ── the history tier: a person who set nothing gets the languages they actually speak ─────────────
#
# A real call (2026-10-14) in Russian and English came back with segments tagged pt, de, pl, fr, cs:
# nothing was set, so every short window was detected freely. The person's own recent meetings say
# which languages they speak.

RU_EN_HISTORY = {"ru": 457, "en": 59, "pt": 7, "de": 3, "pl": 3, "fr": 2, "cs": 1}


@pytest.fixture
def history_on(monkeypatch):
    monkeypatch.setenv(tlang.ENV_HISTORY, "on")


def test_history_tier_is_off_by_default_as_on_0_12(monkeypatch):
    """0.12.28 had no history tier: a person who set nothing got the deployment default, then auto.
    `VEXA_LANGUAGE_HISTORY_TIER` unset keeps that, however much history the person has."""
    monkeypatch.delenv(tlang.ENV_HISTORY, raising=False)
    monkeypatch.setenv(tlang.ENV_ALLOWED, "de,en")
    client, repo, runtime = _spawn_client(monkeypatch)
    asked = []
    async def _recent(user_id, meetings=10):
        asked.append(user_id)
        return RU_EN_HISTORY
    repo.recent_transcript_languages = _recent
    assert _spawn(client).status_code == 201
    assert _stored(repo)["source"] == "deployment" and _stored(repo)["allowed_languages"] == ["de", "en"]
    assert asked == []                       # the history is not even read
    client, repo, runtime = _spawn_client(monkeypatch)
    monkeypatch.delenv(tlang.ENV_ALLOWED, raising=False)
    repo.recent_transcript_languages = _recent
    assert _spawn(client).status_code == 201
    assert _stored(repo)["source"] == "auto"


@pytest.mark.parametrize("value,on", [("on", True), ("true", True), ("off", False), ("", False), ("x", False)])
def test_the_history_switch(value, on):
    assert tlang.history_tier_enabled({tlang.ENV_HISTORY: value}) is on


def test_history_restricts_to_the_languages_actually_spoken():
    s = tlang.history_tier(RU_EN_HISTORY)
    assert s is not None and s.language is None and s.allowed_languages == ("ru", "en")


@pytest.mark.parametrize("counts", [None, {}, {"en": 400}, {"ru": 30, "en": 10}, {"xx-1": 900, "en": 5}])
def test_one_language_or_a_thin_history_sets_nothing(counts):
    assert tlang.history_tier(counts) is None


def test_the_persons_history_reaches_the_bot_when_they_set_nothing(monkeypatch, history_on):
    client, repo, runtime = _spawn_client(monkeypatch)
    async def _recent(user_id, meetings=10):
        assert user_id == USER
        return RU_EN_HISTORY
    repo.recent_transcript_languages = _recent
    assert _spawn(client).status_code == 201
    inv = _invocation(runtime)
    assert inv["allowedLanguages"] == ["ru", "en"] and "language" not in inv
    assert _stored(repo) == {"language": None, "allowed_languages": ["ru", "en"], "source": "history"}


def test_the_persons_default_and_the_meeting_beat_their_history(monkeypatch, history_on):
    client, repo, runtime = _spawn_client(monkeypatch, context=DE_EN_USER)
    async def _recent(user_id, meetings=10):
        return RU_EN_HISTORY
    repo.recent_transcript_languages = _recent
    assert _spawn(client).status_code == 201
    assert _stored(repo)["source"] == "user"
    client, repo, runtime = _spawn_client(monkeypatch)
    repo.recent_transcript_languages = _recent
    assert _spawn(client, language="auto").status_code == 201
    assert _stored(repo)["source"] == "meeting"


def test_an_unreadable_history_leaves_the_deployment_default(monkeypatch, history_on):
    monkeypatch.setenv(tlang.ENV_ALLOWED, "de,en")
    client, repo, runtime = _spawn_client(monkeypatch)
    async def _broken(user_id, meetings=10):
        raise RuntimeError("db down")
    repo.recent_transcript_languages = _broken
    assert _spawn(client).status_code == 201
    assert _stored(repo)["source"] == "deployment"
