"""MIGRATION-0015: the step makes the triggers once, changes nothing the second time, and they keep the rows."""
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from vexa_identity.schema.models import Base
from vexa_identity.schema.sync import ensure_schema_sync

from conftest import requires_docker

pytestmark = requires_docker

ADD = ("INSERT INTO read_log (id, read_at, reader_id, action, meeting_id, keep_until) "
       "VALUES (:id, now() - interval '2 days', 7, 'transcript', 1, now() + CAST(:keep AS interval)) "
       "ON CONFLICT DO NOTHING")
PAST, TO_COME, NEVER = "-1 hour", "1 day", None
KEPT = "never changed, and not removed before"


@pytest.fixture()
def engine(pg_url):
    made = create_engine(pg_url)
    Base.metadata.drop_all(made)
    ensure_schema_sync(made, Base)
    yield made
    made.dispose()


def _run(engine, statement, **values):
    with engine.begin() as conn:
        done = conn.execute(text(statement), values)
        return list(done) if done.returns_rows else []


def _triggers(engine):
    return sorted(_run(engine, "SELECT oid, tgname FROM pg_trigger WHERE tgrelid = to_regclass('read_log')"))


def _ids(engine):
    return {row[0] for row in _run(engine, "SELECT id FROM read_log")}


def test_the_step_run_again_keeps_the_same_triggers_and_rows(engine):
    _run(engine, ADD, id="a", keep=TO_COME)
    first, rows = _triggers(engine), _run(engine, "SELECT xmin, * FROM read_log")
    assert {name for _, name in first} == {"read_log_rows", "read_log_truncate"}
    ensure_schema_sync(engine, Base)
    assert _triggers(engine) == first
    assert _run(engine, "SELECT xmin, * FROM read_log") == rows


def test_an_older_database_gets_the_table_and_keeps_its_rows(engine):
    _run(engine, "INSERT INTO meetings (user_id, platform, status, data) VALUES (7, 'zoom', 'completed', '{}')")
    before = _run(engine, "SELECT xmin, * FROM meetings")
    # The way back of MIGRATION-0015, then the step again.
    _run(engine, "DROP TABLE IF EXISTS read_log")
    _run(engine, "DROP FUNCTION IF EXISTS read_log_keep_rows()")
    ensure_schema_sync(engine, Base)
    assert len(_triggers(engine)) == 2
    assert _run(engine, "SELECT xmin, * FROM meetings") == before


@pytest.mark.parametrize("keep", [PAST, TO_COME, NEVER])
def test_no_row_is_changed(engine, keep):
    _run(engine, ADD, id="a", keep=keep)
    for change in ("reader_id = 8", "keep_until = now()", "id = id"):
        with pytest.raises(DBAPIError, match=KEPT):
            _run(engine, f"UPDATE read_log SET {change}")


@pytest.mark.parametrize("keep", [TO_COME, NEVER])
@pytest.mark.parametrize("statement", ["DELETE FROM read_log", "TRUNCATE read_log"])
def test_a_row_is_not_removed_before_its_age(engine, keep, statement):
    _run(engine, ADD, id="old", keep=PAST)
    _run(engine, ADD, id="kept", keep=keep)
    with pytest.raises(DBAPIError, match=KEPT):
        _run(engine, statement)
    assert _ids(engine) == {"old", "kept"}


@pytest.mark.parametrize("statement", ["DELETE FROM read_log", "TRUNCATE read_log"])
def test_a_row_past_its_age_can_be_removed(engine, statement):
    _run(engine, ADD, id="old", keep=PAST)
    _run(engine, statement)
    assert _ids(engine) == set()


def test_a_login_that_may_only_add_rows(engine, pg_url):
    """The statements of the documentation page make a login that adds rows and does nothing else."""
    schema = _run(engine, "SELECT current_schema()")[0][0]
    try:
        for statement in ("CREATE ROLE read_log_writer LOGIN PASSWORD 'only-for-this-test'",
                          f"GRANT USAGE ON SCHEMA {schema} TO read_log_writer",
                          "GRANT INSERT ON read_log TO read_log_writer"):
            _run(engine, statement)
        login = create_engine(make_url(pg_url).set(username="read_log_writer", password="only-for-this-test"))
        try:
            _run(login, ADD, id="a", keep=NEVER)
            _run(login, ADD, id="a", keep=NEVER)               # the same row again is left out
            for statement in ("SELECT id FROM read_log", "UPDATE read_log SET reader_id = 8", "DELETE FROM read_log",
                              "TRUNCATE read_log", "DROP TABLE read_log", "ALTER TABLE read_log DISABLE TRIGGER ALL",
                              "SELECT id FROM meetings"):
                with pytest.raises(DBAPIError, match="permission denied|must be owner"):
                    _run(login, statement)
        finally:
            login.dispose()
        assert _ids(engine) == {"a"}
    finally:
        _run(engine, "DROP OWNED BY read_log_writer")
        _run(engine, "DROP ROLE read_log_writer")
