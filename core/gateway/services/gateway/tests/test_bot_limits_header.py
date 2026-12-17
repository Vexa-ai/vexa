"""The gateway forwards X-User-Limits only when admin-api answers a cap: None (the switch off) or an
absent key sends no header, never a default."""
import pytest
from fastapi.testclient import TestClient

from gateway import create_app
from conftest import VALID_KEY, VALID_USER, FakeAuthorizer, FakeDownstream, FakeRedis


@pytest.mark.parametrize("answer,header", [(1, "1"), (5, "5"), (0, "0"), (None, None), ("absent", None)])
def test_limits_header(answer, header):
    user = dict(VALID_USER)
    if answer == "absent":
        user.pop("max_concurrent", None)
    else:
        user["max_concurrent"] = answer
    down = FakeDownstream(status_code=200, body={"meetings": []})
    client = TestClient(create_app(FakeAuthorizer(user=user), down, FakeRedis()))
    r = client.get("/bots/status", headers={"x-api-key": VALID_KEY, "x-user-limits": "999"})
    assert r.status_code == 200
    assert down.last["headers"].get("x-user-limits") == header, "client-supplied limits must never pass"
