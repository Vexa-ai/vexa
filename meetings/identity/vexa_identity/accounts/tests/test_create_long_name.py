"""Creating an account with a name longer than ``users.name`` holds.

The name comes from whoever signs the person in (an identity provider, an operator), and nothing bounds it before
the insert. No database: the session refuses a value longer than its column, as Postgres does.
"""
import asyncio

from sqlalchemy.exc import DataError

from vexa_identity.accounts import users
from vexa_identity.accounts.users import UserCreate
from vexa_identity.schema.models import User

COLUMN = User.__table__.c.name.type.length


class _Session:
    def __init__(self):
        self.added = []

    async def execute(self, stmt):
        class _Rows:
            def scalars(self):
                return self

            def first(self):
                return None
        return _Rows()

    def add(self, row):
        self.added.append(row)

    async def commit(self):
        if any(len(row.name or "") > COLUMN for row in self.added):
            raise DataError("INSERT INTO users", {}, Exception("value too long for type character varying"))

    async def rollback(self):
        self.added.clear()

    async def refresh(self, row):
        pass


def test_a_name_longer_than_the_column_still_makes_the_account(monkeypatch):
    async def told(*_args):
        return None

    monkeypatch.setattr(users.events, "publish", told)
    db = _Session()
    user, made = asyncio.run(users.create(db, UserCreate(email="long@acme.test", name="N" * (COLUMN + 20))))
    assert made and user.name == "N" * COLUMN


def test_a_name_that_fits_is_kept_as_given():
    assert UserCreate(email="a@acme.test", name="Anna Smith").name == "Anna Smith"
    assert UserCreate(email="a@acme.test").name is None


def test_a_cut_between_two_words_leaves_no_space_at_the_end():
    name = "A" * (COLUMN - 1) + " Smith"
    assert UserCreate(email="a@acme.test", name=name).name == "A" * (COLUMN - 1)
    assert UserCreate(email="a@acme.test", name="Anna ").name == "Anna "
