"""The read log's settings: off by default, and a contradiction refuses the start."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from vexa_meeting_api.boot import loops_outbound, settings, wiring
from vexa_meeting_api.boot.settings import ReadLogSettings
from vexa_meeting_api.machinery.infra.declared_settings import ConfigError
from vexa_meeting_api.machinery.read_log import ReadLog
from vexa_meeting_api.machinery.read_log.fakes import InMemoryReadRows


@pytest.mark.parametrize("env", [{}, {"READ_LOG_ENABLED": "", "READ_LOG_STRICT": "", "READ_LOG_KEEP_DAYS": "",
                                      "READ_LOG_DATABASE_URL": ""}])
def test_the_log_is_off_unless_it_is_switched_on(env):
    assert settings.read_log_settings(env) == ReadLogSettings(False, False, None, None)


def test_every_setting_is_read():
    env = {"READ_LOG_ENABLED": "true", "READ_LOG_STRICT": "true", "READ_LOG_KEEP_DAYS": "30",
           "READ_LOG_DATABASE_URL": "postgres://writer:p@db:5432/vexa"}
    assert settings.read_log_settings(env) == ReadLogSettings(
        True, True, 30, "postgresql+asyncpg://writer:p@db:5432/vexa")


@pytest.mark.parametrize("env", [{"READ_LOG_STRICT": "true"},
                                 {"READ_LOG_DATABASE_URL": "mysql://writer:planted-password@db/vexa"},
                                 {"READ_LOG_DATABASE_URL": "postgresql://w:planted-password@db/vexa?sslmode=require"}])
def test_a_setting_that_cannot_hold_refuses_the_start(env):
    with pytest.raises(ConfigError) as refused:
        settings.read_log_settings(env)
    assert "planted-password" not in str(refused.value)


@pytest.mark.parametrize("enabled,url,engines", [(False, "postgresql+asyncpg://w@db/vexa", 0), (True, None, 0),
                                                 (True, "postgresql+asyncpg://w@db/vexa", 1)])
def test_a_login_of_its_own_gets_a_small_pool_only_when_it_is_used(monkeypatch, enabled, url, engines):
    made = []
    monkeypatch.setattr(wiring, "build_engine", lambda address, **pool: made.append(pool))
    log = wiring._read_log(SimpleNamespace(read_log=ReadLogSettings(enabled, False, None, url)), object(), None)
    assert log.enabled is enabled and made == [{"pool_size": 1, "max_overflow": 2}] * engines


def test_the_expiry_runs_with_the_log_off_and_not_without_a_table():
    rows = InMemoryReadRows()
    one_pass = loops_outbound.read_log_expiry(SimpleNamespace(read_log=ReadLog(rows)))
    asyncio.run(one_pass())
    assert loops_outbound.read_log_expiry(SimpleNamespace(read_log=ReadLog())) is None
    assert loops_outbound.read_log_expiry(SimpleNamespace(read_log=None)) is None
