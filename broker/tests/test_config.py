"""Configuration: the boot refuses what it cannot honour, the declaration names every key the
settings read, and a configured environment builds a working app end to end with the real
encrypted store."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import VEXA, write_keys
from vexa_broker.door import assertion, identity_token
from vexa_broker import main, settings as settings_module
from vexa_broker.config_preflight import ConfigError

SRC = Path(settings_module.__file__).parent
DECLARED = {k["key"] for k in json.loads((SRC / "config.v1.json").read_text())["keys"]}


def env_for(tmp_path, **over):
    keys = write_keys(tmp_path)
    store_key = tmp_path / "store.key"
    store_key.write_text("ab" * 32)
    env = {"VEXA_CONNECTIONS_AGENT_KEY_FILE": keys["agent"], "VEXA_CONNECTIONS_HUMAN_KEY_FILE": keys["human"],
           "VEXA_CONNECTIONS_ROUTES": "brain",
           "VEXA_CONNECTIONS_STATE_DIR": str(tmp_path / "state"),
           "VEXA_CONNECTIONS_STORE_KEY_FILE": str(store_key),
           "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE": keys["identity"]}
    env.update(over)
    return {k: v for k, v in env.items() if v is not None}, keys


def test_every_key_settings_reads_is_declared():
    read = set(re.findall(r'"(VEXA_(?:(?:CONNECTIONS|GATEWAY_IDENTITY|OAUTH)_[A-Z_<>]+|PQ_MODE)|INFERENCE_QUOTAS)"',
                          "".join((SRC / f).read_text() for f in ("settings.py", "main.py", "connections/catalog.py", "calls/model.py"))))
    # one pair per OAuth client: described by the key that lists the clients
    read -= set(settings_module.CLIENT_ENV)
    assert read and read <= DECLARED
    assert DECLARED <= read, "a declared key nobody reads is a dead surface"


@pytest.mark.parametrize("over,needle", [
    ({"VEXA_CONNECTIONS_AGENT_KEY_FILE": None}, "VEXA_CONNECTIONS_AGENT_KEY_FILE"),
    ({"VEXA_CONNECTIONS_HUMAN_KEY_FILE": ""}, "VEXA_CONNECTIONS_HUMAN_KEY_FILE"),
    ({"VEXA_CONNECTIONS_STORE_KEY_FILE": None}, "VEXA_CONNECTIONS_STORE_KEY_FILE"),
    ({"VEXA_CONNECTIONS_STORE": "openbao"}, "VEXA_CONNECTIONS_OPENBAO_ADDR"),
    ({"VEXA_CONNECTIONS_STORE": "openbao", "VEXA_CONNECTIONS_OPENBAO_ADDR": "http://openbao:8200",
      "VEXA_CONNECTIONS_OPENBAO_TOKEN_FILE": "/run/vexa-openbao/token"}, "VEXA_CONNECTIONS_OPENBAO_ADDR must be https"),
    ({"VEXA_CONNECTIONS_STORE": "vault"}, "`local` or `openbao`"),
    ({"VEXA_CONNECTIONS_STORE_KEY_FILE": "/nonexistent/store.key"}, "64 hex characters"),
    ({"VEXA_CONNECTIONS_PRODUCT_REDIRECT": "http://app.example.test/api/auth/callback/google"}, "PRODUCT_REDIRECT"),
    ({"VEXA_OAUTH_CLIENT_ACME_ID": "acme-id"}, "are set together, for ACME"),
    # an image rolled ahead of its env and ConfigMap stops, never runs with OAuth off
    ({"VEXA_OAUTH_PINS_FILE": "/run/vexa-oauth/oauth-pins.v1.json"}, "VEXA_OAUTH_PINS_FILE (oauth_pins.v1) is retired"),
    ({"VEXA_OAUTH_CLIENT_GOOGLE_ID": "google-id", "VEXA_OAUTH_CLIENT_GOOGLE_SECRET_FILE": "/run/google"},
     "an OAuth client pair is set (GOOGLE) and VEXA_OAUTH_CLIENTS_FILE is not"),
    ({"VEXA_OAUTH_CLIENT_ACME_SECRET_FILE": "/run/acme"}, "are set together, for ACME"),
    ({"VEXA_OAUTH_CLIENTS_FILE": "/nonexistent/oauth-clients.v1.json"}, "VEXA_OAUTH_CLIENTS_FILE must name an oauth_clients.v1 file"),
    ({"VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE": None}, "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE"),
    ({"VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE": "/nonexistent/identity.pem"}, "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE"),
    # the route list is required; no default mounts anything (the old default was every route)
    ({"VEXA_CONNECTIONS_ROUTES": None}, "VEXA_CONNECTIONS_ROUTES"),
    ({"VEXA_CONNECTIONS_ROUTES": "all"}, "VEXA_CONNECTIONS_ROUTES"),
    ({"VEXA_CONNECTIONS_ROUTES": "bots", "VEXA_CONNECTIONS_AGENT_KEY_FILE": None, "VEXA_CONNECTIONS_HUMAN_KEY_FILE": None},
     "VEXA_CONNECTIONS_BOTS_KEY_FILE"),
    # the screen's policy file: missing, or not fastapi-guard's config
    ({"VEXA_CONNECTIONS_SCREEN": "/nonexistent/guard.v1.json"}, "VEXA_CONNECTIONS_SCREEN"),
    ({"VEXA_CONNECTIONS_SCREEN": str(Path(__file__).resolve().parents[1] / "pyproject.toml")}, "VEXA_CONNECTIONS_SCREEN"),
])
def test_boot_refuses_an_unusable_configuration(tmp_path, over, needle):
    env, _ = env_for(tmp_path, **over)
    with pytest.raises(ConfigError) as e:
        main.build_app(env)
    assert needle in str(e.value)


def test_configured_environment_serves_with_the_encrypted_store(tmp_path, capsys):
    env, keys = env_for(tmp_path)
    client = TestClient(main.build_app(env))
    assert client.get("/health").json() == {"status": "ok", "service": "credential-broker", "store": "local"}
    human = Path(keys["human"]).read_bytes().strip()
    # a secret the person stores (a hook's signing secret; the custom-secret route is gone)
    body = json.dumps({"label": "Canary", **VEXA, "secret": "STORE-CANARY-SECRET"}).encode()
    h = {"Content-Type": "application/json",
         assertion.HEADER: assertion.sign(human, role="human", actor="9", session="s", method="POST", path="/api/hooks", body=body)}
    r = client.post("/api/hooks", content=body, headers=h)
    assert r.status_code == 200 and "secret" not in r.json()
    state = tmp_path / "state"
    for f in ("secrets.sqlite", "metadata.sqlite"):
        assert b"STORE-CANARY-SECRET" not in (state / f).read_bytes()
    assert (state / "state-hmac.key").stat().st_mode & 0o077 == 0
    out = capsys.readouterr().out
    assert "STORE-CANARY-SECRET" not in out
    stored = [json.loads(l) for l in out.splitlines() if '"connection_audit"' in l and '"stored"' in l]
    assert stored and stored[-1]["fields"]["action"] == "hooks.create" and stored[-1]["fields"]["store"] == "local"


def test_boot_refuses_the_published_rfc8032_identity_key(tmp_path):
    """gateway-identity.v1's goldens are made with RFC 8032 TEST 1, whose seed is printed in the RFC.
    A broker verifying with its public half would accept identities anybody can sign."""
    published = tmp_path / "rfc8032-test1.pem"
    published.write_text(identity_token.PUBLISHED_TEST_KEYS["RFC 8032 section 7.1 TEST 1"])
    env, _ = env_for(tmp_path, VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE=str(published))
    with pytest.raises(ConfigError) as e:
        main.build_app(env)
    assert "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE" in str(e.value) and "RFC 8032" in str(e.value)
    assert "BEGIN" not in str(e.value)


@pytest.mark.parametrize("role", ["agent", "human", "sensors", "bots"])
def test_boot_refuses_a_role_key_published_in_the_contract_vectors(tmp_path, role):
    """credential-broker.v1's SignedAssertionVector goldens carry fixed fixture keys. A role key
    file still holding one would accept assertions anybody who read the repository can sign."""
    published = sorted(assertion.PUBLISHED_KEYS)[0]
    path = tmp_path / f"published-{role}.key"
    path.write_bytes(published + b"\n")
    env, _ = env_for(tmp_path, **{f"VEXA_CONNECTIONS_{role.upper()}_KEY_FILE": str(path)})
    with pytest.raises(ConfigError) as e:
        main.build_app(env)
    assert f"VEXA_CONNECTIONS_{role.upper()}_KEY_FILE" in str(e.value)
    assert published.decode() not in str(e.value), "a refusal must never echo the key"


def _client_file(tmp_path, **clients):
    f = tmp_path / "oauth-clients.v1.json"
    f.write_text(json.dumps({"contract": "oauth_clients.v1", "clients": clients}))
    return str(f)


GMAIL_CLIENT = {"authorize": ["https://accounts.google.com/o/oauth2/v2/auth"], "exchange": ["https://oauth2.googleapis.com/token"],
                "scopes": ["https://www.googleapis.com/auth/gmail.readonly"], "params": {},
                "connections": {"gmail": {"scopes": ["https://www.googleapis.com/auth/gmail.readonly"], "paths": ["/gmail/v1/users/me/"]}}}


def test_an_oauth_client_is_its_named_pair_and_nothing_else(tmp_path):
    env, _ = env_for(tmp_path, VEXA_CONNECTIONS_GOOGLE_CLIENT_ID="sign-id", VEXA_CONNECTIONS_GOOGLE_CLIENT_SECRET="sign-secret")
    st = settings_module.load(env)
    assert settings_module.oauth_client(st, "acme") is None                                   # no pair named: none, never the sign-in pair
    secret = tmp_path / "acme.secret"
    secret.write_text("acme-secret\n")
    env.update(VEXA_OAUTH_CLIENT_ACME_ID="acme-id", VEXA_OAUTH_CLIENT_ACME_SECRET_FILE=str(secret),
               VEXA_OAUTH_CLIENTS_FILE=_client_file(tmp_path, google=GMAIL_CLIENT))
    st = settings_module.load(env)
    assert settings_module.oauth_client(st, "acme") == {"client_id": "acme-id", "client_secret": "acme-secret"}
    assert settings_module.oauth_client(st, "other") is None
    secret.write_text("rotated\n")                                                          # the file is read on every use
    assert settings_module.oauth_client(st, "acme")["client_secret"] == "rotated"
    secret.unlink()
    assert settings_module.oauth_client(st, "acme") is None
    assert settings_module.google_client(st) == {"client_id": "sign-id", "client_secret": "sign-secret"}   # mail Grants, sign-in: unchanged


def test_the_retired_pins_env_beside_the_clients_file_is_not_read(tmp_path):
    env, _ = env_for(tmp_path, VEXA_OAUTH_PINS_FILE="/nonexistent/oauth-pins.v1.json",
                     VEXA_OAUTH_CLIENTS_FILE=_client_file(tmp_path, google=GMAIL_CLIENT))
    assert set(settings_module.load(env).oauth_allow) == {"google"}


def test_the_oauth_client_file_is_read_at_boot(tmp_path):
    f = Path(_client_file(tmp_path, google=GMAIL_CLIENT))
    env, _ = env_for(tmp_path, VEXA_OAUTH_CLIENTS_FILE=str(f))
    assert settings_module.load(env).oauth_allow["google"]["scopes"] == ["https://www.googleapis.com/auth/gmail.readonly"]
    f.write_text(json.dumps({"contract": "oauth_pins.v1", "pins": {}}))
    with pytest.raises(ConfigError) as e:
        settings_module.load(env)
    assert "VEXA_OAUTH_CLIENTS_FILE" in str(e.value)

@pytest.mark.parametrize("over,needle", [
    ({"VEXA_PQ_MODE": "maybe"}, "VEXA_PQ_MODE must be one of"),
    ({"VEXA_PQ_MODE": "require"}, "VEXA_GATEWAY_IDENTITY_PQ_PUBLIC_KEY_FILE"),
])
def test_a_bad_pq_mode_stops_the_boot(tmp_path, over, needle):
    env, _ = env_for(tmp_path, **over)
    with pytest.raises(ConfigError, match=needle):
        settings_module.load(env)


def test_the_pq_mode_defaults_to_off_and_is_read(tmp_path):
    env, keys = env_for(tmp_path)
    assert settings_module.load(env).pq_mode == "off"
    env.update(VEXA_PQ_MODE="require", VEXA_GATEWAY_IDENTITY_PQ_PUBLIC_KEY_FILE=keys["identity_pq"])
    st = settings_module.load(env)
    assert (st.pq_mode, st.identity_pq_public_key_file) == ("require", keys["identity_pq"])
