"""The gateway forwards a bot cap only as identity answers it: None (the bot limit switch off) or an
absent key carries no limit, never a default; 0 stays a real limit; a client-sent X-User-Limits never passes."""
import pytest
from fastapi.testclient import TestClient

from vexa_gateway import create_app
from vexa_gateway.admission import identity_token
from conftest import SIGNING_KEY, VERIFY_KEY, VALID_KEY, VALID_USER, FakeAuthorizer, FakeDownstream, FakeRedis


@pytest.mark.parametrize("answer,limit", [(1, 1), (5, 5), (0, 0), (None, None), ("absent", None)])
def test_cap_is_forwarded_only_as_answered(answer, limit):
    user = dict(VALID_USER)
    if answer == "absent":
        user.pop("max_concurrent", None)
    else:
        user["max_concurrent"] = answer
    down = FakeDownstream()
    client = TestClient(create_app(FakeAuthorizer(user=user), down, FakeRedis(), identity_key=SIGNING_KEY))
    assert client.get("/meetings", headers={"x-api-key": VALID_KEY, "x-user-limits": "999"}).status_code == 200
    fwd = down.last["headers"]
    assert identity_token.verify(VERIFY_KEY, fwd[identity_token.HEADER]).get("limits") == limit
    assert fwd.get("x-user-limits") == (None if limit is None else str(limit))
