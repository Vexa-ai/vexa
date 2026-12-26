"""O-STACK-3 — Admin-api backing-stack eval (testcontainers-PG + FastAPI TestClient).

The golden identity flow against an ephemeral Postgres, asserting the REAL admin-api surface
(vexa_identity.app):

  create user → mint scoped token → /internal/validate (correct user_id + scopes + webhook
  config; HMAC internal-secret REQUIRED + FAIL-CLOSED) → revoke → expired-token rejected →
  invalid scope 422 → admin-tier auth enforced.
"""
import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from vexa_identity import db as app_db
from vexa_identity.app import create_app
from vexa_identity.schema.models import Base
from vexa_identity.schema.sync import ensure_schema_sync

from conftest import requires_docker

pytestmark = requires_docker

ADMIN_TOKEN = "test-admin-token"
INTERNAL_SECRET = "test-internal-secret"


def _dispose_async_engine():
    """Best-effort dispose of the configured async engine (teardown hygiene; never fails a test)."""
    try:
        loop = asyncio.new_event_loop()
        loop.run_until_complete(app_db.get_engine().dispose())
        loop.close()
    except Exception:
        pass


@pytest.fixture()
def client(pg_url, pg_async_url, monkeypatch):
    # Converge the schema synchronously (psycopg URL), then point the async app at the same DB.
    sync_engine = create_engine(pg_url)
    Base.metadata.drop_all(sync_engine)
    ensure_schema_sync(sync_engine, Base)
    sync_engine.dispose()

    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("INTERNAL_API_SECRET", INTERNAL_SECRET)

    app_db.configure(pg_async_url)
    app = create_app()
    with TestClient(app) as c:
        yield c

    _dispose_async_engine()


def _admin(h=None):
    return {"X-Admin-API-Key": ADMIN_TOKEN, **(h or {})}



def _data(resp_or_dict):
    """A person's `data` WITHOUT the onboarding stamp.

    Every account now carries `onboarding_completed_at`, written in the same transaction as the
    account itself so the record that this person was onboarded survives a publish that never lands
    (`events.py`). These assertions are about entitlement, webhooks and side-effect-freedom, so
    they compare the rest — one helper rather than the stamp appearing in seven literals."""
    d = resp_or_dict if isinstance(resp_or_dict, dict) else resp_or_dict.json()
    d = d.get("data", d) if isinstance(d, dict) else d
    return {k: v for k, v in d.items() if k != "onboarding_completed_at"}


def test_golden_identity_flow(client):
    # 1. create user (admin tier)
    r = client.post("/admin/users", headers=_admin(),
                    json={"email": "bob@vexa.ai", "name": "Bob", "max_concurrent_bots": 5})
    assert r.status_code in (200, 201), r.text
    user_id = r.json()["id"]

    # 2. mint a scoped token (bot + tx)
    r = client.post(f"/admin/users/{user_id}/tokens?scopes=bot,tx", headers=_admin())
    assert r.status_code == 201, r.text
    tok = r.json()
    token_value = tok["token"]
    token_id = tok["id"]
    assert token_value.startswith("vxa_bot_")
    assert set(tok["scopes"]) == {"bot", "tx"}

    # 2b. set a webhook (user tier — writes user.data JSONB)
    r = client.put("/user/webhook", headers={"X-API-Key": token_value},
                   json={"webhook_url": "https://example.com/hook",
                         "webhook_secret": "shh",
                         "webhook_events": {"meeting.completed": True}})
    assert r.status_code == 200, r.text

    # 2c. read the config back (self-serve GET) — the secret is MASKED, never in the clear
    r = client.get("/user/webhook", headers={"X-API-Key": token_value})
    assert r.status_code == 200, r.text
    cfg = r.json()
    assert cfg["webhook_url"] == "https://example.com/hook"
    assert cfg["webhook_secret_set"] is True
    assert "shh" not in (cfg["webhook_secret"] or "")
    assert cfg["webhook_events"] == {"meeting.completed": True}

    # 3. /internal/validate — correct secret → user_id + scopes + webhook config surfaced
    r = client.post("/internal/validate", headers={"X-Internal-Secret": INTERNAL_SECRET},
                    json={"token": token_value})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["user_id"] == user_id
    assert set(v["scopes"]) == {"bot", "tx"}
    assert v["max_concurrent"] == 5
    assert v["email"] == "bob@vexa.ai"
    assert v["webhook_url"] == "https://example.com/hook"
    assert v["webhook_secret"] == "shh"
    assert v["webhook_events"] == {"meeting.completed": True}

    # 4. revoke → the same token no longer validates
    r = client.delete(f"/admin/tokens/{token_id}", headers=_admin())
    assert r.status_code == 204, r.text
    r = client.post("/internal/validate", headers={"X-Internal-Secret": INTERNAL_SECRET},
                    json={"token": token_value})
    assert r.status_code == 401


