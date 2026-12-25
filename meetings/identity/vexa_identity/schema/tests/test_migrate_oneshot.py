"""`python -m admin_api.migrate` — the schema's migrations path as a one-shot.

meeting-api and admin-api share one schema, and only admin-api converges it (additive, never drops,
idempotent, lock-retried). Run as a step BEFORE either service's new version starts, the new
schema is in place while the old processes still serve — so both can be swapped new-beside-old
instead of stopped first. Exit 0 once converged; non-zero (and nothing half-done reported as done)
when it cannot converge."""
import asyncio
import logging

import pytest

from vexa_identity import migrate
from vexa_identity.schema import key_hashes
from vexa_identity.schema.key_hashes import KeyHashes

DONE = KeyHashes(0, "valid and unique")


@pytest.fixture(autouse=True)
def _logging_left_as_it_was(monkeypatch):
    monkeypatch.setattr(migrate.logging, "basicConfig", lambda **_: None)


def test_converges_the_one_schema_with_the_service_url_and_exits_0(monkeypatch):
    seen = {}
    monkeypatch.setenv("DB_PASSWORD", "x" * 32)
    monkeypatch.setattr(migrate, "_engine", lambda url: seen.setdefault("url", url) and "ENGINE")

    async def fake_ensure(engine, base):
        seen["engine"], seen["base"] = engine, base
    monkeypatch.setattr(migrate, "ensure_schema", fake_ensure)

    async def finished(engine):
        return DONE
    monkeypatch.setattr(migrate, "finish_key_hashes", finished)
    assert migrate.main() == 0
    assert seen["engine"] == "ENGINE"
    assert seen["base"] is migrate.Base
    assert seen["url"].startswith("postgresql+asyncpg://")


def test_a_schema_that_cannot_converge_exits_non_zero(monkeypatch):
    monkeypatch.setenv("DB_PASSWORD", "x" * 32)
    monkeypatch.setattr(migrate, "_engine", lambda url: "ENGINE")

    async def boom(engine, base):
        raise migrate.SchemaInvariantError("duplicate rows block a unique index")
    monkeypatch.setattr(migrate, "ensure_schema", boom)
    assert migrate.main() == 1


@pytest.mark.parametrize("left, last", [
    (DONE, "key hashes COMPLETE: 0 row(s) without a hash; index ux_api_tokens_token_hash is valid and unique"),
    (KeyHashes(2, "INVALID"),
     "key hashes INCOMPLETE: 2 row(s) without a hash; index ux_api_tokens_token_hash is INVALID"),
    (KeyHashes(None, "unknown"), "key hashes INCOMPLETE: an unknown number of row(s) without a hash; "
                                 "index ux_api_tokens_token_hash is unknown"),
])
def test_the_last_line_says_what_is_left_and_the_step_exits_0(monkeypatch, caplog, left, last):
    monkeypatch.setenv("DB_PASSWORD", "x" * 32)
    monkeypatch.setattr(migrate, "_engine", lambda url: "ENGINE")

    async def nothing(*_):
        return None

    async def finished(engine):
        return left
    monkeypatch.setattr(migrate, "ensure_schema", nothing)
    monkeypatch.setattr(migrate, "finish_key_hashes", finished)
    with caplog.at_level(logging.INFO):
        assert migrate.main() == 0
    assert caplog.records[-1].getMessage() == last


def _finish(monkeypatch, states):
    """Run the tries against a scripted database; returns what is left, the tries, and the seconds slept."""
    now, tries, states = [0.0], [], iter(states)

    async def run(engine, step, *args):
        if step is key_hashes._read:
            return next(states)
        tries.append(args[0])

    async def sleep(seconds):
        now[0] += seconds
    monkeypatch.setattr(key_hashes, "_run", run)
    left = asyncio.run(key_hashes.finish_key_hashes("ENGINE", sleep=sleep, clock=lambda: now[0]))
    return left, tries, now[0]


def test_a_finished_step_does_not_wait(monkeypatch):
    assert _finish(monkeypatch, [DONE]) == (DONE, [], 0)


def test_an_unfinished_step_is_tried_again_until_it_is_done(monkeypatch):
    behind = KeyHashes(1, "INVALID")
    assert _finish(monkeypatch, [behind, None, DONE]) == (
        DONE, [behind, KeyHashes(None, "unknown")], 2 * key_hashes.PAUSE_S)


def test_it_gives_up_after_three_minutes_and_says_what_is_left(monkeypatch):
    behind = KeyHashes(1, "valid and unique")
    left, tries, slept = _finish(monkeypatch, [behind] * 100)
    assert (left, slept, len(tries)) == (behind, key_hashes.TRY_FOR_S, 18)


def test_an_index_that_is_not_unique_is_reported_once_and_not_waited_on(monkeypatch, caplog):
    """No try can make a hand-made index unique: the step says how to replace it and ends."""
    wrong = KeyHashes(0, "valid but not unique")
    with caplog.at_level("ERROR"):
        left, tries, slept = _finish(monkeypatch, [wrong] * 100)
    assert (left, tries, slept) == (wrong, [], 0)
    reports = [r.getMessage() for r in caplog.records if "not unique" in r.getMessage()]
    assert len(reports) == 1
    report = reports[0]
    # Replaced without a moment with no index: counted, built under a new name, then swapped.
    steps = ["HAVING count(*) > 1", "CREATE UNIQUE INDEX CONCURRENTLY ux_api_tokens_token_hash_new ON api_tokens",
             "DROP INDEX CONCURRENTLY ux_api_tokens_token_hash;",
             "ALTER INDEX ux_api_tokens_token_hash_new RENAME TO ux_api_tokens_token_hash"]
    assert all(step in report for step in steps), report
    assert [report.index(step) for step in steps] == sorted(report.index(step) for step in steps)
    assert "on its own" in report
