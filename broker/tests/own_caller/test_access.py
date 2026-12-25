"""Who may call what in the deployment `own`: each role opens its own routes, a hand-out is there only with its key, and the other
deployments have none of it."""
from __future__ import annotations

import json
from dataclasses import replace
from importlib import resources
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from vexa_broker import main
from vexa_broker import routes as route_table
from vexa_broker.app import create_app
from vexa_broker.broker import Broker as CommonBroker
from vexa_broker.config_preflight import ConfigError
from vexa_broker.connect import consent
from vexa_broker.door import assertion
from vexa_broker.door.refusals import OWN_ROUTE
from vexa_broker.own_caller import Broker

PEOPLE, PERSON = {"agent", "human"}, {"human"}
ROLES = ("agent", "human", "git", "bots", "sensors")
CID = "0123456789abcdef0123456789abcdef"
GIT, MAIL = "/api/internal/git-secret", "/api/internal/mail/smtp-credential"
#: Every route of the deployment but the probes, and the roles it answers.
OPENS = {
    ("GET", "/api/connections"): PEOPLE, ("POST", "/api/setup"): PEOPLE,
    ("GET", "/api/preferences"): PEOPLE, ("POST", "/api/preferences"): PEOPLE,
    ("POST", "/api/connections/{cid}/request"): PEOPLE, ("POST", "/api/connections/{cid}/prepare"): PEOPLE,
    ("POST", "/api/connections/{cid}/custom-secret"): PERSON, ("POST", "/api/connections/{cid}/oauth-application"): PERSON,
    ("POST", "/api/connections/{cid}/authorize"): PERSON, ("GET", "/api/auth/callback/google"): PERSON,
    ("POST", "/api/connections/{cid}/disconnect"): PERSON, ("POST", "/api/connections/{cid}/delete"): PERSON,
    ("POST", "/api/connections/{cid}/read"): PEOPLE, ("POST", "/api/connections/{cid}/draft"): PEOPLE,
    ("POST", "/api/connections/{cid}/draft-update"): PEOPLE, ("POST", "/api/connections/{cid}/calendar-event"): PEOPLE,
    ("POST", "/api/connections/{cid}/call"): PEOPLE,
    ("GET", "/api/sensor-grants"): PEOPLE, ("POST", "/api/sensor-grants"): PEOPLE,
    ("POST", "/api/sensor-grants/{grant_id}/revoke"): PEOPLE,
    ("POST", "/api/internal/sensor/calendar-changes"): {"sensors"},
    ("POST", MAIL): {"sensors"}, ("POST", GIT): {"git"}, ("POST", "/api/internal/bot-account"): {"bots"},
    ("POST", "/api/internal/livekit-server"): {"bots"},
    ("POST", "/api/internal/default-credential"): {"git", "bots", "sensors"},
}
SPEC = json.loads((resources.files("vexa_broker") / "broker-routes.v1.json").read_text())


def test_the_table_above_is_the_whole_deployment(client):
    assert route_table.table(client.app) == set(OPENS) | {("GET", "/health"), ("GET", "/ready")}


@pytest.mark.parametrize("route", sorted(OPENS), ids=" ".join)
def test_a_route_answers_its_own_roles_and_no_other(signed, route):
    method, path = route
    path = path.replace("{cid}", CID).replace("{grant_id}", CID)
    body = {} if method == "POST" else None
    for role in ROLES:
        answer = signed(role, method, path, body, actor="2")
        status = answer.status_code
        if role in OPENS[route]:
            # the consent callback refuses this call for the state it does not know, not for the role
            assert status not in (401, 403) or "Human setup required" not in answer.text, (role, status)
        else:
            assert status in (403, 422), (role, status)


@pytest.mark.parametrize("route", sorted(OPENS), ids=" ".join)
def test_unsigned_and_mis_signed_calls_are_refused_everywhere(client, signed, route):
    method, path = route
    path = path.replace("{cid}", CID).replace("{grant_id}", CID)
    body = {} if method == "POST" else None
    assert client.request(method, path, json=body).status_code in (401, 422)
    for role in ROLES:
        other = "git" if role != "git" else "agent"
        assert signed(role, method, path, body, key_role=other).status_code in (401, 422)


def _client(settings, store, **change):
    return TestClient(create_app(Broker(replace(settings, **change), store), routes="own"))


def _post(client, keys, role, path, body):
    raw = json.dumps(body).encode()
    key = Path(keys[role]).read_bytes().strip()
    return client.post(path, content=raw, headers={"Content-Type": "application/json", assertion.HEADER: assertion.sign(
        key, role=role, actor="2", session="s", method="POST", path=path, body=raw)}).status_code


def test_a_hand_out_is_not_there_without_its_key(settings, store, keys):
    no_git = _client(settings, store, git_key_file="")
    assert _post(no_git, keys, "git", GIT, {}) == 401 and _post(no_git, keys, "human", GIT, {}) == 404
    assert _post(no_git, keys, "sensors", MAIL, {"name": "smtp"}) == 404      # nothing is saved under the name
    people = {r: keys[r] for r in ("agent", "human")}
    no_mail = _client(settings, store, key_files=people)
    assert _post(no_mail, keys, "sensors", MAIL, {}) == 401 and _post(no_mail, keys, "human", MAIL, {}) == 404
    assert GIT in {p for _, p in route_table.table(no_mail.app)}


