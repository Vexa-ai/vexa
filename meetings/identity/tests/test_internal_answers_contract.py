"""What identity answers other services on its internal GET routes is the identity.v1 golden, field for field.

Each golden is the answer to one stored account, so the real route is asked for that account and its body is
compared whole: a field renamed, added or dropped here no longer equals the example the readers are tested on
(meeting-api `tests/test_identity_answers_contract.py`, gateway `tests/test_identity_answers_contract.py`).
No database: a session that knows the accounts below.
"""
import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from vexa_identity.app import create_app
from vexa_identity.bot_limits import limits
from vexa_identity.db import get_db
from vexa_identity.schema.models import User

INTERNAL = "internal-secret-for-tests"
CONTRACT = next(p for p in Path(__file__).resolve().parents
                if (p / "meetings" / "identity").is_dir()) / "meetings/shared/contracts/identity.v1"
LIVE_KEY, ENDED_KEY = 5, 6

WEBHOOK = {"webhook_url": "https://hooks.example.com/vexa", "webhook_secret": "example-webhook-secret",
           "webhook_events": {"meeting.completed": True}}
MEMBER = {
    **WEBHOOK,
    "participant_audio": {"url": "wss://sound.example.com/vexa", "secret": "example-participant-audio-secret-0001"},
    "is_admin": True,
    "calendar_bot_name": "Scribe",
    "auto_join_block": ["example.org", "ceo@example.net"],
    "person_settings": {"guest_prelobby_failure": "fail"},
    "diagnostics": {"capture_signal": "false"},
    "transcription_prefs": {"url": "https://stt.example.com/v1/audio/transcriptions", "token": "example-stt-token",
                            "model": "large-v3-turbo", "allowed_languages": ["de", "en"]},
    "memberships": [
        {"workspace_id": "ws_alpha", "role": "owner", "added_at": "2026-01-05T09:00:00Z"},
        {"workspace_id": "ws_beta", "role": "contributor", "added_at": "2026-01-06T09:00:00Z"},
        {"workspace_id": "ws_gamma", "role": "viewer", "added_at": None}],
    "calendar_connections": [
        {"id": "work", "name": "Work", "bot_name": "Scribe", "ics_url": "https://calendar.example.com/work.ics",
         "auto_join": False, "enabled": True},
        {"id": "home", "name": "Home", "ics_url": "https://calendar.example.com/home.ics", "enabled": False},
        {"id": "old", "name": "Old", "deleted": True}],
}
PLAIN = {"calendar_connections": [
    {"id": "team", "name": "Team", "ics_url": "https://calendar.example.com/team.ics", "enabled": True}]}


class _Session:
    """Knows the accounts, two keys of the first, and no deployment setting."""

    def __init__(self, users):
        self.users = users
        self.keys = {LIVE_KEY: None, ENDED_KEY: datetime.utcnow() - timedelta(minutes=1)}

    async def get(self, _model, _key):
        return None

    async def execute(self, stmt):
        asked = stmt.compile().params
        numbers = [v for v in asked.values() if isinstance(v, int)]
        if "api_tokens" in str(stmt):
            key = next((SimpleNamespace(id=n, expires_at=self.keys[n], data={}) for n in numbers if n in self.keys), None)
            return SimpleNamespace(first=lambda: key)
        if stmt._limit_clause is not None:      # a page of calendars: the accounts after the cursor's
            after, limit = asked.get("id_1", 0), stmt._limit_clause.value
            page = [u for uid, u in sorted(self.users.items()) if uid > after][:limit]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: page))
        return SimpleNamespace(scalar_one_or_none=lambda: self.users.get(numbers[0]))


@pytest.fixture()
def ask(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_SECRET", INTERNAL)
    for name in ("VEXA_ADMIN_EMAILS", "VEXA_ADMIN_ACCOUNT", "VEXA_BOT_LIMITS", "VEXA_CAPTURE_SIGNAL_DEFAULT"):
        monkeypatch.delenv(name, raising=False)
    for field in limits.SETTING_FIELDS:
        monkeypatch.delenv(limits.ENV_PREFIX + field.upper(), raising=False)
    session = _Session({
        41: User(id=41, email="ada@example.com", max_concurrent_bots=3, data=dict(MEMBER)),
        42: User(id=42, email="bob@example.com", max_concurrent_bots=2, data=dict(PLAIN))})
    app = create_app()

    async def _db():
        yield session

    app.dependency_overrides[get_db] = _db
    client = TestClient(app)
    paths = _golden("InternalPaths.all")

    def get(shape, query=None, **ids):
        answer = client.get(paths[shape].format(**ids), params=query, headers={"X-Internal-Secret": INTERNAL})
        assert answer.status_code == 200, answer.text
        return answer.json()

    get.users = session.users
    return get


def _golden(name):
    return json.loads((CONTRACT / "golden" / f"{name}.json").read_text())


def test_the_bot_context_of_an_account_with_every_setting(ask, monkeypatch):
    golden = _golden("BotContext.full")
    for field, value in golden["bot_limits"]["admission"].items():
        monkeypatch.setenv(limits.ENV_PREFIX + field.upper(), str(value))
    assert ask("BotContext", user_id=41) == golden


def test_the_bot_context_of_an_account_with_none(ask):
    assert ask("BotContext", user_id=42) == _golden("BotContext.plain")


def test_the_admission_settings_are_the_contracts():
    admission = json.loads((CONTRACT / "identity.schema.json").read_text())["$defs"]["BotAdmission"]["properties"]
    assert set(limits.SETTING_FIELDS) == set(admission)


def test_the_connected_calendars_page_by_page(ask):
    first = ask("CalendarConfigs", {"limit": 1})
    assert first == _golden("CalendarConfigs.first-page")
    assert ask("CalendarConfigs", {"limit": 1, "cursor": first["next_cursor"]}) == _golden("CalendarConfigs.last-page")


@pytest.mark.parametrize("shape,golden", [
    ("PersonEmail", "PersonEmail.person"),
    ("PersonAdmin", "PersonAdmin.admin"),
    ("PersonMemberships", "PersonMemberships.roles"),
])
def test_what_is_known_of_a_person(ask, shape, golden):
    assert ask(shape, user_id=41) == _golden(golden)


def test_who_a_person_is(ask):
    ask.users[41].data = {k: v for k, v in MEMBER.items() if k != "is_admin"}
    assert ask("PersonIdentity", user_id=41) == _golden("PersonIdentity.member")


@pytest.mark.parametrize("key_id,golden", [(LIVE_KEY, "PersonApiKey.live"), (ENDED_KEY, "PersonApiKey.ended")])
def test_whether_a_key_is_live(ask, key_id, golden):
    assert ask("PersonApiKey", user_id=41, key_id=key_id) == _golden(golden)
