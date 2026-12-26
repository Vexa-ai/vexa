"""connection_hooks.py · the hook a person has for one Connection, made on first use (broker.v1 declared calls' `{hook.url}` and `{hook.token}`).

A Connection with a `hook` block {scheme, spec, keep?} says how its sender reaches the broker. A declared call whose body holds `{hook.url}`
or `{hook.token}` is given the person's hook of that Connection: found by (person, Connection), else made now from the Connection's own scheme and
spec, marked with the Connection (`hooks.connection`) so its events are written to the brain as hook facts on the Connection's node
(hooks/facts.py). The brain never sees the token: it names the call, and only the broker fills the placeholders, into the one request body.

`base` is the public origin senders post to (VEXA_BROKER_HOOK_BASE, https://host); unset, no call that needs a hook runs."""
from __future__ import annotations

import json
import time

from fastapi import HTTPException

from ..connections.grants import Failed, Refused
from ..connections import hook_specs
from . import receive as routes_hooks
from ..obs import log_event


class ConnectionHooks:
    def __init__(self, broker, base: str):
        self.b, self.base = broker, base.rstrip("/")
        self.connections = None      # connections.Connections (main.py sets it): which Connections use a provider's accounts

    def _hook(self, person: str, conn: dict) -> tuple:
        """(hook id, secret) of person's hook for this Connection, made now if there is none. Called under b.lock."""
        h = conn.get("hook")
        if not isinstance(h, dict) or h.get("scheme") not in hook_specs.SCHEMES:
            raise Refused("hook_unavailable")
        row = self.b.sql("SELECT id FROM hooks WHERE actor=? AND connection=? AND revoked=0 ORDER BY created LIMIT 1",
                         (person, conn["name"]), one=True)
        if row:
            record = self.b.get(routes_hooks.record_path(row["id"]), owner=person)
            secret = ((record.data.get("value") if record else "") or "").strip()
            if not secret:
                self.b.fault("store", "hook_secret_missing", route="connection_hooks")
                raise Failed("provider_unavailable", 30)
            return row["id"], secret
        who = {"actor": person, "session": "", "role": "broker"}
        try:
            hook_id, secret, _ = routes_hooks.make_hook(self.b, who, h["scheme"], "connection:" + conn["name"], None, h["spec"], conn["name"])
        except (ValueError, KeyError):
            raise Refused("hook_unavailable") from None
        except HTTPException as e:                 # 409: the person already has the most hooks allowed
            if e.status_code == 409:
                raise Refused("hook_unavailable") from None
            raise
        return hook_id, secret

    def ensure(self, person: str, conn: dict) -> dict:
        """{url, token} of person's hook for this Connection (made if there is none); Refused or Failed with a fixed word"""
        if not self.base:
            raise Refused("hook_unavailable")
        with self.b.lock:
            hook_id, secret = self._hook(person, conn)
        return {"url": self.base + routes_hooks.hook_path(hook_id), "token": secret}

    def account(self, person: str, provider: str, account: str, state: str) -> int:
        """A person's account of `provider` was connected or disconnected (state `connected` | `disconnected`): one event
        {kind: account, person, account, state} on their hook of every Connection whose credential is that provider, written to the brain as a hook
        fact on the Connection's node like any event the hook receives, so the brain's automations start or stop what that account feeds.
        The event id is <account>:<state>:<second>, so a repeat within the same second is one event. Never a token. Answers how many were kept."""
        if self.connections is None or state not in ("connected", "disconnected"):
            return 0
        kept = 0
        for name in self.connections.names():
            conn = self.connections.get(name) or {}
            if (conn.get("credential") or {}).get("provider") != provider or not isinstance(conn.get("hook"), dict):
                continue
            try:
                with self.b.lock:
                    hook_id, _ = self._hook(person, conn)
                    row = self.b.sql("SELECT * FROM hooks WHERE id=?", (hook_id,), one=True)
            except (Refused, Failed):
                log_event("account_event_dropped", level="warning", fields={"connection": name, "state": state})
                continue
            text = json.dumps({"kind": "account", "person": person, "account": account, "state": state}, separators=(",", ":"))
            if routes_hooks.keep(self.b, row, "%s:%s:%d" % (account, state, int(time.time())), text, len(text)):
                kept += 1
        return kept
