"""Creating an account for an address typed with surrounding spaces, when the account exists.

`users.create` stores an address trimmed and folded, so the lookup that decides whether the
account exists must compare the same spelling: otherwise ` anna@acme.test ` misses the stored
`anna@acme.test`, the insert hits the unique address, and the retry misses again. No database:
the session matches rows the way the SQL does and refuses a second row for a stored address.
"""
import asyncio
from types import SimpleNamespace

from sqlalchemy.exc import IntegrityError

from vexa_identity.accounts import users
from vexa_identity.accounts.users import UserCreate


class _Session:
    def __init__(self, rows):
        self._rows = rows
        self.added = []

    async def execute(self, stmt):
        values = stmt.compile().params.values()
        wanted = {w for v in values for w in (v if isinstance(v, (list, tuple)) else [v]) if isinstance(w, str)}
        found = sorted((r for r in self._rows if r.email.lower() in wanted), key=lambda r: r.id)
        return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: found[0] if found else None))

    def add(self, row):
        self.added.append(row)

    async def commit(self):
        if any(a.email == r.email for a in self.added for r in self._rows):
            raise IntegrityError("INSERT INTO users", {}, Exception("duplicate key value"))

    async def rollback(self):
        self.added.clear()


def test_a_spaced_address_answers_the_existing_account():
    existing = SimpleNamespace(id=7, email="anna@acme.test")
    db = _Session([existing])
    user, made = asyncio.run(users.create(db, UserCreate(email=" anna@acme.test ")))
    assert (user, made) == (existing, False)
    assert db.added == []


def test_a_row_stored_with_its_spaces_is_still_found():
    older = SimpleNamespace(id=3, email=" Anna@acme.test ")
    db = _Session([older])
    user, made = asyncio.run(users.create(db, UserCreate(email=" anna@acme.test ")))
    assert (user, made) == (older, False)
    assert db.added == []
