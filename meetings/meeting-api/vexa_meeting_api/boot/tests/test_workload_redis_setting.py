"""meeting-api refuses an unknown REDIS_WORKLOAD_ACL at boot: a typo or a capital letter never reads as the default."""
from __future__ import annotations

import pytest

from vexa_meeting_api.boot import settings, wiring
from vexa_meeting_api.machinery.infra.declared_settings import ConfigError


@pytest.mark.parametrize("env, mode", [
    ({}, "per-workload"),                                   # unset → the default
    ({"REDIS_WORKLOAD_ACL": ""}, "per-workload"),           # empty → the default
    ({"REDIS_WORKLOAD_ACL": "per-workload"}, "per-workload"),
    ({"REDIS_WORKLOAD_ACL": "shared"}, "shared"),
    ({"REDIS_WORKLOAD_ACL": "  shared\n"}, "shared"),       # surrounding whitespace is a carrier artefact
])
def test_the_two_modes_and_the_default_are_read(env, mode):
    assert settings.redis_workload_acl(env) == mode


@pytest.mark.parametrize("value", ["Shared", "share", "per_workload", "off", "none", "shared,per-workload"])
def test_any_other_value_refuses_the_boot(value):
    with pytest.raises(ConfigError) as exc:
        settings.redis_workload_acl({"REDIS_WORKLOAD_ACL": value})
    assert repr(value) in str(exc.value)          # the operator is told which value was refused


def test_the_production_app_checks_it_before_building_anything(monkeypatch):
    """The refusal is at BOOT: `build_production_app` raises before it opens a database engine or a
    Redis client — a misread mode never reaches a spawn."""
    monkeypatch.setattr(settings, "require_config", lambda env=None: None)
    monkeypatch.setenv("REDIS_WORKLOAD_ACL", "Shared")

    def _no_engine(*a, **k):  # pragma: no cover — reaching it is the failure
        raise AssertionError("an engine was built before REDIS_WORKLOAD_ACL was checked")

    monkeypatch.setattr(wiring, "build_engine", _no_engine)
    with pytest.raises(ConfigError):
        wiring.build_production_app()
