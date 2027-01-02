"""Composition root: environment → preflight → settings → store → app.

`uvicorn vexa_broker.main:app` resolves `app` lazily (PEP 562), so importing this package in
a test never boots a broker from the test process's environment.
"""
from __future__ import annotations

import hmac
import logging
import os
from pathlib import Path
from typing import Any, Mapping, Optional

from fastapi import FastAPI

from .door import assertion, identity_token
from . import own_caller, routes as route_table
from .app import create_app
from .broker import Broker
from .calls import declared_call
from .config_preflight import ConfigError, preflight
from .connect import own_app, own_key
from .connections import catalog
from .ends import end_rows
from .obs import log_event
from .outside.signed_list import IMAGE_KEY, SignedList, public_key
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
    from .hooks.screen import ENV, mount    # fastapi-guard is imported only when the screen is on (screen.py)
    try:
        return mount(app, env if env is not None else os.environ)
    except (OSError, ValueError) as e:
        raise ConfigError(f"{ENV}: the policy file did not load ({type(e).__name__}); refusing to boot") from None


def _check_identity_key(settings: Settings) -> None:
    # gateway-identity.v1: read per use like the role keys, but a file that is not the gateway's
    # Ed25519 public key (its private key included — a process holding it could sign) stops the boot.
    try:
        identity_token.read_verify_key(settings.identity_public_key_file)
    except identity_token.KeyUnavailable as e:
        raise ConfigError(f"credential-broker refuses to boot: VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE — {e}") from None


def _check_own_caller(env: Mapping[str, str], profile: str) -> None:
    """A deployment with the keys of a service of its own, and not the setting that serves it, is told the setting at the start."""
    theirs = {"bots": ("AGENT", "HUMAN", "GIT"), "brain": ("GIT",), "": ("GIT", "AGENT", "HUMAN")}.get(profile, ())
    given = [f"VEXA_CONNECTIONS_{role}_KEY_FILE" for role in theirs if (env.get(f"VEXA_CONNECTIONS_{role}_KEY_FILE") or "").strip()]
    if given:
        raise ConfigError(f"credential-broker refuses to boot: {', '.join(given)} given, and VEXA_CONNECTIONS_ROUTES={profile or '(unset)'}. "
                          "For a service of your own that signs calls with these keys set VEXA_CONNECTIONS_ROUTES=own"
                          + ("; for a brain set VEXA_CONNECTIONS_ROUTES=brain" if not profile else ", else unset them"))


def _check_role_keys(settings: Settings, profile: str) -> None:
    # credential-broker.v1: a role key file holding a fixture key from the contract's goldens would
    # accept assertions anybody can sign, so it stops the boot. Any other unusable role key is still
    # refused per use, as before.
    given = {**settings.key_files, "bots": settings.bots_key_file}
    if profile == "own":
        given["git"] = settings.git_key_file
    held: dict = {}
    for role, path in given.items():
        try:
            held[role] = assertion.load_key(path)
        except assertion.PublishedKey as e:
            raise ConfigError(f"credential-broker refuses to boot: VEXA_CONNECTIONS_{role.upper()}_KEY_FILE — {e}; "
                              "generate this deployment's own key (`openssl rand -hex 32`)") from None
        except assertion.KeyUnavailable:
            pass
    # one key for two roles would let the other caller open the door of bot accounts or read Git credentials, or the reverse
    for one in ("bots", "git"):
        if one in held and any(hmac.compare_digest(held[one], key) for role, key in held.items() if role != one):
            raise ConfigError(f"credential-broker refuses to boot: VEXA_CONNECTIONS_{one.upper()}_KEY_FILE holds another role's key; "
                              "generate its own (`openssl rand -hex 32`)")


def _brain_door(broker: Broker, settings: Settings, environ: Mapping[str, str]) -> Any:
    from .hooks.facts import from_env as hook_facts_from_env  # noqa: PLC0415
    try:
        broker.hook_facts = hook_facts_from_env(broker, environ)
    except ValueError as e:
        raise ConfigError(f"credential-broker refuses to boot: {e}") from None
    from .assemble import door_from_env  # noqa: PLC0415
    try:
        door: Any = door_from_env(broker, environ, pq_mode=settings.pq_mode)
        from .held.door import from_env as held_from_env  # noqa: PLC0415
        held = held_from_env(door, environ)
        if held is not None:
            door.held = held                      # held/door.py
    except ValueError as e:
        raise ConfigError(f"credential-broker refuses to boot: {e}") from None
    return door


