"""Composition root: environment → preflight → settings → store → app.

`uvicorn credential_broker.main:app` resolves `app` lazily (PEP 562), so importing this package in
a test never boots a broker from the test process's environment.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Mapping, Optional

from fastapi import FastAPI

from . import assertion, identity_token, route_table
from .app import create_app
from .broker import Broker
from .config_preflight import ConfigError, preflight
from .obs import log_event
from .settings import Settings, load
from .store import LocalEncryptedStore, OpenBaoStore, Store, StoreUnavailable, load_store_key


def build_store(settings: Settings) -> Store:
    if settings.store == "openbao":
        return OpenBaoStore(settings.openbao_addr, Path(settings.openbao_token_file), settings.openbao_mount)
    Path(settings.state_dir).mkdir(parents=True, exist_ok=True)
    try:
        key = load_store_key(settings.store_key_file)
    except StoreUnavailable:
        raise ConfigError("credential-broker refuses to boot: VEXA_CONNECTIONS_STORE_KEY_FILE must name a "
                          "readable file holding 64 hex characters (`openssl rand -hex 32`)") from None
    return LocalEncryptedStore(Path(settings.state_dir) / "secrets.sqlite", key)


def _screen(app: FastAPI, env: Optional[Mapping[str, str]]) -> bool:
    from .screen import ENV, mount    # fastapi-guard is imported only when the screen is on (screen.py)
    try:
        return mount(app, env if env is not None else os.environ)
    except (OSError, ValueError) as e:
        raise ConfigError(f"{ENV}: the policy file did not load ({type(e).__name__}); refusing to boot") from None


def build_app(env: Optional[Mapping[str, str]] = None) -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    # Files this process creates (metadata, the encrypted store, the PKCE key) are its own alone.
    os.umask(0o077)
    preflight(env)
    settings = load(env)
    environ = env if env is not None else os.environ
    # gateway-identity.v1: read per use like the role keys, but a file that is not the gateway's
    # Ed25519 public key (its private key included — a process holding it could sign) stops the boot.
    try:
        identity_token.read_verify_key(settings.identity_public_key_file)
    except identity_token.KeyUnavailable as e:
        raise ConfigError(f"credential-broker refuses to boot: VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE — {e}") from None
    # credential-broker.v1: a role key file holding a fixture key from the contract's goldens would
    # accept assertions anybody can sign, so it stops the boot. Any other unusable role key is still
    # refused per use, as before.
    for role, path in settings.key_files.items():
        try:
            assertion.load_key(path)
        except assertion.PublishedKey as e:
            raise ConfigError(f"credential-broker refuses to boot: VEXA_CONNECTIONS_{role.upper()}_KEY_FILE — {e}; "
                              "generate this deployment's own key (`openssl rand -hex 32`)") from None
        except assertion.KeyUnavailable:
            pass
    store = build_store(settings)
    # VEXA_CONNECTIONS_ROUTES: required, the deployment's column in broker-routes.v1.json (route_table.py).
    # Unset refuses the boot: no default can mount routes nobody listed.
    profile = (environ.get("VEXA_CONNECTIONS_ROUTES") or "").strip()
    try:
        route_table.check_deployment(profile, route_table.load())
    except ValueError as e:
        raise ConfigError(f"credential-broker refuses to boot: {e}") from None
    broker = Broker(settings, store)
    from .hook_facts import from_env as hook_facts_from_env  # noqa: PLC0415
    try:
        broker.hook_facts = hook_facts_from_env(broker, environ)
    except ValueError as e:
        raise ConfigError(f"credential-broker refuses to boot: {e}") from None
    from .routes_request import door_from_env  # noqa: PLC0415
    try:
        door: Any = door_from_env(broker, environ, pq_mode=settings.pq_mode)
        from .routes_held import from_env as held_from_env  # noqa: PLC0415
        held = held_from_env(door, environ)
        if held is not None:
            door.held = held                      # routes_held.py
    except ValueError as e:
        raise ConfigError(f"credential-broker refuses to boot: {e}") from None
    try:
        app = create_app(broker, routes=profile, door=door)
    except ValueError as e:
        raise ConfigError(f"credential-broker refuses to boot: {e}") from None
    screened = _screen(app, env)
    connections = getattr(door, "connections", None) if door is not None else None
    if connections is not None:
        connections.refresh()                     # read at start; a core that does not answer leaves none run
    log_event("broker_started", fields={"store": store.name, "routes": profile,
                                        "connections": connections.names() if connections is not None else [],
                                        "mounted": sorted(f"{m} {p}" for m, p, *_ in route_table.table(app)), "screened": screened,
                                        "google_oauth": bool(settings.google_client_id and settings.product_redirect)})
    _start_followers(app, door, connections)
    broker.nodes = connections                    # their `credential.oauth2`, for a person's grants
    if getattr(broker, "connection_hooks", None) is not None:
        broker.connection_hooks.connections = connections  # type: ignore[attr-defined]  # the users of a provider's accounts
    if broker.hook_facts is not None:
        broker.hook_facts.connections = connections   # the node and hook block each hook writes to
        broker.hook_facts.start()                 # declared hooks' events into the brain (hook_facts.py)
    return app


def _start_followers(app, door, connections) -> None:
    if getattr(door, "held", None) is not None:
        door.held.start(60)                       # kept items whose Grant ended are erased (routes_held.py)
    if door is not None and door.connect is not None:
        door.connect.start(60)                    # the revoke/expiry follower (gmail_connect.py)
    if getattr(app.state, "own_keys", None) is not None:
        app.state.own_keys.start(60)              # a person's own keys: ended with their record (own_keys.py)
    if connections is not None:
        _follow(connections, door.keys, 60, getattr(door, "e2e", None))   # Connections read again, kept keys followed, every 60 s


def _follow(connections, keys, every: int, e2e=None):
    """One thread: every `every` s, the Connections are read again (connections.py), then every kept key's Grant is followed
    (grants.KeptKeys.tick), then the end-to-end test accounts (e2e_account.py, when configured). It never dies; a failed pass
    is a log line."""
    import threading  # noqa: PLC0415
    import time  # noqa: PLC0415

    def loop():
        while True:
            time.sleep(every)
            steps = [(connections.refresh, "connections_read_fault"), (keys.tick, "grant_follow_fault")]
            if e2e is not None:
                steps.append((e2e.tick, "e2e_follow_fault"))
            for step, kind in steps:
                try:
                    step()
                except Exception:  # noqa: BLE001
                    log_event(kind, level="warning", fields={})
    t = threading.Thread(target=loop, name="connections-and-grants", daemon=True)
    t.start()
    return t


def __getattr__(name: str):
    if name == "app":
        built = build_app()
        globals()["app"] = built
        return built
    raise AttributeError(name)