def test_new_user_defaults_to_3_bots(client):
    """A user created without an explicit limit gets the product default of 3
    (raised from 1 — see schema/MIGRATION-0003). /internal/validate surfaces it."""
    r = client.post("/admin/users", headers=_admin(), json={"email": "default-limit@vexa.ai"})
    assert r.status_code in (200, 201), r.text
    assert r.json()["max_concurrent_bots"] == 3
    token = client.post(f"/admin/users/{r.json()['id']}/tokens?scope=bot",
                        headers=_admin()).json()["token"]
    v = client.post("/internal/validate", headers={"X-Internal-Secret": INTERNAL_SECRET},
                    json={"token": token}).json()
    assert v["max_concurrent"] == 3


def test_admin_get_user_by_id_is_exact_side_effect_free_and_authenticated(client):
    created = client.post(
        "/admin/users",
        headers=_admin(),
        json={
            "email": "by-id@vexa.ai",
            "name": "By ID",
            "max_concurrent_bots": 7,
        },
    ).json()
    # A fresh person carries ONE key: the `onboarding.completed` stamp, written in the same
    # transaction as the account so the record of that fact survives a publish that never lands.
    # What this test is about is that nothing ELSE appears and that a read has no side effect.
    assert set(created["data"]) == {"onboarding_completed_at"}

    found = client.get(f"/admin/users/{created['id']}", headers=_admin())
    assert found.status_code == 200, found.text
    assert found.json() == created

    token = client.post(
        f"/admin/users/{created['id']}/tokens?scope=bot",
        headers=_admin(),
    ).json()["token"]
    updated = client.put(
        "/user/webhook",
        headers={"X-API-Key": token},
        json={
            "webhook_url": "https://example.com/by-id",
            "webhook_secret": "never-return-this",
            "webhook_events": {"meeting.completed": True},
        },
    )
    assert updated.status_code == 200, updated.text
    # the webhook view, alongside the 0.12 account record the answer still carries
    assert {k: updated.json()[k] for k in
            ("webhook_url", "webhook_secret_set", "webhook_secret", "webhook_events")} == {
        "webhook_url": "https://example.com/by-id",
        "webhook_secret_set": True,
        "webhook_secret": "********this",
        "webhook_events": {"meeting.completed": True},
    }
    assert "webhook_secret" not in updated.json()["data"]
    assert "never-return-this" not in updated.text

    found = client.get(f"/admin/users/{created['id']}", headers=_admin())
    assert found.status_code == 200, found.text
    assert _data(found) == {
        "webhook_url": "https://example.com/by-id",
        "webhook_events": {"meeting.completed": True},
    }
    assert "never-return-this" not in found.text

    assert client.get(f"/admin/users/{created['id']}").status_code == 403
    assert (
        client.get(
            f"/admin/users/{created['id']}",
            headers={"X-Admin-API-Key": "wrong"},
        ).status_code
        == 403
    )

    missing = client.get("/admin/users/999999", headers=_admin())
    assert missing.status_code == 404
    assert missing.json() == {"detail": "User not found"}

    users_after = client.post(
        "/admin/users",
        headers=_admin(),
        json={"email": "by-id@vexa.ai"},
    )
    assert users_after.status_code == 200
    assert users_after.json() == found.json()


