"""browser_bots is an unproven feature: a release install (``VEXA_FEATURES`` empty) does not serve it.

Off, every public ``/bot-accounts…`` route answers 403 ``feature_disabled`` (the live-view socket is
closed 4403) and the ``/internal/…`` routes are untouched; ``all`` or ``browser_bots`` serves them.
The parse's cases are pinned here.
"""
from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect

from vexa_meeting_api.bots.bot_accounts import feature
from vexa_meeting_api.bots.bot_accounts.tests.test_bot_accounts import OWNER, Rig

PUBLIC = [
    ("GET", "/bot-accounts"),
    ("POST", "/bot-accounts/sessions"),
    ("GET", "/bot-accounts/sessions/s1"),
    ("DELETE", "/bot-accounts/sessions/s1"),
    ("GET", "/bot-accounts/sessions/s1/view/vnc.html"),
    ("POST", f"/bot-accounts/{'a' * 32}/verify"),
    ("DELETE", f"/bot-accounts/{'a' * 32}"),
]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.example.test")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "bot-accounts-test-admin-token")
    for k in ("BOT_AUTHENTICATED", "ADMIN_API_URL"):
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


@pytest.mark.parametrize("raw,on", [
    (None, False), ("", False), ("all", True), ("browser_bots", True), ("public_profiles, browser_bots", True),
    ("public_profiles", False), ("all,-browser_bots", False), ("-browser_bots,all", True), ("nonsense", False),
])
def test_the_parse(raw, on):
    assert feature.switched_on(feature.FEATURE, {} if raw is None else {"VEXA_FEATURES": raw}) is on


@pytest.mark.parametrize("method,path", PUBLIC)
def test_off_by_default_every_public_route_refuses(env, method, path):
    env.delenv("VEXA_FEATURES", raising=False)
    rig = Rig()
    r = rig.client.request(method, path, headers=rig.as_(OWNER), json={"platform": "google"})
    assert r.status_code == 403, r.text
    assert r.json() == {"detail": feature.refusal(feature.FEATURE, feature.SUMMARY)}
    assert rig.runtime.specs == []          # nothing was spawned


def test_off_the_live_view_socket_closes_4403(env):
    env.setenv("VEXA_FEATURES", "")
    rig = Rig()
    with pytest.raises(WebSocketDisconnect) as e:
        with rig.client.websocket_connect("/bot-accounts/sessions/s1/vnc", headers=rig.as_(OWNER)):
            pass
    assert e.value.code == 4403


def test_off_the_internal_routes_are_not_the_feature(env):
    env.setenv("VEXA_FEATURES", "")
    rig = Rig()
    r = rig.client.put("/internal/bot-accounts/sessions/s1/profile",
                       headers={"Authorization": "Bearer nope"}, json={"files": []})
    assert r.status_code != 403 or r.json().get("detail", {}) != feature.refusal(feature.FEATURE, feature.SUMMARY)


@pytest.mark.parametrize("raw", ["all", "browser_bots"])
def test_switched_on_it_is_served(env, raw):
    env.setenv("VEXA_FEATURES", raw)
    rig = Rig()
    r = rig.client.get("/bot-accounts", headers=rig.as_(OWNER))
    assert r.status_code == 200, r.text
    assert rig.open().status_code == 201
