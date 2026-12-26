"""The request door put together from the environment, with all it uses."""
from __future__ import annotations

import re
from typing import Optional

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from .calls.request import _UUID, PATH, CoreGrantSource, Door, KeptAnswers
from .connect.sign_in import SignIn
from .connections import grants as gr
from .connections.catalog import Connections
from .door import pq_sig
from .e2e.account import from_env as e2e_from_env
from .google import brain_gmail as g
from .google.gmail_connect import CoreWriter, GrantConnect
from .hooks.connection_hooks import ConnectionHooks


def unconfigured() -> APIRouter:
    """The brain profile without the door's settings: /request exists and refuses, nothing else."""
    router = APIRouter()

    @router.post(PATH)
    def request_door():
        return JSONResponse({"detail": "No request door configured"}, 503, headers={"Cache-Control": "no-store"})

    return router


def _core_key(path: str):
    try:
        key = serialization.load_pem_public_key(open(path, "rb").read())
    except (OSError, ValueError):
        raise ValueError("VEXA_BROKER_CORE_PUBLIC_KEY_FILE: not a readable public key") from None
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("VEXA_BROKER_CORE_PUBLIC_KEY_FILE: not an Ed25519 public key")
    return key


def _pq_keys(env, pq_mode: str) -> list:
    pq_env = "VEXA_BROKER_CORE_PQ_PUBLIC_KEY_FILE"        # the core's ML-DSA-65 keys, current and next (pq_sig.py)
    pq_file = (env.get(pq_env) or "").strip()
    try:
        pq_keys = pq_sig.read_keys(pq_file) if pq_file else []
    except ValueError:
        raise ValueError(pq_env + ": not ML-DSA-65 public keys") from None
    if pq_mode == "require" and not pq_keys:
        raise ValueError("VEXA_PQ_MODE=require needs " + pq_env)
    return pq_keys


def door_from_env(broker, env, pq_mode: str = "off") -> Optional["Door"]:
    """The door's four settings, all or none (none: /request answers 503). A partial set stops the boot. When the
    deployment declares hook facts (VEXA_BROKER_HOOK_FACTS), the core's address and token are theirs too,
    so those two alone are not a partial door. VEXA_BROKER_GMAIL_MAILBOXES is not one of the four: unset means
    no Gmail mailboxes (a Gmail call answers refused `undeclared_connection`); set, it must parse or the boot stops;
    set with no door, it is a partial set. pq_mode is settings.pq_mode: VEXA_PQ_MODE is read once, by settings.load."""
    names = ("VEXA_BROKER_CORE_PUBLIC_KEY_FILE", "VEXA_BROKER_IDENTITY", "VEXA_BROKER_CORE_URL",
             "VEXA_BROKER_CORE_TOKEN_FILE")
    vals = {n: (env.get(n) or "").strip() for n in names}
    raw_boxes = (env.get("VEXA_BROKER_GMAIL_MAILBOXES") or "").strip()
    door_only = names[:2] if (env.get("VEXA_BROKER_HOOK_FACTS") or "").strip() else names
    if not any(vals[n] for n in door_only):
        if raw_boxes:
            raise ValueError("VEXA_BROKER_GMAIL_MAILBOXES is set but the request door is not: it needs all of "
                             + ", ".join(names))
        return None
    if not all(vals.values()):
        raise ValueError("the request door needs all of " + ", ".join(names))
    key_file, broker_id, url, token_file = (vals[n] for n in names)
    key = _core_key(key_file)
    if not _UUID.fullmatch(broker_id):
        raise ValueError("VEXA_BROKER_IDENTITY: the broker's own node id (a uuid)")
    if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?", url):
        raise ValueError("VEXA_BROKER_CORE_URL: scheme://host[:port], nothing after it")
    pq_keys = _pq_keys(env, pq_mode)
    boxes = g.mailboxes(raw_boxes) if raw_boxes else {}
    grants, kept = CoreGrantSource(url, token_file), KeptAnswers(broker)
    door = Door(broker, core_public_key=key, boxes=boxes, broker_id=broker_id, grants=grants, kept=kept,
                cap=g.DraftCap(), pq_mode=pq_mode, pq_keys=pq_keys)
    door.service_keys = (env.get("VEXA_BROKER_SERVICE_KEYS_DIR") or "").strip()
    door.connect = GrantConnect(broker, boxes=boxes, broker_id=broker_id, grants=grants,
                                writer=CoreWriter(url, token_file), kept=kept)
    door.connect.refresh_lock = door._refresh_lock
    collection = getattr(broker.settings, "connections_collection", "")
    if collection:                                  # the Collection that holds Connections (connections/catalog.py); unset: none read
        door.connections = Connections(url, token_file, collection)
        door.keys = gr.KeptKeys(broker, grants=grants, kept=kept)
        door.sign_in = SignIn(broker, connections=door.connections, grants=grants, keys=door.keys,
                              client=broker.google, redirect=broker.redirect, writer=door.connect.writer,
                              broker_id=broker_id)
        door.keys.pending = door.sign_in.retry          # connect events the core did not take, on every follower pass
        hook_base = (env.get("VEXA_BROKER_HOOK_BASE") or "").strip()    # the public origin a Connection's sender posts to
        if hook_base:
            if not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d{1,5})?", hook_base):
                raise ValueError("VEXA_BROKER_HOOK_BASE: https://host[:port], nothing after it")
            door.hooks = broker.connection_hooks = ConnectionHooks(broker, hook_base)
        door.e2e = e2e_from_env(broker, env, door)
    return door