def test_admin_patch_user_merges_entitlement_without_erasing_private_data(client):
    created = client.post(
        "/admin/users",
        headers=_admin(),
        json={"email": "entitlement@vexa.ai", "max_concurrent_bots": 3},
    ).json()
    user_id = created["id"]
    token = client.post(
        f"/admin/users/{user_id}/tokens?scope=bot",
        headers=_admin(),
    ).json()["token"]
    webhook = client.put(
        "/user/webhook",
        headers={"X-API-Key": token},
        json={
            "webhook_url": "https://example.com/entitlement",
            "webhook_secret": "private-hook-secret",
            "webhook_events": {"meeting.completed": True},
        },
    )
    assert webhook.status_code == 200, webhook.text

    patched = client.patch(
        f"/admin/users/{user_id}",
        headers=_admin(),
        json={
            "max_concurrent_bots": 25,
            "data": {
                "subscription_tier": "commitment_25",
                "billing_contract_version": 1,
            },
        },
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["max_concurrent_bots"] == 25
    assert _data(patched) == {
        "webhook_url": "https://example.com/entitlement",
        "webhook_events": {"meeting.completed": True},
        "subscription_tier": "commitment_25",
        "billing_contract_version": 1,
    }
    assert "private-hook-secret" not in patched.text

    validated = client.post(
        "/internal/validate",
        headers={"X-Internal-Secret": INTERNAL_SECRET},
        json={"token": token},
    )
    assert validated.status_code == 200, validated.text
    assert validated.json()["max_concurrent"] == 25
    assert validated.json()["webhook_secret"] == "private-hook-secret"

    for headers, body, expected in (
        ({}, {"max_concurrent_bots": 5}, 403),
        ({"X-Admin-API-Key": "wrong"}, {"max_concurrent_bots": 5}, 403),
        (_admin(), {}, 422),
        (_admin(), {"max_concurrent_bots": -1}, 422),
        (_admin(), {"email": "other@vexa.ai"}, 422),
        (_admin(), {"data": {"webhook_url": "https://attacker.invalid"}}, 422),
        (_admin(), {"data": {"memberships": []}}, 422),
    ):
        rejected = client.patch(
            f"/admin/users/{user_id}",
            headers=headers,
            json=body,
        )
        assert rejected.status_code == expected, rejected.text

    missing = client.patch(
        "/admin/users/999999",
        headers=_admin(),
        json={"max_concurrent_bots": 5},
    )
    assert missing.status_code == 404
    assert missing.json() == {"detail": "User not found"}

    unchanged = client.get(
        f"/admin/users/{user_id}",
        headers=_admin(),
    ).json()
    assert unchanged["max_concurrent_bots"] == 25
    assert _data(unchanged) == _data(patched)


def test_admin_patch_serializes_with_concurrent_foreign_data_update(
    client,
    pg_url,
):
    created = client.post(
        "/admin/users",
        headers=_admin(),
        json={"email": "concurrent-entitlement@vexa.ai"},
    ).json()
    user_id = created["id"]
    engine = create_engine(pg_url)
    connection = engine.connect()
    transaction = connection.begin()
    try:
        connection.execute(
            text("SELECT id FROM users WHERE id = :user_id FOR UPDATE"),
            {"user_id": user_id},
        )
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                client.patch,
                f"/admin/users/{user_id}",
                headers=_admin(),
                json={
                    "max_concurrent_bots": 25,
                    "data": {
                        "subscription_tier": "commitment_25",
                        "billing_contract_version": 1,
                    },
                },
            )
            waiting = False
            deadline = time.monotonic() + 5
            # Autocommit: inside one transaction pg_stat_activity keeps answering what the first read saw.
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
                while time.monotonic() < deadline:
                    waiting = bool(observer.execute(text(
                        "SELECT EXISTS ("
                        "  SELECT 1 FROM pg_stat_activity "
                        "  WHERE pid <> pg_backend_pid() "
                        "    AND state = 'active' "
                        "    AND wait_event_type = 'Lock' "
                        "    AND query ILIKE '%FROM users%' "
                        "    AND query ILIKE '%FOR UPDATE%'"
                        ")"
                    )).scalar_one())
                    if waiting:
                        break
                    time.sleep(0.05)
            assert waiting, "admin patch did not acquire the row-lock contract"
            connection.execute(
                text(
                    "UPDATE users "
                    "SET data = data || CAST(:foreign_patch AS jsonb) "
                    "WHERE id = :user_id"
                ),
                {
                    "user_id": user_id,
                    "foreign_patch": json.dumps({
                        "webhook_url": "https://example.com/concurrent",
                        "webhook_events": {"meeting.completed": True},
                    }),
                },
            )
            transaction.commit()
            patched = future.result(timeout=5)
    finally:
        if transaction.is_active:
            transaction.rollback()
        connection.close()
        engine.dispose()

    assert patched.status_code == 200, patched.text
    assert patched.json()["max_concurrent_bots"] == 25
    assert _data(patched) == {
        "webhook_url": "https://example.com/concurrent",
        "webhook_events": {"meeting.completed": True},
        "subscription_tier": "commitment_25",
        "billing_contract_version": 1,
    }


