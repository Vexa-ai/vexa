"""Zoom links a bot cannot join are refused at the request, not inside a launched bot.

Prod, 3–10 Dec 2026: host start links (``/s/<id>``) failed in the bot with «Cannot extract meeting ID
from Zoom URL» (14 joins/week); registration pages (``/meeting/register/<token>``) were accepted and
the bot waited 30 s for a name field the page never shows (10 of 17 ``name_input_missing`` in 30 d);
LFX links failed 11/11 after 300 s on the raw LFX page (#1261). ``/s/`` and LFX are now joined (the
join module rewrites them; an LFX passcode comes separately, and its absence is not refused, gap #10);
the registration page and personal link are a 422 that says what to send. DNS is replaced by a table, offline.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from meeting_api.bot_spawn import build_router, meeting_host
from meeting_api.bot_spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from meeting_api.bot_spawn.zoom_join_url import zoom_join_refusal

HEADERS = {"x-user-id": "7"}
LFX = "https://zoom-lfx.platform.linuxfoundation.org/meeting/96088138284?password=0f6c1d2e-1111-2222-3333-444455556666"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "test-admin-token")
    monkeypatch.delenv("VEXA_MEETING_HOST_ALLOW", raising=False)
    monkeypatch.setattr(meeting_host, "resolver", lambda host: ["93.184.215.14"])


def _post(body):
    runtime = FakeRuntimeClient()
    app = FastAPI()
    app.include_router(build_router(InMemoryMeetingRepo(), runtime))
    r = TestClient(app).post("/bots", headers=HEADERS, json=body)
    return r, runtime


# ── the rule ─────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("url", [
    "https://us05web.zoom.us/j/85173157171?pwd=secret",
    "https://zoom.us/j/84335626851",
    "https://us06web.zoom.us/s/81111111116",
    "https://us06web.zoom.us/s/81111111116?zak=eyJfake",
    "https://us02web.zoom.us/w/81234567890?tk=t&pwd=p",
    "https://us06web.zoom.us/meetings/81222222227/invitations",
    "https://app.zoom.us/wc/85173157171/join?pwd=secret",
    "https://app.zoom.us/wc/join/85173157171",
    "https://events.zoom.us/ejl/AbCdEf123",
    "https://www.zoomgov.com/j/1600000007",
    "https://portal.example.org/meeting/96088138284?password=x",  # other front doors: not decided here
])
def test_joinable_links_pass(url):
    assert zoom_join_refusal(url) is None


@pytest.mark.parametrize("url,says", [
    ("https://us06web.zoom.us/meeting/register/AbCdEfGhIjKlMnOpQrStUv", "registration page"),
    ("https://us02web.zoom.us/webinar/register/WN_abcdef", "registration page"),
    ("https://zoom.us/my/example.room", "personal link"),
    ("https://zoom.us/some-other-path", "no meeting ID"),
    ("https://us06web.zoom.us/j/", "no meeting ID"),
])
def test_links_without_a_meeting_id_are_refused(url, says):
    reason = zoom_join_refusal(url)
    assert reason and says in reason
    assert "/j/<meeting id>" in reason  # names what to send instead


def test_an_lfx_link_without_a_passcode_is_not_refused():
    """Gap #10: whether an LFX room asks for a passcode is unproven, and the join module fails fast
    (`passcode_required`) when Zoom's page does. So the request is not refused for lacking one."""
    assert zoom_join_refusal(LFX) is None
    assert zoom_join_refusal(LFX, "  ") is None
    assert zoom_join_refusal(LFX, "123456") is None


def test_an_lfx_link_without_a_meeting_id_is_refused():
    assert "no meeting ID" in zoom_join_refusal(
        "https://zoom-lfx.platform.linuxfoundation.org/meetings/kubernetes", "123456")


# ── POST /bots ───────────────────────────────────────────────────────────────────────────────────

def test_a_host_start_link_spawns_a_bot_without_the_host_token():
    r, runtime = _post({"platform": "zoom", "native_meeting_id": "81111111116",
                        "meeting_url": "https://us06web.zoom.us/s/81111111116?zak=eyJhost.token"})
    assert r.status_code == 201, r.text
    assert len(runtime.specs) == 1
    assert "zak" not in str(runtime.specs[0])


def test_a_host_start_link_alone_derives_the_meeting():
    r, runtime = _post({"meeting_url": "https://us06web.zoom.us/s/81111111116"})
    assert r.status_code == 201, r.text
    assert r.json()["native_meeting_id"] == "81111111116"


@pytest.mark.parametrize("body,says", [
    ({"platform": "zoom", "native_meeting_id": "81111111116",
      "meeting_url": "https://us06web.zoom.us/meeting/register/AbCdEfGhIjKlMnOpQrStUv"}, "registration page"),
    ({"platform": "zoom", "native_meeting_id": "6100000000", "meeting_url": "https://zoom.us/my/example.room"},
     "personal link"),
])
def test_unjoinable_zoom_links_are_a_422_and_no_bot(body, says):
    r, runtime = _post(body)
    assert r.status_code == 422, r.text
    assert says in r.json()["detail"]
    assert runtime.specs == []


def test_an_lfx_link_without_a_passcode_still_spawns_a_bot():
    r, runtime = _post({"platform": "zoom", "native_meeting_id": "96088138284", "meeting_url": LFX})
    assert r.status_code == 201, r.text
    assert len(runtime.specs) == 1
    # the LFX token is never handed over as the passcode
    assert '"passcode": "0f6c1d2e' not in str(runtime.specs[0])


def test_an_lfx_link_with_the_zoom_passcode_spawns_a_bot():
    r, runtime = _post({"platform": "zoom", "native_meeting_id": "96088138284", "meeting_url": LFX,
                        "passcode": "123456"})
    assert r.status_code == 201, r.text
    assert len(runtime.specs) == 1
