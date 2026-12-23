"""Fixtures: a broker over a temporary state dir, four role keys, and an in-memory store.

`signed(role, method, path, body)` signs a request exactly as the real callers do, with the
vendored credential-broker.v1 signer; an agent-role request also carries the gateway's
signed identity for its actor (gateway-identity.v1), as agent-api forwards it. Tests never mount a
real key or reach a network.
"""
from __future__ import annotations

import base64
import copy
import json
import time
import uuid
from pathlib import Path
from typing import Optional

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import mldsa
from fastapi.testclient import TestClient

from credential_broker import assertion, connections as cx, identity_token
from credential_broker.app import create_app
from credential_broker.broker import Broker
from credential_broker.settings import Settings
from credential_broker.store import Record, StoreUnavailable

CONTRACT = Path(__file__).resolve().parents[2] / "shared" / "contracts" / "credential-broker.v1"
GOOGLE = {"client_id": "fixture-client.apps.googleusercontent.com", "client_secret": "fixture-client-secret"}
REDIRECT = "https://app.example.test/api/auth/callback/google"
#: A made-up service whose grants the broker makes from data alone (calendar as data, R2): its Connection declares
#: `credential.oauth2`, the deployment pins it, and the client "acme" is the deployment's pair.
ACME_PROVIDER = "acme_cal"
ACME_CLIENT = {"client_id": "fixture-acme-client", "client_secret": "fixture-acme-secret"}
ACME_OAUTH2 = {
    "client": "acme",
    "authorize": "https://login.acme-cal.test/oauth/authorize",
    "token": "https://login.acme-cal.test/oauth/token",
    "scopes": ["https://acme-cal.test/scope/items.read", "https://acme-cal.test/scope/lists.read"],
    "params": {"access_type": "offline", "prompt": "consent"},
    "account": {"call": "me.get", "at": "owner.email"},
}
ACME = {
    "kind": "Connection", "name": "acme-cal", "host": "api.acme-cal.test", "auth": "person", "grant_days": 365,
    "credential": {"provider": ACME_PROVIDER, "oauth2": ACME_OAUTH2},
    "calls": {
        "items.list": {"method": "GET", "path": "/v1/items", "args": ["since"], "money": False},
        "me.get": {"method": "GET", "path": "/v1/me", "money": False, "keep": ["owner.email"]},
    },
}
#: the made-up client's allow-list on the test deployment (oauth_clients.v1), and in broker.v1's own list (ACME_CONTRACT, added by the
#: autouse fixture `_acme_in_the_contract`: a test-only client, so no real endpoint is called)
ACME_ALLOW = {"authorize": [ACME_OAUTH2["authorize"]], "exchange": [ACME_OAUTH2["token"]],
              "params": {"access_type": ["offline"], "prompt": ["consent", "select_account consent"]},
              "scopes": ACME_OAUTH2["scopes"] + ["https://acme-cal.test/scope/items.write"],
              "connections": {"acme-cal": {"scopes": ACME_OAUTH2["scopes"] + ["https://acme-cal.test/scope/items.write"],
                                           "paths": ["/v1/"]}}}
ACME_CONTRACT = {"authorize": ("https://login.acme-cal.test/oauth/authorize",), "exchange": ("https://login.acme-cal.test/oauth/token",),
                 "scopes": frozenset("https://acme-cal.test/scope/" + s for s in ("items.read", "lists.read", "items.write", "everything"))
                 | {"items.list", "items.read", "offline_access"}}


def with_acme(schema: dict) -> dict:
    """broker.v1's schema with the made-up client in its allow-list, as ACME_CONTRACT puts it in connections.CONTRACT_CLIENTS"""
    s = copy.deepcopy(schema)
    o = s["$defs"]["oauth2"]
    o["properties"]["client"]["enum"] = o["properties"]["client"]["enum"] + ["acme"]
    o["allOf"].append({"if": {"properties": {"client": {"const": "acme"}}, "required": ["client"]},
                       "then": {"properties": {"authorize": {"const": ACME_CONTRACT["authorize"][0]},
                                               "token": {"const": ACME_CONTRACT["exchange"][0]},
                                               "scopes": {"items": {"enum": sorted(ACME_CONTRACT["scopes"])}}}}})
    return s
#: The default actor `signed` calls as. A record seeded straight into the store names it as its owner,
#: as every record the broker writes for a connection does.
OWNER = "product-user"
#: The two senders the hook tests sign as, now plain `hmac` hooks whose spec names their headers (the words `stripe` and `vexa` are gone).
STRIPE_SPEC = {"format": "t-v1", "signature_header": "stripe-signature", "id_field": "id"}
VEXA_SPEC = {"format": "sha256-ts", "signature_header": "x-webhook-signature", "timestamp_header": "x-webhook-timestamp", "id_field": "event_id"}
STRIPE = {"scheme": "hmac", "spec": STRIPE_SPEC}
VEXA = {"scheme": "hmac", "spec": VEXA_SPEC}
SENDERS = {"stripe": STRIPE, "vexa": VEXA}


