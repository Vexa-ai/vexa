"""Schema transactions bound their lock waits: `flows.migrations` starts its transaction with
`SET LOCAL lock_timeout`, read from VEXA_MIGRATION_LOCK_TIMEOUT_MS (1..10000 ms, default 5000)."""
import pytest

from flows import migrations


class _Recorder:
    def __init__(self):
        self.sql: list[str] = []

    def __call__(self, sql: str, params=None):
        self.sql.append(" ".join(sql.split()))
        return [(1,)] if "information_schema" in sql else []


def test_default_is_5000_ms():
    assert migrations.lock_timeout_ms({}) == 5000
    assert migrations.lock_timeout_ms({migrations.LOCK_TIMEOUT_ENV: "  "}) == 5000


@pytest.mark.parametrize("raw,ms", [("1", 1), ("2500", 2500), ("10000", 10000), (" 750 ", 750)])
def test_a_value_in_range_is_read(raw, ms):
    assert migrations.lock_timeout_ms({migrations.LOCK_TIMEOUT_ENV: raw}) == ms


@pytest.mark.parametrize("raw", ["0", "10001", "-5", "5s", "1e3", "5000ms", "abc"])
def test_a_value_out_of_range_or_malformed_is_refused(raw):
    with pytest.raises(ValueError, match=migrations.LOCK_TIMEOUT_ENV):
        migrations.lock_timeout_ms({migrations.LOCK_TIMEOUT_ENV: raw})


def test_the_statement_is_local_to_the_transaction():
    assert migrations.lock_statement({migrations.LOCK_TIMEOUT_ENV: "3000"}) == "SET LOCAL lock_timeout = '3000ms'"


def test_apply_sets_the_lock_timeout_before_any_alter(monkeypatch):
    monkeypatch.setenv(migrations.LOCK_TIMEOUT_ENV, "4000")
    rec = _Recorder()
    migrations.apply(rec)
    assert rec.sql[0] == "SET LOCAL lock_timeout = '4000ms'"
    assert sum(s.startswith("SET LOCAL lock_timeout") for s in rec.sql) == 1


def test_apply_uses_the_default_when_unset(monkeypatch):
    monkeypatch.delenv(migrations.LOCK_TIMEOUT_ENV, raising=False)
    rec = _Recorder()
    migrations.apply(rec)
    assert rec.sql[0] == "SET LOCAL lock_timeout = '5000ms'"


def test_apply_refuses_before_any_statement_on_a_bad_value(monkeypatch):
    monkeypatch.setenv(migrations.LOCK_TIMEOUT_ENV, "60000")
    rec = _Recorder()
    with pytest.raises(ValueError):
        migrations.apply(rec)
    assert rec.sql == []