def build_app(env: Optional[Mapping[str, str]] = None) -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    # Files this process creates (metadata, the encrypted store, the PKCE key) are its own alone.
    os.umask(0o077)
    environ = env if env is not None else os.environ
    # VEXA_CONNECTIONS_ROUTES: required, the deployment's column in broker-routes.v1.json (routes.py).
    # Unset refuses the boot: no default can mount routes nobody listed.
    profile = (environ.get("VEXA_CONNECTIONS_ROUTES") or "").strip()
    _check_own_caller(environ, profile)
    preflight(env)
    settings = load(env)
    if profile != "bots":
        _check_identity_key(settings)
    _check_role_keys(settings, profile)
    store = build_store(settings)
    try:
        route_table.check_deployment(profile, route_table.load())
    except ValueError as e:
        raise ConfigError(f"credential-broker refuses to boot: {e}") from None
    broker = own_caller.Broker(settings, store) if profile == "own" else Broker(settings, store)
    outside = _outside_list(settings, store) if profile == "brain" else None      # before anything asks what may be called
    door = _brain_door(broker, settings, environ) if profile == "brain" else None    # a broker of bot accounts calls no brain
    try:
        app = create_app(broker, routes=profile, door=door)
    except ValueError as e:
        raise ConfigError(f"credential-broker refuses to boot: {e}") from None
    screened = _screen(app, env)
    connections = getattr(door, "connections", None) if door is not None else None
    if connections is not None:
        connections.refresh()                     # read at start; a core that does not answer leaves none run
    log_event("broker_started", fields={"store": store.name, "routes": profile,
                                        "kept": broker.kept(),
                                        "connections": connections.names() if connections is not None else [],
                                        "mounted": sorted(f"{m} {p}" for m, p, *_ in route_table.table(app)), "screened": screened,
                                        "google_oauth": bool(settings.google_client_id and settings.product_redirect)})
    _start_followers(app, door, connections, outside)
    _every(60, [(lambda: end_rows(broker), "rows_end_fault")])    # what is over for a year (ends.py)
    app.state.outside_list = outside              # /ready says which list runs
    broker.nodes = connections                    # their `credential.oauth2`, for a person's grants
    if getattr(broker, "connection_hooks", None) is not None:
        broker.connection_hooks.connections = connections  # type: ignore[attr-defined]  # the users of a provider's accounts
    if broker.hook_facts is not None:
        broker.hook_facts.connections = connections   # the node and hook block each hook writes to
        broker.hook_facts.start()                 # declared hooks' events into the brain (hooks/facts.py)
    return app


def _outside_list(settings: Settings, store) -> Optional[SignedList]:
    """The signed list of the outside when the settings name one, read once; None: the image's own documents."""
    if not settings.outside_list:
        return None
    outside = SignedList(settings.outside_list, public_key(settings.outside_list_key_file or IMAGE_KEY), store, {
        "connections": catalog.pins_of, "own_keys": own_key.keys_of, "own_oauth_providers": own_app.providers_of},
        transport=declared_call.egress())       # public addresses only, each request pinned to what was checked
    outside.refresh()
    return outside


def _start_followers(app, door, connections, outside=None) -> None:
    if getattr(door, "held", None) is not None:
        door.held.start(60)                       # kept items whose Grant ended are erased (held/door.py)
    if door is not None:
        _every(60, [(door.kept.sweep, "kept_sweep_fault")])   # answers past their 24 h, whether or not a request comes (calls/request.py)
    if getattr(app.state, "own_keys", None) is not None:
        app.state.own_keys.start(60)              # a person's own keys: ended with their record (connect/own_key.py)
    if connections is not None:
        _follow(connections, door.keys, 60, getattr(door, "e2e", None), outside)   # what may be called read again, kept keys followed
        _every(catalog.EVERY_LIMITS, [(connections.look, "connections_read_fault")])   # what a Keeper sets counts within seconds
    elif outside is not None:
        _every(60, [(outside.refresh, "outside_list_fault")])


def _follow(connections, keys, every: int, e2e=None, outside=None):
    """One thread: every `every` s, the signed list of the outside is read again when there is one, then the Connections
    (connections/catalog.py), then every kept key's Grant is followed (grants.KeptKeys.tick), then the end-to-end test accounts
    (e2e/account.py, when configured)."""
    steps = [(connections.refresh, "connections_read_fault"), (keys.tick, "grant_follow_fault")]
    if outside is not None:
        steps.insert(0, (outside.refresh, "outside_list_fault"))
    if e2e is not None:
        steps.append((e2e.tick, "e2e_follow_fault"))
    return _every(every, steps)


def _every(every: int, steps: list):
    """The steps in turn, every `every` s, on a thread that never dies; a failed step is a log line."""
    import threading  # noqa: PLC0415
    import time  # noqa: PLC0415

    def loop():
        while True:
            time.sleep(every)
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