class FakeStore:
    """Versioned in-memory store with the Store port's semantics, plus a call log."""

    name = "local"

    def __init__(self) -> None:
        self.rows: dict[str, list[dict]] = {}
        self.calls: list[tuple] = []
        self.fail: Optional[str] = None

    def put(self, path: str, data: dict, *, cas: Optional[int] = None) -> Record:
        self.calls.append(("put", path, data, cas))
        if self.fail:
            raise StoreUnavailable(self.fail)
        versions = self.rows.setdefault(path, [])
        if cas is not None and cas != len(versions):
            raise StoreUnavailable("conflict")
        versions.append(json.loads(json.dumps(data)))
        return Record(data=data, version=len(versions), receipt=uuid.uuid4().hex)

    def get(self, path: str, *, version: Optional[int] = None) -> Optional[Record]:
        self.calls.append(("get", path, version))
        if self.fail:
            raise StoreUnavailable(self.fail)
        versions = self.rows.get(path) or []
        if not versions:
            return None
        n = version or len(versions)
        if not 1 <= n <= len(versions):
            return None
        return Record(data=versions[n - 1], version=n, receipt=uuid.uuid4().hex)

    def delete(self, path: str) -> None:
        self.calls.append(("delete", path))
        if self.fail:
            raise StoreUnavailable(self.fail)
        self.rows.pop(path, None)

    def healthy(self) -> bool:
        return not self.fail

    def puts(self, path: str) -> list:
        return [c for c in self.calls if c[0] == "put" and c[1] == path]


#: The gateway's signing key for this session. The broker is given only its public half.
GATEWAY_KEY = identity_token.generate_signing_key()


def gateway_identity(sub: str, *, key=None, workspaces=None, **kw) -> str:
    """X-Vexa-Identity as the gateway signs it for ``sub`` (gateway-identity.v1), with the person's
    shared-workspace memberships when given."""
    claims = {"sub": str(sub), "scopes": ["bot", "tx"]}
    if workspaces:
        claims["workspaces"] = list(workspaces)
    return identity_token.sign(key or GATEWAY_KEY, claims, **kw)


#: ML-DSA-65 keys, made once per session (the gateway's and the core's share them; PQ_NEXT is the rotation key listed beside PQ_KEY; PQ_OTHER is nobody's).
PQ_KEY, PQ_NEXT, PQ_OTHER = (mldsa.MLDSA65PrivateKey.generate() for _ in range(3))


def pq_pem(*keys) -> str:
    return "".join(k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
                   for k in keys)


def pq_header(data: bytes, *, key=None, context=b"brain/request/v2") -> str:
    """Brain-Signature-PQ as the core sends it over the body `data`."""
    return "mldsa65=" + base64.urlsafe_b64encode((key or PQ_KEY).sign(data, context)).rstrip(b"=").decode()


def gateway_identity_v2(sub: str, *, ed=None, pq=None, kid="", context=b"gateway-identity/v2", swap=None, now=None) -> str:
    """The hybrid X-Vexa-Identity: v2.<claims>.<ed25519>.<mldsa65>, both over the same prefix. `swap` is another v2 token whose
    ML-DSA half replaces this one's."""
    b64u = identity_token._b64u
    t = int(now if now is not None else time.time())
    claims = {"sub": sub, "scopes": ["bot", "tx"], "typ": identity_token.TYPE, "iat": t, "exp": t + 60,
              "kid": kid or identity_token.pq_kid((pq or PQ_KEY).public_key())}
    prefix = "v2." + b64u(json.dumps(claims, sort_keys=True, separators=(",", ":")).encode())
    token = prefix + "." + b64u((ed or GATEWAY_KEY).sign(prefix.encode())) + "." + b64u((pq or PQ_KEY).sign(prefix.encode(), context))
    return token.rsplit(".", 1)[0] + "." + swap.rsplit(".", 1)[1] if swap else token


def write_keys(root: Path) -> dict:
    files = {}
    pub = root / "identity-public-key.pem"
    pub.write_bytes(identity_token.public_key_pem(GATEWAY_KEY))
    files["identity"] = str(pub)
    pq = root / "identity-pq-public-key.pem"
    pq.write_text(pq_pem(PQ_KEY))
    files["identity_pq"] = str(pq)
    for role in ("agent", "human", "sensors"):
        p = root / f"{role}.key"
        p.write_text(f"fixture-{role}-key-" + "0123456789abcdef" * 3 + "\n")
        files[role] = str(p)
    return files


@pytest.fixture
def keys(tmp_path) -> dict:
    return write_keys(tmp_path)


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


