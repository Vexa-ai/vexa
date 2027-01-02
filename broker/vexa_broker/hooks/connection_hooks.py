"""connection_hooks.py · the hook a person has for one Connection, made on first use (broker.v1 declared calls' `{hook.url}` and `{hook.token}`).

A Connection with a `hook` block {scheme, spec, keep?} says how its sender reaches the broker. A declared call whose body holds `{hook.url}`
or `{hook.token}` is given the person's hook of that Connection: found by (person, Connection), else made now from the Connection's own scheme and
spec, marked with the Connection (`hooks.connection`) so its events are written to the brain as hook facts on the Connection's node
(hooks/facts.py). It ends once nobody is left whom it serves: after the brain was told that the person's last account is disconnected, or, where the
key is kept under a Grant, with the last of those keys (connections/grants.py). The brain never sees the token: it names the call, and only the broker fills the placeholders, into the one request body.

`base` is the public origin senders post to (VEXA_BROKER_HOOK_BASE, https://host); unset, no call that needs a hook runs."""
from __future__ import annotations

import json
import threading
import time

from fastapi import HTTPException

from ..connections.grants import Failed, Refused
from ..connections import catalog, hook_specs
from . import receive as routes_hooks
from ..obs import log_event


#: how many things begun at a service are ended there with an account: the newest. Google's channel is begun anew before it ends, so two may live
MOST_ENDED = 4


class ConnectionHooks:
    def __init__(self, broker, base: str):
        self.b, self.base = broker, base.rstrip("/")
        self.connections = None      # connections.Connections (main.py sets it): which Connections use a provider's accounts
        self.key_of = self.call = None      # calls/request.Door.account_key, the key of an account, and calls/declared_call.call (assemble.py sets both)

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

    def end(self, person: str, connection: str) -> None:
        """The hook of this person for this Connection takes nothing more; one ended before too, whose secret may have stayed where the
        store did not answer."""
        with self.b.lock:
            for row in self.b.sql("SELECT * FROM hooks WHERE actor=? AND connection=?", (person, connection), rows=True):
                routes_hooks.end_hook(self.b, {"actor": person, "session": "", "role": "broker"}, row)

    def end_there(self, person: str, account: str) -> None:
        """Before the key of an account goes: what its service was asked to send here is ended there, by the call that the hook's `stop` names.
        Not waited for: from now on the hook takes nothing, and a service that does not answer ends it when its time is over."""
        row = self.b.sql("SELECT provider FROM connections WHERE id=? AND actor=? AND status='ready'", (account, person), one=True)
        if not row or self.connections is None or self.key_of is None:
            return
        for name in self.connections.names():
            conn = self.connections.get(name) or {}
            stop = (conn.get("hook") or {}).get("stop")
            if not stop or (conn.get("credential") or {}).get("provider") != row["provider"] or catalog.call_pinned(conn, stop["call"]):
                continue
            begun = self._begun(person, name, stop["args"])
            try:
                if begun:
                    threading.Thread(target=self._stop, args=(conn, stop["call"], begun, self.key_of(person, row["provider"], account), person),
                                     name="hook-stop", daemon=True).start()
            except (Refused, Failed) as e:
                log_event("hook_not_stopped", level="warning", fields={"connection": name, "reason": e.reason})

    def _begun(self, person: str, connection: str, args: dict) -> list:
        """what the service named when it sent something here, as arguments of the call that ends it: the newest, each once"""
        named = ",".join("json_extract(e.body,?) AS a%d" % i for i in range(len(args)))
        rows = self.b.sql(f"SELECT {named} FROM hook_events e JOIN hooks h ON h.id=e.hook WHERE h.actor=? AND h.connection=? AND h.revoked=0"  # nosec B608: `named` holds only numbers
                          " GROUP BY %s ORDER BY MAX(e.seq) DESC" % ",".join("a%d" % i for i in range(len(args))),
                          (*("$." + field for field in args.values()), person, connection), rows=True)
        found = [dict(zip(args, (row["a%d" % i] for i in range(len(args))), strict=True)) for row in rows]
        return [one for one in found if all(one.values())][:MOST_ENDED]

    def _stop(self, conn: dict, call: str, begun: list, key: str, person: str) -> None:
        for args in begun:
            try:
                self.call(conn, call, args, key, person=person)
            except (Refused, Failed) as e:             # one that is over already is refused there too
                log_event("hook_not_stopped", level="warning", fields={"connection": conn["name"], "reason": e.reason})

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

    def told(self, hook_id: str, event_id: str, event: dict) -> None:
        """The brain has this event. When it says that an account was disconnected and its person has no other of that provider, the hook ends:
        nobody is left whom it serves. One connected again meanwhile keeps it, and so does another event that still waits to be written."""
        if event.get("kind") != "account" or event.get("state") != "disconnected" or self.connections is None:
            return
        with self.b.lock:
            row = self.b.sql("SELECT * FROM hooks WHERE id=? AND revoked=0 AND connection<>''", (hook_id,), one=True)
            provider = ((self.connections.get(row["connection"]) or {}).get("credential") or {}).get("provider") if row else None
            if not provider or self.b.sql("SELECT 1 FROM hook_facts WHERE hook=? AND event_id<>?", (hook_id, event_id), one=True) \
                    or self.b.sql("SELECT 1 FROM connections WHERE actor=? AND provider=? AND status='ready'", (row["actor"], provider), one=True):
                return
            self.end(row["actor"], row["connection"])
