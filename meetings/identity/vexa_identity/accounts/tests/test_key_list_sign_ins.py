"""The key list tells a signed-in browser's credential from a key the person made (#1868)."""
import pytest

from vexa_identity.accounts.sessions import is_sign_in
from vexa_identity.schema.models import APIToken


@pytest.mark.parametrize("kind,name,sign_in", [
    ("session", "terminal-login", True),
    ("session", "my-laptop", True),
    ("key", "terminal-login", True),
    ("key", " WebApp-Login ", True),
    ("key", "dashboard-login", True),
    ("key", "company:42", True),
    ("key", "ci", False),
    ("key", "mcp-connect", False),
    ("key", None, False),
    (None, None, False),
])
def test_which_rows_are_sign_ins(kind, name, sign_in):
    assert is_sign_in(APIToken(kind=kind, name=name)) is sign_in


def test_the_list_carries_every_row_and_marks_the_sign_ins(monkeypatch):
    from fastapi.testclient import TestClient

    from vexa_identity.db import get_db
    from vexa_identity.app import create_app
    from vexa_identity.schema.models import User

    monkeypatch.setenv("ADMIN_API_TOKEN", "admin-token-for-tests-0123456789")
    rows = [APIToken(id=1, user_id=42, scopes=["bot"], name="ci", kind="key"),
            APIToken(id=2, user_id=42, scopes=["bot"], name="terminal-login", kind="session")]

    class _Db:
        async def get(self, model, ident):
            return User(id=ident, email="ada@example.com")

        async def execute(self, _stmt):
            return self

        def scalars(self):
            return self

        def all(self):
            return rows

    async def _db():
        yield _Db()

    app = create_app()
    app.dependency_overrides[get_db] = _db
    answer = TestClient(app).get("/admin/users/42/tokens",
                                 headers={"X-Admin-API-Key": "admin-token-for-tests-0123456789"})
    assert answer.status_code == 200, answer.text
    assert [(t["id"], t["sign_in"]) for t in answer.json()] == [(1, False), (2, True)]