@pytest.fixture
def settings(tmp_path, keys) -> Settings:
    secret = tmp_path / "acme-client-secret"
    secret.write_text(ACME_CLIENT["client_secret"] + "\n")
    return Settings(state_dir=tmp_path / "state", key_files={r: keys[r] for r in ("agent", "human", "sensors")},
                    store="local", store_key_file="unused",
                    google_client_id=GOOGLE["client_id"], google_client_secret=GOOGLE["client_secret"],
                    product_redirect=REDIRECT, identity_public_key_file=keys["identity"],
                    oauth_allow={"acme": ACME_ALLOW}, oauth_clients={"acme": (ACME_CLIENT["client_id"], str(secret))})


def nodes(*bodies) -> cx.Connections:
    """the running Connections, as the follower would have read them from the core"""
    c = cx.Connections("http://core:8000", "/nonexistent", "11111111-1111-4111-8111-111111111111")
    c._by_name = {b["name"]: b for b in bodies}
    return c


@pytest.fixture
def acme_pinned(monkeypatch):
    """the image's host pin file, plus the made-up service's"""
    calls = {c: cx.digest(d) for c, d in ACME["calls"].items()}     # each call pinned by its sha256 (call_unpinned)
    monkeypatch.setattr(cx, "PINS", {**cx.PINS, "acme-cal": {"host": ACME["host"], "key_header": None, "calls": calls},
                                     "acme-cal-2": {"host": ACME["host"], "key_header": None, "calls": calls}})


@pytest.fixture
def broker(settings, store, acme_pinned) -> Broker:
    b = Broker(settings, store)
    b.nodes = nodes(ACME)
    return b


@pytest.fixture
def client(broker) -> TestClient:
    return TestClient(create_app(broker, routes="brain"))


@pytest.fixture
def signed(client, keys):
    def call(role, method, path, body=None, *, actor="product-user", session="browser-session",
             key_role=None, at=None, nonce=None, headers=None, identity="signed"):
        raw = json.dumps(body, separators=(",", ":")).encode() if body is not None else b""
        kr = key_role or role
        # a role whose key this broker no longer holds (git, bots, signals: deleted on R21) signs
        # with a key of its own the broker never loaded
        key = Path(keys[kr]).read_bytes().strip() if kr in keys else ("unloaded-" + kr + "-key-" + "0" * 40).encode()
        header = assertion.sign(key, role=role, actor=actor, session=session, method=method, path=path,
                                body=raw, at=at, nonce=nonce)
        h = {assertion.HEADER: header, "Content-Type": "application/json"}
        # agent-api forwards the gateway's signature over the person on every agent-role call;
        # `identity=None` sends none, any other string is sent verbatim.
        if role == "agent" and identity == "signed":
            h[identity_token.HEADER] = gateway_identity(actor)
        elif identity not in (None, "signed"):
            h[identity_token.HEADER] = identity
        h.update(headers or {})
        return client.request(method, path, content=raw, headers=h, follow_redirects=False)
    return call


@pytest.fixture
def connection(signed):
    """Create a connection as the agent; returns its id."""
    def make(provider=ACME_PROVIDER, label="Fixture", actor="product-user"):
        r = signed("agent", "POST", "/api/setup", {"provider": provider, "label": label}, actor=actor)
        assert r.status_code == 200, r.text
        return r.json()["connection_id"]
    return make


@pytest.fixture
def stored_row(broker):
    """a connection row of any store name, as an older broker wrote it (no setup, no consent)"""
    def make(provider, actor="product-user", label="Fixture"):
        import time
        cid = uuid.uuid4().hex
        broker.sql("INSERT INTO connections(id,actor,session,label,status,created,provider,setup_request,touched)"
                   " VALUES (?,?,?,?,?,?,?,?,?)", (cid, actor, "browser-session", label, "awaiting_user", time.time(), provider,
                                                   uuid.uuid4().hex, time.time()))
        return cid
    return make


@pytest.fixture
def ready(broker):
    """Mark a connection ready at a given store version (bypassing consent, for read paths)."""
    def mark(cid, version=1):
        broker.sql("UPDATE connections SET status='ready', version=? WHERE id=?", (version, cid))
    return mark


def golden(name: str) -> dict:
    return json.loads((CONTRACT / "golden" / name).read_text())


def schema() -> dict:
    return json.loads((CONTRACT / "credential-broker.schema.json").read_text())


@pytest.fixture(autouse=True)
def _acme_in_the_contract(monkeypatch):
    """the made-up client in broker.v1's allow-list, for the tests only (the real list is google)"""
    monkeypatch.setitem(cx.CONTRACT_CLIENTS, "acme", ACME_CONTRACT)


@pytest.fixture(autouse=True)
def _no_owner_read(monkeypatch):
    """Offline by default: the consent and list paths make the Connection's declared owner call
    (providers.owner_of); a test that cares patches it itself."""
    from credential_broker import providers
    monkeypatch.setattr(providers, "owner_of", lambda node, o, value, person: "")
