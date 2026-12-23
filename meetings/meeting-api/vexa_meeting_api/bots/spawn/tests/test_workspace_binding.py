"""The workspace a bot's meeting belongs to, and who may put it there."""
from __future__ import annotations

import pytest

from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.tests.bots_client import bots_client, HEADERS, SECRET

# A bot requested from inside a workspace makes the WORKSPACE's meeting: `data.workspace_id` is
# written AT SPAWN, and it is the single fact every member-facing surface reads afterwards. Before
# this, `POST /bots` took no such field and nothing called the after-the-fact bind endpoint, so an
# ad-hoc meeting was owner-only by construction.

def _spawn(client, body, workspaces=None, writable=None):
    headers = dict(HEADERS)
    if workspaces is not None:
        headers["x-user-workspaces"] = ",".join(workspaces)
        headers["x-user-writable-workspaces"] = ",".join(writable if writable is not None else workspaces)
    return client.post("/bots", headers=headers, json=body)


def test_spawn_binds_the_meeting_to_the_callers_workspace(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    repo = InMemoryMeetingRepo()
    r = _spawn(bots_client(repo), {"platform": "google_meet", "native_meeting_id": "grp-aaaa-bbb",
                               "workspace_id": "team-notes"}, ["team-notes", "other-ws"])
    assert r.status_code == 201, r.text
    assert r.json()["data"]["workspace_id"] == "team-notes"


def test_spawn_without_a_workspace_is_the_meeting_it_has_always_been(monkeypatch):
    """The bind is additive. A caller that names no workspace gets its own private meeting, exactly
    as before — which is what keeps every existing integration behaving as it does today."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn(bots_client(), {"platform": "google_meet", "native_meeting_id": "solo-aaaa-bbb"},
               ["team-notes"])
    assert r.status_code == 201, r.text
    assert "workspace_id" not in (r.json().get("data") or {})


def test_spawn_refuses_a_workspace_the_caller_is_not_in(monkeypatch):
    """THE BODY CANNOT FORGE MEMBERSHIP. `x-user-workspaces` is injected by the gateway from the
    resolved identity; without this check anyone with an api key could publish a meeting into a
    workspace they do not belong to, and every member of it would find a stranger's call in their
    list, on their meeting page and in its live transcript."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn(bots_client(), {"platform": "google_meet", "native_meeting_id": "sneak-aaaa-bbb",
                           "workspace_id": "someone-elses"}, ["team-notes"])
    assert r.status_code == 403
    assert "someone-elses" in r.json()["detail"]

    # and with no membership header at all — the direct/unresolved caller — it is still refused
    assert _spawn(bots_client(), {"platform": "google_meet", "native_meeting_id": "sneak2-aaaa-bbb",
                              "workspace_id": "team-notes"}).status_code == 403


# ── a worker's bot belongs to where its chat is working (the target rides the identity) ─────────
# An agent worker acting for a person carries its chat's target workspace on the signed identity
# (`x-user-delegation-target`). A bot it sends with no `workspace_id` of its own is that workspace's
# meeting when the person is a member of it — the same default agent-api's page writes apply — and
# `personal` keeps it theirs alone.

def _spawn_as_worker(client, body, workspaces, target):
    # A chat worker: its person is in the loop (`human`), which is the only regime a bot is sent
    # under by a delegated identity (`meeting_api/regime.py`; test_regime.py has the refusals).
    headers = {**HEADERS, "x-user-workspaces": ",".join(workspaces),
               "x-user-writable-workspaces": ",".join(workspaces),
               "x-user-regime": "human", "x-user-delegation-workspaces": "*",
               "x-user-delegation-target": target}
    return client.post("/bots", headers=headers, json=body)


def test_a_workers_bot_belongs_to_the_workspace_its_chat_is_working_in(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn_as_worker(bots_client(), {"platform": "google_meet", "native_meeting_id": "tgt-aaaa-bbb"},
                         ["team-notes"], "team-notes")
    assert r.status_code == 201, r.text
    assert r.json()["data"]["workspace_id"] == "team-notes"


def test_a_target_that_is_not_a_shared_workspace_of_theirs_binds_nothing(monkeypatch):
    """The target can be the person's own desk, which is not a membership. That is a private
    meeting, exactly as before — never a refusal for a workspace the caller never named."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn_as_worker(bots_client(), {"platform": "google_meet", "native_meeting_id": "desk-aaaa-bbb"},
                         ["team-notes"], "u_jane")
    assert r.status_code == 201, r.text
    assert "workspace_id" not in (r.json().get("data") or {})


@pytest.mark.parametrize("word", ["personal", "desk"])
def test_personal_keeps_a_workers_bot_private(monkeypatch, word):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn_as_worker(bots_client(), {"platform": "google_meet", "native_meeting_id": f"{word}-aaaa-bbb",
                                     "workspace_id": word}, ["team-notes"], "team-notes")
    assert r.status_code == 201, r.text
    assert "workspace_id" not in (r.json().get("data") or {})


@pytest.mark.parametrize("bad", ["", "   ", 7, [], {}])
def test_spawn_refuses_a_workspace_id_that_is_not_a_slug(monkeypatch, bad):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn(bots_client(), {"platform": "google_meet", "native_meeting_id": "bad-aaaa-bbb",
                           "workspace_id": bad}, ["team-notes"])
    assert r.status_code == 422, r.text


# ── binding takes write access (vexa_meeting_api.doors.inbound.workspace_write) ───────────────────────────────────

def test_spawn_refuses_to_bind_into_a_workspace_the_caller_only_reads(monkeypatch):
    """A viewer is a member, so the membership check passes — and the bind is still refused: it
    would publish this meeting to every member of a workspace the caller may only read."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn(bots_client(), {"platform": "google_meet", "native_meeting_id": "view-aaaa-bbb",
                           "workspace_id": "team-notes"}, ["team-notes"], writable=[])
    assert r.status_code == 403 and "edit access" in r.json()["detail"]


def test_a_workers_default_into_a_read_only_workspace_stays_private(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    headers = {**HEADERS, "x-user-workspaces": "team-notes", "x-user-writable-workspaces": "",
               "x-user-regime": "human", "x-user-delegation-workspaces": "*",
               "x-user-delegation-target": "team-notes"}
    r = bots_client().post("/bots", headers=headers,
                       json={"platform": "google_meet", "native_meeting_id": "ro-aaaa-bbb"})
    assert r.status_code == 201, r.text
    assert "workspace_id" not in (r.json().get("data") or {})