def test_user_webhook_serializes_with_concurrent_platform_billing_update(
    client,
    pg_url,
):
    created = client.post(
        "/admin/users",
        headers=_admin(),
        json={"email": "concurrent-user-settings@vexa.ai"},
    ).json()
    user_id = created["id"]
    token_value = client.post(
        f"/admin/users/{user_id}/tokens?scope=bot",
        headers=_admin(),
    ).json()["token"]
    engine = create_engine(pg_url)
    connection = engine.connect()
    transaction = connection.begin()
    try:
        connection.execute(
            text("SELECT id FROM users WHERE id = :user_id FOR UPDATE"),
            {"user_id": user_id},
        )
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                client.put,
                "/user/webhook",
                headers={"X-API-Key": token_value},
                json={
                    "webhook_url": "https://example.com/user-settings",
                    "webhook_secret": "test-webhook-secret",
                    "webhook_events": {"meeting.completed": True},
                },
            )
            waiting = False
            deadline = time.monotonic() + 5
            # Autocommit: inside one transaction pg_stat_activity keeps answering what the first read saw.
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
                while time.monotonic() < deadline:
                    waiting = bool(observer.execute(text(
                        "SELECT EXISTS ("
                        "  SELECT 1 FROM pg_stat_activity "
                        "  WHERE pid <> pg_backend_pid() "
                        "    AND state = 'active' "
                        "    AND wait_event_type = 'Lock' "
                        "    AND query ILIKE '%FROM users%' "
                        "    AND query ILIKE '%FOR UPDATE%'"
                        ")"
                    )).scalar_one())
                    if waiting:
                        break
                    time.sleep(0.05)
            assert waiting, "user webhook update did not acquire the row-lock contract"
            connection.execute(
                text(
                    "UPDATE users "
                    "SET data = data || CAST(:billing_patch AS jsonb) "
                    "WHERE id = :user_id"
                ),
                {
                    "user_id": user_id,
                    "billing_patch": json.dumps({
                        "subscription_tier": "commitment_25",
                        "billing_contract_version": 1,
                    }),
                },
            )
            transaction.commit()
            updated = future.result(timeout=5)
    finally:
        if transaction.is_active:
            transaction.rollback()
        connection.close()
        engine.dispose()

    assert updated.status_code == 200, updated.text
    # the webhook view, alongside the 0.12 account record the answer still carries
    assert {k: updated.json()[k] for k in
            ("webhook_url", "webhook_secret_set", "webhook_secret", "webhook_events")} == {
        "webhook_url": "https://example.com/user-settings",
        "webhook_secret_set": True,
        "webhook_secret": "********cret",
        "webhook_events": {"meeting.completed": True},
    }
    assert "webhook_secret" not in updated.json()["data"]
    stored = client.get(f"/admin/users/{user_id}", headers=_admin())
    assert _data(stored) == {
        "subscription_tier": "commitment_25",
        "billing_contract_version": 1,
        "webhook_url": "https://example.com/user-settings",
        "webhook_events": {"meeting.completed": True},
    }
    masked = client.get(
        "/user/webhook",
        headers={"X-API-Key": token_value},
    )
    assert masked.status_code == 200, masked.text
    assert masked.json() == {
        "webhook_url": "https://example.com/user-settings",
        "webhook_secret_set": True,
        "webhook_secret": "********cret",
        "webhook_events": {"meeting.completed": True},
    }


