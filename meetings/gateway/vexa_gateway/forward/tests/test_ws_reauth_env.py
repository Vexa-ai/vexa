"""WS_REAUTH_INTERVAL_SEC is read from the environment (default 15 s), so prod can lengthen it without a rebuild."""
import importlib

import pytest

import vexa_gateway.forward.multiplex as mux


def test_default_is_15_seconds(monkeypatch):
    monkeypatch.delenv("WS_REAUTH_INTERVAL_SEC", raising=False)
    assert importlib.reload(mux).WS_REAUTH_INTERVAL_SEC == 15.0


def test_env_sets_the_interval(monkeypatch):
    monkeypatch.setenv("WS_REAUTH_INTERVAL_SEC", "120")
    try:
        assert importlib.reload(mux).WS_REAUTH_INTERVAL_SEC == 120.0
    finally:
        monkeypatch.delenv("WS_REAUTH_INTERVAL_SEC", raising=False)
        importlib.reload(mux)


def test_the_bound_itself_is_accepted(monkeypatch):
    monkeypatch.setenv("WS_REAUTH_INTERVAL_SEC", "300")
    try:
        assert importlib.reload(mux).WS_REAUTH_INTERVAL_SEC == 300.0
    finally:
        monkeypatch.delenv("WS_REAUTH_INTERVAL_SEC", raising=False)
        importlib.reload(mux)


@pytest.mark.parametrize("value", ["0", "-1", "300.1", "86400", "inf", "nan"])
def test_a_value_without_a_pause_or_above_the_bound_is_refused(monkeypatch, value):
    monkeypatch.setenv("WS_REAUTH_INTERVAL_SEC", value)
    try:
        with pytest.raises(ValueError, match="WS_REAUTH_INTERVAL_SEC"):
            importlib.reload(mux)
    finally:
        monkeypatch.delenv("WS_REAUTH_INTERVAL_SEC", raising=False)
        importlib.reload(mux)
