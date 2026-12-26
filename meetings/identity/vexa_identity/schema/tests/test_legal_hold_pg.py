"""MIGRATION-0014: the step makes the trigger once, changes nothing the second time, and a held row stays."""
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from vexa_identity.schema.models import Base
from vexa_identity.schema.sync import ensure_schema_sync

from conftest import requires_docker

pytestmark = requires_docker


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
    return _run(engine, "SELECT oid, tgname FROM pg_trigger WHERE tgname = 'meetings_legal_hold'")


def test_the_step_run_again_keeps_the_same_trigger(engine):
    first = _triggers(engine)
    assert len(first) == 1
    ensure_schema_sync(engine, Base)
    assert _triggers(engine) == first


def test_an_older_database_gets_the_tables_and_the_trigger_and_keeps_its_rows(engine):
    _run(engine, "INSERT INTO meetings (user_id, platform, status, data) VALUES (7, 'zoom', 'completed', '{}')")
    before = _run(engine, "SELECT xmin, * FROM meetings")
    for statement in ("DROP TRIGGER meetings_legal_hold ON meetings", "DROP FUNCTION refuse_held_meeting_delete()",
                      "DROP FUNCTION account_held(integer)", "DROP FUNCTION meeting_held(integer, integer, text)",
                      "DROP TABLE legal_holds", "DROP TABLE retention_policies"):
        _run(engine, statement)
    ensure_schema_sync(engine, Base)
    assert len(_triggers(engine)) == 1
    assert _run(engine, "SELECT xmin, * FROM meetings") == before


@pytest.mark.parametrize("scope,target", [("meeting", None), ("account", "7"), ("workspace", "w1")])
def test_a_held_row_is_not_deleted_by_any_statement(engine, scope, target):
    mid = _run(engine, "INSERT INTO meetings (user_id, platform, status, data) VALUES (7, 'zoom', 'completed', "
                       "'{\"workspace_id\": \"w1\"}') RETURNING id")[0][0]
    _run(engine, "INSERT INTO legal_holds (scope, target, reason, placed_by, placed_as) "
                 "VALUES (:s, :t, 'case', 1, 'operator')", s=scope, t=target or str(mid))
    with pytest.raises(DBAPIError, match="under a legal hold"):
        _run(engine, "DELETE FROM meetings")
    _run(engine, "UPDATE legal_holds SET lifted_at = now()")
    _run(engine, "DELETE FROM meetings")