def test_admin_patch_accepts_the_typed_platform_billing_contract(client):
    created = client.post(
        "/admin/users",
        headers=_admin(),
        json={"email": "billing-contract@vexa.ai"},
    ).json()
    billing_data = {
        "updated_by_webhook": 1_777_777_777,
        "stripe_customer_id": "cus_test_contract",
        "stripe_subscription_id": "sub_test_bot",
        "stripe_tx_subscription_id": "sub_test_tx",
        "stripe_payment_method_id": "pm_test_contract",
        "subscription_status": "active",
        "subscription_tier": "commitment_25",
        "subscription_cancel_at_period_end": False,
        "subscription_cancellation_date": None,
        "subscription_current_period_start": 1_777_000_000,
        "subscription_current_period_end": 1_779_000_000,
        "tx_subscription_status": "active",
        "tx_subscription_tier": "transcription_api",
        "tx_subscription_cancel_at_period_end": False,
        "tx_subscription_cancellation_date": None,
        "tx_subscription_current_period_start": 1_777_000_000,
        "tx_subscription_current_period_end": 1_779_000_000,
        "transcription_enabled": True,
        "billing_contract_version": 1,
        "billing_catalog_version": "2026-07-28",
        "pending_commitment_tier": None,
        "pending_commitment_effective_at": None,
    }
    patched = client.patch(
        f"/admin/users/{created['id']}",
        headers=_admin(),
        json={"max_concurrent_bots": 25, "data": billing_data},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["max_concurrent_bots"] == 25
    assert _data(patched) == billing_data


def test_internal_validate_requires_secret(client):
    """HMAC internal-secret REQUIRED — a missing/wrong X-Internal-Secret is rejected 403."""
    # Mint a token to validate.
    user_id = client.post("/admin/users", headers=_admin(),
                          json={"email": "c@vexa.ai"}).json()["id"]
    token_value = client.post(f"/admin/users/{user_id}/tokens?scope=bot",
                              headers=_admin()).json()["token"]

    # Missing secret → 403.
    r = client.post("/internal/validate", json={"token": token_value})
    assert r.status_code == 403
    # Wrong secret → 403.
    r = client.post("/internal/validate", headers={"X-Internal-Secret": "nope"},
                    json={"token": token_value})
    assert r.status_code == 403


def test_internal_validate_fail_closed_when_secret_unset(pg_url, pg_async_url, monkeypatch):
    """FAIL-CLOSED: INTERNAL_API_SECRET unset + not dev mode → 503 (never silently allow)."""
    sync_engine = create_engine(pg_url)
    Base.metadata.drop_all(sync_engine)
    ensure_schema_sync(sync_engine, Base)
    sync_engine.dispose()

    monkeypatch.delenv("INTERNAL_API_SECRET", raising=False)
    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN_TOKEN)

    app_db.configure(pg_async_url)
    app = create_app()
    with TestClient(app) as c:
        r = c.post("/internal/validate", json={"token": "anything"})
        assert r.status_code == 503
    _dispose_async_engine()


def test_expired_token_rejected(client):
    """A token past expires_at must be rejected 401 by /internal/validate."""
    user_id = client.post("/admin/users", headers=_admin(),
                          json={"email": "d@vexa.ai"}).json()["id"]
    # expires_in must be > 0 to set an expiry; use a tiny TTL and let it lapse.
    token_value = client.post(f"/admin/users/{user_id}/tokens?scope=bot&expires_in=1",
                              headers=_admin()).json()["token"]
    import time
    time.sleep(1.5)
    r = client.post("/internal/validate", headers={"X-Internal-Secret": INTERNAL_SECRET},
                    json={"token": token_value})
    assert r.status_code == 401
    assert "expired" in r.json()["detail"].lower()


def test_invalid_scope_422(client):
    """Minting a token with an unknown scope → 422."""
    user_id = client.post("/admin/users", headers=_admin(),
                          json={"email": "e@vexa.ai"}).json()["id"]
    r = client.post(f"/admin/users/{user_id}/tokens?scope=superadmin", headers=_admin())
    assert r.status_code == 422
    assert "Invalid scope" in r.json()["detail"]


def test_mint_scopes_from_json_body(client):
    """#922: body ``{"scopes":["bot","tx"]}`` must be honored — not silently dropped to ["bot"]."""
    user_id = client.post("/admin/users", headers=_admin(),
                          json={"email": "body-scopes@vexa.ai"}).json()["id"]
    r = client.post(
        f"/admin/users/{user_id}/tokens",
        headers=_admin(),
        json={"scopes": ["bot", "tx"]},
    )
    assert r.status_code == 201, r.text
    assert set(r.json()["scopes"]) == {"bot", "tx"}


def test_mint_unknown_body_field_422(client):
    """#922: an unsupported body field is refused (422), never silently dropped."""
    user_id = client.post("/admin/users", headers=_admin(),
                          json={"email": "body-extra@vexa.ai"}).json()["id"]
    r = client.post(
        f"/admin/users/{user_id}/tokens",
        headers=_admin(),
        json={"scopes": ["bot"], "not_a_field": True},
    )
    assert r.status_code == 422, r.text


def test_mint_body_scopes_win_over_query(client):
    """When both body and query supply scopes, the body wins."""
    user_id = client.post("/admin/users", headers=_admin(),
                          json={"email": "body-wins@vexa.ai"}).json()["id"]
    r = client.post(
        f"/admin/users/{user_id}/tokens?scopes=bot",
        headers=_admin(),
        json={"scopes": ["bot", "tx"]},
    )
    assert r.status_code == 201, r.text
    assert set(r.json()["scopes"]) == {"bot", "tx"}


