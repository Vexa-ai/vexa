"""An answer of identity that says no role is `RoleUnavailable`, never an error of another kind."""
from __future__ import annotations

import httpx
import pytest

from vexa_meeting_api.doors.outbound import workspace_roles
from vexa_meeting_api.doors.outbound.workspace_roles import IdentityWorkspaceRoles, RoleUnavailable


@pytest.fixture
def identity_answers(monkeypatch):
    real = httpx.AsyncClient

    def answer(response: httpx.Response) -> None:
        def client(**kwargs):
            return real(transport=httpx.MockTransport(lambda request: response), **kwargs)

        monkeypatch.setattr(workspace_roles.httpx, "AsyncClient", client)

    return answer


@pytest.mark.parametrize("response", [
    httpx.Response(200, text="<html>proxy error</html>"),
    httpx.Response(200, json=["not", "an", "object"]),
    httpx.Response(200, json=[]),
    httpx.Response(200, json=None),
    httpx.Response(200, json={"memberships": "ws_1"}),
])
async def test_an_answer_that_is_no_memberships_list_is_role_unavailable(identity_answers, response):
    identity_answers(response)
    with pytest.raises(RoleUnavailable):
        await IdentityWorkspaceRoles("http://identity", "secret").role_of(1, "ws_1")


async def test_a_membership_is_still_read(identity_answers):
    identity_answers(httpx.Response(200, json={"memberships": [{"workspace_id": "ws_1", "role": "owner"}]}))
    assert await IdentityWorkspaceRoles("http://identity", "secret").role_of(1, "ws_1") == "owner"
