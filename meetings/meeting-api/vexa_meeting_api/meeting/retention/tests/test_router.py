"""Who may set a hold and an age, and for what."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.doors.outbound.workspace_roles import RoleUnavailable
from vexa_meeting_api.meeting.retention.router import answer_held, build_router
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

ADMIN, OWNER, MEMBER = 1, 2, 3


class Roles:
    async def role_of(self, user_id, workspace_id):
        if workspace_id == "down":
            raise RoleUnavailable("no answer")
        return {OWNER: "owner", MEMBER: "contributor"}.get(user_id) if workspace_id == "w1" else None


@pytest.fixture
def call():
    store = InMemoryTranscriptStore()
    store.seed_meeting(meeting_id=41, user_id=MEMBER, platform="google_meet", native_meeting_id="r",
                       status="completed", data={"workspace_id": "w1"})

    async def is_admin(user_id):
        return user_id == ADMIN

    app = FastAPI()
    answer_held(app)
    app.include_router(build_router(store, is_admin=is_admin, roles=Roles(), default_days=30))
    client = TestClient(app)

    def _call(who, method, path, body=None):
        r = client.request(method, path, headers={"x-user-id": str(who)}, json=body)
        return r.status_code, (r.json() if r.content else None)

    return _call


def _hold(scope="workspace", target="w1"):
    return {"scope": scope, "target": target, "reason": "case"}


def test_an_admin_holds_anything_and_sees_what_is_covered(call):
    for scope, target in (("meeting", "41"), ("account", str(MEMBER)), ("workspace", "w1")):
        status, hold = call(ADMIN, "POST", "/legal-holds", _hold(scope, target))
        assert (status, hold["meetings"], hold["placed_as"]) == (201, 1, "operator")
    assert len(call(ADMIN, "GET", "/legal-holds")[1]["legal_holds"]) == 3


def test_an_owner_holds_only_the_own_workspace(call):
    assert call(OWNER, "POST", "/legal-holds", _hold())[0] == 201
    assert call(OWNER, "POST", "/legal-holds", _hold(target="w2"))[0] == 403
    assert call(OWNER, "POST", "/legal-holds", _hold("meeting", "41"))[0] == 403
    assert call(OWNER, "GET", "/legal-holds")[0] == 403
    assert call(OWNER, "GET", "/legal-holds?scope=workspace&target=w1")[0] == 200


def test_a_member_sets_nothing_even_on_the_own_meeting(call):
    assert call(MEMBER, "POST", "/legal-holds", _hold())[0] == 403
    assert call(MEMBER, "POST", "/legal-holds", _hold("meeting", "41"))[0] == 403
    assert call(MEMBER, "PUT", f"/retention-policies/account/{MEMBER}", {"days": 1})[0] == 403


def test_an_owner_does_not_lift_an_admins_hold(call):
    by_admin = call(ADMIN, "POST", "/legal-holds", _hold())[1]["id"]
    by_owner = call(OWNER, "POST", "/legal-holds", _hold())[1]["id"]
    assert call(OWNER, "DELETE", f"/legal-holds/{by_admin}")[0] == 403
    assert call(OWNER, "DELETE", f"/legal-holds/{by_owner}")[0] == 204
    assert call(ADMIN, "DELETE", f"/legal-holds/{by_admin}")[0] == 204
    lifted = call(ADMIN, "GET", "/legal-holds")[1]["legal_holds"]
    assert [h["lifted_by"] for h in lifted] == [OWNER, ADMIN]


def test_a_missing_hold_is_told_to_an_admin_only(call):
    assert call(ADMIN, "DELETE", "/legal-holds/9")[0] == 404
    assert call(OWNER, "DELETE", "/legal-holds/9")[0] == 403


def test_a_role_that_cannot_be_read_grants_nothing(call):
    assert call(OWNER, "POST", "/legal-holds", _hold(target="down"))[0] == 503


@pytest.mark.parametrize("body", [
    _hold("meeting", "x"), _hold("meeting", "0"), _hold("meeting", "99999999999"), _hold("room", "1"),
    {**_hold(), "reason": " "}, {**_hold(), "more": 1}])
def test_a_hold_that_names_nothing_is_refused(call, body):
    assert call(ADMIN, "POST", "/legal-holds", body)[0] == 422


def test_a_number_is_stored_as_the_row_has_it(call):
    assert call(ADMIN, "POST", "/legal-holds", _hold("meeting", "041"))[1]["target"] == "41"
    assert call(ADMIN, "POST", "/legal-holds", _hold("meeting", "77"))[0] == 404


def test_an_age_is_set_read_and_taken_away(call):
    assert call(OWNER, "PUT", "/retention-policies/workspace/w1", {"days": 90})[0] == 200
    want = {"default_days": 30, "retention_policies": [{"scope": "workspace", "target": "w1", "days": 90}]}
    assert call(ADMIN, "GET", "/retention-policies") == (200, want)
    assert call(OWNER, "DELETE", "/retention-policies/workspace/w1")[0] == 204
    assert call(ADMIN, "GET", "/retention-policies")[1]["retention_policies"] == []


@pytest.mark.parametrize("days", [0, -1, 36501, 1.5, "30", None, True])
def test_an_age_is_a_whole_number_of_days(call, days):
    assert call(ADMIN, "PUT", "/retention-policies/workspace/w1", {"days": days})[0] == 422