def test_a_role_without_a_key_file_is_off(settings, store, keys):
    bare = _client(settings, store, key_files={r: keys[r] for r in ("agent", "human")}, git_key_file="", bots_key_file="")
    for role in ("git", "bots", "sensors"):
        for path in ("/api/internal/default-credential", "/api/internal/bot-account", "/api/internal/sensor/calendar-changes"):
            assert _post(bare, keys, role, path, {}) in (401, 422), (role, path)


@pytest.mark.parametrize("mine", ["git", "bots"])
@pytest.mark.parametrize("theirs", ["agent", "human", "sensors"])
def test_one_key_for_two_roles_refuses_the_boot(tmp_path, keys, mine, theirs):
    (tmp_path / "store.key").write_text("5" * 64)
    env = {"VEXA_CONNECTIONS_ROUTES": "own", "VEXA_CONNECTIONS_STATE_DIR": str(tmp_path / "s"),
           "VEXA_CONNECTIONS_STORE_KEY_FILE": str(tmp_path / "store.key"),
           "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE": keys["identity"],
           **{f"VEXA_CONNECTIONS_{r.upper()}_KEY_FILE": keys[r] for r in ROLES}}
    env[f"VEXA_CONNECTIONS_{mine.upper()}_KEY_FILE"] = keys[theirs]
    with pytest.raises(ConfigError, match="holds another role's key"):
        main.build_app(env)


def test_only_own_has_a_route_of_this_folder(broker):
    mine = {(r["method"], r["path"]) for r in SPEC["routes"] if r.get("deployments") == ["own"]}
    assert len(mine) == 13 and mine < set(OPENS)
    for deployment in ("brain", "bots"):
        assert not mine & route_table.table(create_app(broker, routes=deployment))


def _asked(deployment):
    """The routes of `own` that ``deployment`` does not have."""
    return sorted((r["method"], r["path"]) for r in SPEC["routes"] if "own" in r.get("deployments", ()) and deployment not in r["deployments"])


@pytest.mark.parametrize("deployment", ["brain", "bots"])
def test_a_call_of_an_own_route_elsewhere_is_told_the_setting_and_nothing_else(settings, store, keys, deployment):
    """One answer for everybody, made before a key or a body is looked at; no route opens and nothing is read."""
    client = TestClient(create_app(CommonBroker(settings, store), routes=deployment))
    asked = _asked(deployment)
    assert len(asked) == (13 if deployment == "brain" else 23)
    store.put("git/pat/2", {"value": "kept"})
    store.calls.clear()
    for method, path in asked:
        path = path.replace("{cid}", CID).replace("{grant_id}", CID)
        answers = [client.request(method, path), client.request(method, path, content=b"not json"),
                   client.request(method, path, headers={assertion.HEADER: "forged"})]
        for role in ROLES:
            raw = json.dumps({"name": "pat/2", "action": "get"}).encode()
            header = assertion.sign(Path(keys[role]).read_bytes().strip(), role=role, actor="2", session="s", method=method, path=path, body=raw)
            answers.append(client.request(method, path, content=raw, headers={assertion.HEADER: header}))
        for answer in answers:
            assert answer.status_code == 404 and answer.json() == OWN_ROUTE, (method, path, answer.text)
    assert "VEXA_CONNECTIONS_ROUTES=own" in OWN_ROUTE["detail"] and OWN_ROUTE["reason"] == "route_not_served"
    assert store.calls == []
    assert not {(m, p) for m, p in asked} & route_table.table(client.app)


def test_the_bots_key_still_reaches_nothing_else(settings, store, keys):
    for deployment in ("brain", "bots"):
        client = TestClient(create_app(CommonBroker(settings, store), routes=deployment))
        assert _post(client, keys, "bots", "/api/internal/no-such-route", {}) == 401
        assert _post(client, keys, "bots", GIT, {}) == 404 and _post(client, keys, "bots", MAIL, {}) == 404
        assert _post(client, keys, "bots", "/api/internal/default-credential", {"action": "read", "owner": "user:1"}) == 200


@pytest.mark.parametrize("deployment,roles,named", [
    ("bots", ("agent", "human"), "AGENT"), ("bots", ("git",), "GIT"), ("brain", ("agent", "human", "git"), "GIT"), ("", ("agent", "human", "git"), "GIT")])
def test_the_keys_of_such_a_caller_without_the_setting_refuse_the_boot(tmp_path, keys, deployment, roles, named):
    (tmp_path / "store.key").write_text("5" * 64)
    env = {"VEXA_CONNECTIONS_STATE_DIR": str(tmp_path / "s"), "VEXA_CONNECTIONS_STORE_KEY_FILE": str(tmp_path / "store.key"),
           "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE": keys["identity"], "VEXA_CONNECTIONS_BOTS_KEY_FILE": keys["bots"],
           **{f"VEXA_CONNECTIONS_{r.upper()}_KEY_FILE": keys[r] for r in roles}}
    if deployment:
        env["VEXA_CONNECTIONS_ROUTES"] = deployment
    with pytest.raises(ConfigError, match=f"VEXA_CONNECTIONS_{named}_KEY_FILE.*set VEXA_CONNECTIONS_ROUTES=own"):
        main.build_app(env)


def test_an_unfinished_setup_is_one_condition_wherever_it_is_asked():
    """The rows a new setup may replace are those the list of connections hides when they are old."""
    asked = []
    consent.live_pending(SimpleNamespace(sql=lambda query, *a, **k: asked.append(query)), "person", "custom_secret")
    assert consent.PENDING in asked[0]
