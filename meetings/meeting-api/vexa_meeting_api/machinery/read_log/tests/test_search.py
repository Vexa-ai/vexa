"""Who may search the read log, and what they find."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.bots.bot_accounts.fakes import FakeAdminOracle
from vexa_meeting_api.doors.outbound.workspace_roles import RoleUnavailable
from vexa_meeting_api.machinery.read_log.tests.whole_app import Roles, World

ADMIN, OWNER_1, OWNER_2, MEMBER = 1, 21, 22, 23
T0 = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)


def _row(n, *, meeting, workspace, reader=7, behalf=None):
    return {"id": f"{n:032x}", "read_at": T0 + timedelta(hours=n), "reader_id": reader, "on_behalf_of": behalf,
            "credential": "session", "key_id": None, "action": "transcript", "meeting_id": meeting,
            "recording_id": None, "owner_id": 7, "workspace_id": workspace, "keep_until": None}


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "s")
    made = World(roles=Roles({(OWNER_1, "w1"): "owner", (OWNER_2, "w2"): "owner", (MEMBER, "w1"): "contributor",
                              (24, "w1"): RoleUnavailable("down")}))
    made.app.state.bot_accounts.admin = FakeAdminOracle({ADMIN: {"is_admin": True}})
    made.rows.stored = [_row(0, meeting=1, workspace="w1"), _row(1, meeting=2, workspace="w2", reader=8),
                        _row(2, meeting=1, workspace="w1", reader=9, behalf=8), _row(3, meeting=3, workspace=None)]
    return made


def _search(world, user, **params):
    return world.ask("GET", "/read-log", user=user, params=params)


def _found(world, user, **params):
    answer = _search(world, user, **params)
    assert answer.status_code == 200, answer.text
    return [int(r["id"], 16) for r in answer.json()["reads"]]


def test_an_admin_finds_every_row_by_meeting_person_and_time(world):
    assert _found(world, ADMIN) == [3, 2, 1, 0]
    assert _found(world, ADMIN, meeting_id=1) == [2, 0]
    assert _found(world, ADMIN, person=8) == [2, 1], "the reader, or the person an agent answered"
    assert _found(world, ADMIN, since="2026-12-01T10:00:00Z", until="2026-12-01T12:00:00Z") == [2, 1]
    assert _found(world, ADMIN, workspace_id="w2") == [1]


def test_an_owner_finds_the_reads_of_their_workspace_alone(world):
    assert _found(world, OWNER_1, workspace_id="w1") == [2, 0]
    assert _found(world, OWNER_1, workspace_id="w1", meeting_id=2) == []
    assert _search(world, OWNER_1, workspace_id="w2").status_code == 403
    assert _search(world, OWNER_1).status_code == 403
    assert _search(world, OWNER_1, meeting_id=1).status_code == 403


@pytest.mark.parametrize("user,status", [(MEMBER, 403), (7, 403), (24, 503)])
def test_nobody_else_may_search(world, user, status):
    assert _search(world, user, workspace_id="w1").status_code == status


def test_an_agent_with_no_person_present_may_not_search(world):
    answer = world.ask("GET", "/read-log", user=ADMIN, headers={
        "x-user-regime": "autonomous", "x-user-credential-class": "delegation"})
    assert answer.status_code == 403


def test_pages_follow_each_other(world):
    seen, cursor = [], None
    for _ in range(3):
        answer = _search(world, ADMIN, limit=2, **({"cursor": cursor} if cursor else {})).json()
        seen += [int(r["id"], 16) for r in answer["reads"]]
        cursor = answer["next"]
        if not cursor:
            break
    assert seen == [3, 2, 1, 0]


@pytest.mark.parametrize("params", [{"cursor": "x"}, {"cursor": "1-"}, {"cursor": "9" * 40 + "-a"},
                                    {"since": "yesterday"}, {"meeting_id": 2**31}, {"limit": 501}])
def test_a_wrong_question_is_422(world, params):
    assert _search(world, ADMIN, **params).status_code == 422


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_no_request_changes_the_log(world, method):
    for path in ("/read-log", "/read-log/1"):
        assert world.ask(method, path, user=ADMIN, json={}).status_code in (404, 405)
    assert len(world.rows.stored) == 4


def test_a_search_with_the_log_off_says_so(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "s")
    off = World(enabled=False)
    off.app.state.bot_accounts.admin = FakeAdminOracle({ADMIN: {"is_admin": True}})
    assert _search(off, ADMIN).json() == {"enabled": False, "reads": [], "next": None}