def test_admin_tier_auth_enforced(client):
    """The admin tier rejects a missing/wrong X-Admin-API-Key (403)."""
    r = client.post("/admin/users", json={"email": "f@vexa.ai"})           # no key
    assert r.status_code == 403
    r = client.post("/admin/users", headers={"X-Admin-API-Key": "wrong"},  # bad key
                    json={"email": "f@vexa.ai"})
    assert r.status_code == 403


def test_list_user_tokens_scoped_and_secret_free(client):
    """GET /admin/users/{id}/tokens: only THAT user's tokens, metadata only — the secret value
    never appears in a list (mint is the only crossing). Unknown user → 404; admin tier enforced."""
    alice = client.post("/admin/users", headers=_admin(), json={"email": "alice-tokens@vexa.ai"}).json()
    carol = client.post("/admin/users", headers=_admin(), json={"email": "carol-tokens@vexa.ai"}).json()

    minted = client.post(f"/admin/users/{alice['id']}/tokens?scopes=bot,tx&name=ci&expires_in=3600",
                         headers=_admin()).json()
    client.post(f"/admin/users/{carol['id']}/tokens?scope=bot", headers=_admin())

    r = client.get(f"/admin/users/{alice['id']}/tokens", headers=_admin())
    assert r.status_code == 200, r.text
    tokens = r.json()
    assert [t["id"] for t in tokens] == [minted["id"]]           # scoped: carol's token absent
    assert tokens[0]["name"] == "ci"
    assert set(tokens[0]["scopes"]) == {"bot", "tx"}
    assert tokens[0]["expires_at"] is not None
    assert "token" not in tokens[0]                              # secret never listed

    assert client.get("/admin/users/999999/tokens", headers=_admin()).status_code == 404
    assert client.get(f"/admin/users/{alice['id']}/tokens").status_code == 403  # admin tier required


def _internal(h=None):
    return {"X-Internal-Secret": INTERNAL_SECRET, **(h or {})}


def test_membership_index_upsert_list_remove(client):
    """Lane M internal edge: the users.data.memberships[] index mirror — upsert (idempotent per ws),
    list, remove. This is the derived listing cache the agent-api writes alongside the authoritative
    policy/members.json in the workspace git repo."""
    r = client.post("/admin/users", headers=_admin(),
                    json={"email": "mem@vexa.ai", "name": "Mem"})
    assert r.status_code in (200, 201), r.text
    uid = r.json()["id"]

    # empty to start
    assert client.get(f"/internal/users/{uid}/memberships", headers=_internal()).json()["memberships"] == []

    # upsert two workspaces
    client.post(f"/internal/users/{uid}/memberships", headers=_internal(),
                json={"workspace_id": "wsA", "role": "viewer", "added_at": "2026-07-05T00:00:00Z"})
    client.post(f"/internal/users/{uid}/memberships", headers=_internal(),
                json={"workspace_id": "wsB", "role": "contributor", "added_at": "2026-07-05T00:00:00Z"})
    got = client.get(f"/internal/users/{uid}/memberships", headers=_internal()).json()["memberships"]
    assert {m["workspace_id"]: m["role"] for m in got} == {"wsA": "viewer", "wsB": "contributor"}

    # idempotent per ws: re-upsert wsA with a flipped role updates in place (no dup)
    client.post(f"/internal/users/{uid}/memberships", headers=_internal(),
                json={"workspace_id": "wsA", "role": "contributor", "added_at": "2026-07-05T00:00:00Z"})
    got = client.get(f"/internal/users/{uid}/memberships", headers=_internal()).json()["memberships"]
    assert len(got) == 2 and {m["workspace_id"]: m["role"] for m in got}["wsA"] == "contributor"

    # remove wsA
    assert client.delete(f"/internal/users/{uid}/memberships/wsA", headers=_internal()).status_code == 200
    got = client.get(f"/internal/users/{uid}/memberships", headers=_internal()).json()["memberships"]
    assert [m["workspace_id"] for m in got] == ["wsB"]


def test_membership_index_rejects_bad_internal_secret(client):
    r = client.post("/admin/users", headers=_admin(), json={"email": "sec@vexa.ai", "name": "S"})
    uid = r.json()["id"]
    # wrong secret → 403
    bad = client.get(f"/internal/users/{uid}/memberships", headers={"X-Internal-Secret": "nope"})
    assert bad.status_code == 403
