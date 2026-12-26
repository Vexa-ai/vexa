"""`python -m admin_api.upgrade_from_0_10` over a real Postgres that holds a 0.10 database (docker).

The database is made with the tables 0.10.7 creates (`fixtures/schema-0.10.sql`) and filled with rows
of its shape. Pinned: the default run writes nothing; `--apply` reaches this release's schema and
keeps every row, table and value; colliding live meetings stop it with nothing changed; a second run
has nothing to do.
"""
import asyncio
import logging
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from vexa_identity import upgrade_from_0_10 as tool
from vexa_identity.schema.models import Base
from conftest import requires_docker

pytestmark = requires_docker

SCHEMA_0_10 = (Path(__file__).parent / "fixtures" / "schema-0.10.sql").read_text()
INDEX = "uq_meeting_active_user_platform_native"
KEPT = ("users", "api_tokens", "meetings", "transcriptions", "meeting_sessions", "recordings",
        "media_files", "calendar_events")


@pytest.fixture()
def old(pg_url):
    engine = create_engine(pg_url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.exec_driver_sql(SCHEMA_0_10)
        conn.exec_driver_sql("""
            INSERT INTO users (id, email, name, max_concurrent_bots, data) VALUES
              (1, 'One@example.test', 'One', 1, '{"webhook_url": "https://hooks.example.test/a"}'),
              (2, 'two@example.test', 'Two', 5, '{}');
            INSERT INTO api_tokens (user_id, token, scopes) VALUES
              (1, 'vxa_bot_fixture', '{bot}'), (2, 'legacyfixture', '{bot,tx}'),
              (2, 'unscopedfixture', '{}');
            INSERT INTO meetings (id, user_id, platform, platform_specific_id, status, data) VALUES
              (1, 1, 'google_meet', 'aaa-bbbb-ccc', 'completed', '{"recordings": [{"id": 7}]}'),
              (2, 1, 'google_meet', 'aaa-bbbb-ccc', 'active', '{}'),
              (3, 2, 'teams', NULL, 'active', '{}'),
              (4, 2, 'teams', NULL, 'active', '{}');
            INSERT INTO meeting_sessions (meeting_id, session_uid) VALUES (1, 's-1');
            INSERT INTO transcriptions (meeting_id, start_time, end_time, text, session_uid, segment_id)
              VALUES (1, 0, 1, 'hello', 's-1', 'g-1'), (1, 1, 2, 'again', 's-1', NULL);
            INSERT INTO recordings (id, meeting_id, user_id, source, status)
              VALUES (7, 1, 1, 'bot', 'completed');
            INSERT INTO media_files (recording_id, type, format, storage_path, storage_backend)
              VALUES (7, 'audio', 'wav', 'recordings/1/7.wav', 'minio');
            INSERT INTO calendar_events (user_id, external_event_id, start_time)
              VALUES (1, 'e-1', now());
        """)
    yield engine
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()


def _run(url, *, apply):
    return asyncio.run(tool.upgrade(url, apply=apply))


def _tables(engine):
    return {t: {c["name"] for c in inspect(engine).get_columns(t)}
            for t in inspect(engine).get_table_names()}


def _rows(engine, columns):
    """Every row of every 0.10 table, read through the columns 0.10 gave it."""
    with engine.connect() as conn:
        return {t: [tuple(r) for r in conn.execute(text(
            f"SELECT {', '.join(sorted(columns[t]))} FROM {t} ORDER BY id"))] for t in KEPT}


def test_the_default_run_reads_and_changes_nothing(old, pg_async_url, caplog):
    before = _tables(old)
    with caplog.at_level(logging.INFO):
        assert _run(pg_async_url, apply=False) == 0
    assert _tables(old) == before
    assert INDEX not in {i["name"] for i in inspect(old).get_indexes("meetings")}
    assert INDEX in caplog.text and "--apply" in caplog.text
    assert "API keys with no scopes: 1." in caplog.text


def test_apply_reaches_this_schema_and_keeps_every_row(old, pg_async_url, caplog):
    columns = _tables(old)
    before = _rows(old, columns)
    assert _run(pg_async_url, apply=True) == 0

    after = _tables(old)
    for table in Base.metadata.sorted_tables:
        assert {c.name for c in table.columns} <= after[table.name], table.name
    for table, names in columns.items():
        assert names <= after[table], f"{table} lost a column"
    with old.connect() as conn:
        assert conn.execute(text("SELECT indisvalid FROM pg_index WHERE indexrelid = "
                                 f"'{INDEX}'::regclass")).scalar() is True
    assert _rows(old, columns) == before

    caplog.clear()
    with caplog.at_level(logging.INFO):
        assert _run(pg_async_url, apply=True) == 0
    assert "0 table(s), 0 column(s) and 0 unique index(es) added" in caplog.text
    assert _rows(old, columns) == before


def test_two_live_rows_of_one_meeting_stop_it_with_nothing_changed(old, pg_async_url, caplog):
    with old.begin() as conn:
        conn.execute(text("INSERT INTO meetings (id, user_id, platform, platform_specific_id, status, data) "
                          "VALUES (9, 1, 'google_meet', 'aaa-bbbb-ccc', 'requested', '{}')"))
    before = _tables(old)
    rows = _rows(old, before)
    assert _run(pg_async_url, apply=True) == 2
    assert _tables(old) == before
    assert _rows(old, before) == rows
    assert "UPDATE meetings SET status = 'failed' WHERE id IN (2);" in caplog.text

    with old.begin() as conn:       # the operator runs the printed statement
        conn.execute(text("UPDATE meetings SET status = 'failed' WHERE id IN (2)"))
    assert _run(pg_async_url, apply=True) == 0


def test_an_interrupted_index_build_is_named_not_dropped(old, pg_async_url, caplog):
    with old.begin() as conn:
        conn.execute(text(f"CREATE UNIQUE INDEX {INDEX} ON meetings (user_id, platform, "
                          "platform_specific_id) WHERE status NOT IN ('completed', 'failed')"))
        conn.execute(text(f"UPDATE pg_index SET indisvalid = false WHERE indexrelid = '{INDEX}'::regclass"))
    assert _run(pg_async_url, apply=True) == 2
    assert f"DROP INDEX CONCURRENTLY {INDEX};" in caplog.text
    assert INDEX in {i["name"] for i in inspect(old).get_indexes("meetings")}


def test_keys_with_no_scopes_are_counted_and_left_as_they_are(old, pg_async_url, caplog):
    with old.connect() as conn:
        report = tool.read(conn)
    assert report.unscoped_keys == 1 and not report.blocked
    with caplog.at_level(logging.INFO):
        assert _run(pg_async_url, apply=True) == 0
    assert "API keys with no scopes: 1." in caplog.text and "unscopedfixture" not in caplog.text
    with old.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM api_tokens WHERE cardinality(scopes) = 0")).scalar() == 1
