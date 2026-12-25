"""``python -m vexa_gateway`` names every wrong setting in one message, whichever of them it would read first."""
import pytest
import uvicorn

from vexa_gateway import __main__ as entrypoint
from vexa_gateway import declared_settings


@pytest.fixture
def started(monkeypatch):
    """The servers that were started, with every setting the start requires in place."""
    monkeypatch.setenv("INTERNAL_API_SECRET", "a-real-secret")
    monkeypatch.setenv("VEXA_GATEWAY_IDENTITY_SIGNING_KEY_FILE", "/run/vexa-identity/signing/key.pem")
    monkeypatch.delenv("VEXA_FLOWS_SERVICE_KEY", raising=False)
    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: calls.append((app, options["port"])))
    return calls


@pytest.mark.parametrize("service_key", ["", "a-service-key"])
def test_every_wrong_setting_is_named_at_once(service_key, started, monkeypatch):
    wrong = {"PORT": "wrong-7", "GUARD_ENABLED": "wrong-8", "WS_REAUTH_INTERVAL_SEC": "wrong-9",
             "VEXA_GATEWAY_SERVICE_DOOR_PORT": "98765"}
    for key, value in {**wrong, "VEXA_FLOWS_SERVICE_KEY": service_key}.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(declared_settings.ConfigError) as error:
        entrypoint.main()
    message = str(error.value)
    assert [key for key in wrong if key not in message] == []
    assert [value for value in wrong.values() if value in message] == []
    assert started == []


def test_a_right_port_is_the_one_served(started, monkeypatch):
    monkeypatch.setenv("PORT", "9100")
    entrypoint.main()
    assert started == [("vexa_gateway.adapters:app", 9100)]


def test_the_port_served_when_none_is_set_is_the_declared_default(started, monkeypatch):
    monkeypatch.delenv("PORT", raising=False)
    entrypoint.main()
    declared = next(entry["default"] for entry in declared_settings.declaration["keys"] if entry["key"] == "PORT")
    assert started == [("vexa_gateway.adapters:app", int(declared))]
