"""Hook facts (broker.v1 "Events in"): each verified event of a declared hook becomes one fact in the brain.

`routes_hooks.accept` keeps a verified event in `hook_events` as before. When its hook is declared in
`VEXA_BROKER_HOOK_FACTS`, the same transaction queues it in `hook_facts`, and this module's one thread
writes it to the brain core as the broker's own identity (the token the request door already uses,
`VEXA_BROKER_CORE_TOKEN_FILE`, at `VEXA_BROKER_CORE_URL`):

    POST /v1/fact {node: <the declared node>, source: "broker:<connection>",
                   body: {kind: "hook", connection: <connection>, event_id: <the sender's event id>,
                          body: <only the declared paths of the event>}}

* Once per event. The broker keeps one row per (hook, event id), so a redelivery queues nothing; the
  core keeps one hook fact per (node, event_id, writer), so a write repeated after a restart or a lost
  answer is its 409 "already exists", counted as written.
* Nothing is lost while the core is away. A queued row is removed only once the core took the fact;
  until then its event is exempt from `hook_events` pruning. A failed write is retried with a doubling
  wait (5 s up to 10 min); after `MAX_ATTEMPTS` the row is `stuck`: still kept and still exempt, logged as
  a fault, and retried again when the broker restarts (after the operator fixed what refused it).
* Only what the reader needs. A hook's fact has only the dotted paths its Connection declares (the `hook` block's `keep`, read
  from the brain with the Connection, connections.py); every other field, the headers and the signing secret never leave the broker. The image pins the sha256
  of that block (connection_pins.v1.json `hook`, service_key.digest); a block whose digest differs, or a Connection with no pin, writes
  nothing (a fault in the log) and its events wait, queued, until a reviewed roll pins it. A block with no keep (the header-echo
  scheme): the whole kept event, which its spec already limits to the headers it names.
* Fail closed. While the brain cannot be read (connections.Connections.current: not read yet since boot, or the last read failed or
  is too old), no hook fact is written: each event stays kept in `hook_events` and queued here, and is written once the declaration
  is read again. Such a wait is paused, not tried, so it does not count toward giving up.

A hook made for a Connection (routes_hooks.make_hook with `connection`, connection_hooks.py) is marked at creation (`hooks.connection`), so
its events go on that Connection's node (the node the broker read it from, connections.node_of). A hook made otherwise is routed to a
Connection by the deployment, never with its fields:

    VEXA_BROKER_HOOK_FACTS = {"hk_<32 hex>": {"connection": "<name>", "node": "<uuid>"}}

`connection` names the Connection that declares the hook (its keep); `node` is where the facts go. A `keep` here stops the boot:
the field list is written once, on the Connection in the brain. Set, it needs the Connections Collection
(VEXA_CONNECTIONS_COLLECTION) and the core's address and identity below, or the boot is refused; with no request door, the broker reads
the Connections for the hook facts alone (`own_connections`). Unset, and no Connection hooks: no hook writes to the brain (events are only kept).
"""
from __future__ import annotations

import json
import re
import threading
import time
from contextlib import closing
from typing import Any, Callable, Optional

import httpx

from . import connections as cx
from .obs import log_event

ENV = "VEXA_BROKER_HOOK_FACTS"
CORE_URL, CORE_TOKEN = "VEXA_BROKER_CORE_URL", "VEXA_BROKER_CORE_TOKEN_FILE"
_HOOK = re.compile(r"hk_[0-9a-f]{32}")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_PATH = re.compile(r"[A-Za-z0-9_]{1,64}(\.[A-Za-z0-9_]{1,64}){0,15}")
MAX_KEEP = 64
BATCH = 50
FIRST_WAIT, MAX_WAIT, MAX_ATTEMPTS = 5.0, 600.0, 12
#: how long an event waits when its hook's declaration cannot be used now (brain unread, not pinned, changed); not counted as a try
PAUSE_WAIT = 60.0
#: a declaration fault (not pinned, changed) is logged at most once per hook per this many seconds
FAULT_EVERY = 600.0


#: what _spec_or_pause answers for an event that waits
PAUSED = object()


class Paused(Exception):
    """the hook's declaration cannot be used now: its events wait, kept and queued, not counted as a try"""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


class Retry(Exception):
    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


def parse(text: str) -> dict:
    """The deployment's routes -> {hook_id: {connection, node}}; ValueError naming what is wrong. A `keep` is refused by name: the
    fields a hook fact keeps are its Connection's (`hook.keep` in the brain), not the deployment's."""
    try:
        d = json.loads(text)
    except ValueError:
        raise ValueError(f"{ENV}: not JSON") from None
    if not isinstance(d, dict) or not d:
        raise ValueError(f"{ENV}: a JSON object of hook ids")
    out = {}
    for hid, spec in d.items():
        if not isinstance(hid, str) or not _HOOK.fullmatch(hid):
            raise ValueError(f"{ENV}: a key is not a hook id (hk_ + 32 hex)")
        if isinstance(spec, dict) and "keep" in spec:
            raise ValueError(f"{ENV}: {hid}: keep is no longer the deployment's: the hook's fields are its Connection's hook.keep, "
                             "declared in the brain; remove keep")
        if not isinstance(spec, dict) or set(spec) != {"connection", "node"}:
            raise ValueError(f"{ENV}: {hid} needs exactly connection and node")
        conn, node = spec["connection"], spec["node"]
        if not isinstance(conn, str) or not _NAME.fullmatch(conn):
            raise ValueError(f"{ENV}: {hid}: connection is a name ([a-z0-9][a-z0-9_.-]*, at most 64)")
        if not isinstance(node, str) or not _UUID.fullmatch(node):
            raise ValueError(f"{ENV}: {hid}: node is the connection node's id (a uuid)")
        out[hid] = {"connection": conn, "node": node}
    return out


def keep_of(block) -> Optional[list]:
    """the dotted paths a Connection's `hook` block keeps (sorted, once each), or None (a `token` hook: the whole kept event);
    ValueError when its keep is not 1 to MAX_KEEP dotted paths"""
    keep = block.get("keep")
    if keep is None:
        return None
    if not isinstance(keep, list) or not 1 <= len(keep) <= MAX_KEEP or not all(isinstance(p, str) and _PATH.fullmatch(p) for p in keep):
        raise ValueError("keep")
    return sorted(set(keep))


def project(event: dict, keep: list) -> dict:
    """Only the declared paths of ``event``, nested as they were; a path the event lacks stays absent."""
    out: dict = {}
    for path in keep:
        parts, value = path.split("."), event
        for p in parts:
            if not isinstance(value, dict) or p not in value:
                break
            value = value[p]
        else:
            at = out
            for p in parts[:-1]:
                nxt = at.get(p)
                if not isinstance(nxt, dict):
                    nxt = at[p] = {}
                at = nxt
            at[parts[-1]] = value
    return out


class CoreFacts:
    """POST /v1/fact as the broker's identity. No redirect, no proxy; the token is read per use, never logged."""

    def __init__(self, base: str, token_file: str, transport: Optional[httpx.BaseTransport] = None):
        self.base, self.token_file, self._transport = base.rstrip("/"), token_file, transport

    def write(self, node: str, body: dict, source: str) -> str:
        """'written' or 'already' (the core holds this event's fact); Retry otherwise."""
        try:
            token = open(self.token_file, encoding="ascii").read().strip()
        except OSError:
            raise Retry("core_token_unreadable") from None
        with httpx.Client(transport=self._transport or httpx.HTTPTransport(), timeout=10, follow_redirects=False,
                          trust_env=False) as http:
            try:
                r = http.post(self.base + "/v1/fact", json={"node": node, "body": body, "source": source},
                              headers={"Authorization": "Bearer " + token})
            except httpx.HTTPError:
                raise Retry("core_unavailable") from None
        if r.status_code in (200, 201):
            return "written"
        if r.status_code == 409:
            try:
                if "already exists" in str(r.json().get("error", "")):
                    return "already"
            except (ValueError, AttributeError):
                pass
        raise Retry("core_%d" % r.status_code)


class HookFacts:
    def __init__(self, broker, routes: dict, writer: CoreFacts, now: Callable[[], float] = time.time):
        self.b, self.routes, self.writer, self.now = broker, routes, writer, now
        self._wake = threading.Event()
        self._run = threading.Lock()
        self.connections: Any = None     # connections.Connections: where a Connection's node and hook block are read (main.py sets it)
        self._faulted: dict = {}    # (hook, kind) -> when its declaration fault was last logged
        self.collection = ""        # VEXA_CONNECTIONS_COLLECTION (from_env): where own_connections reads them

    def _marked(self, c, hook_id: str) -> str:
        """the Connection a hook was made for ('' for none), read in the caller's transaction"""
        row = c.execute("SELECT connection FROM hooks WHERE id=? AND revoked=0", (hook_id,)).fetchone()
        return (row[0] if row else "") or ""

    def declared(self, hook_id: str) -> bool:
        if hook_id in self.routes:
            return True
        row = self.b.sql("SELECT connection FROM hooks WHERE id=? AND revoked=0", (hook_id,), one=True)
        return bool(row and row["connection"])

    def route_of(self, hook_id: str) -> Optional[dict]:
        """{connection, node (None: the node that Connection was read from)}, or None: not for the brain"""
        if hook_id in self.routes:
            return self.routes[hook_id]
        row = self.b.sql("SELECT connection FROM hooks WHERE id=? AND revoked=0", (hook_id,), one=True)
        name = row["connection"] if row else ""
        return {"connection": name, "node": None} if name else None

    def spec_of(self, hook_id: str) -> Optional[dict]:
        """{connection, node, keep (None: the whole kept event)}, or None: not for the brain; Paused when the declaration cannot be used
        now: the brain is not read (`declaration_unread`), the Connection is not running (`connection_unknown`), it declares no hook
        (`hook_undeclared`), the image pins none for it (`hook_not_pinned`) or its digest differs from the pin (`hook_changed`)"""
        route = self.route_of(hook_id)
        if route is None:
            return None
        name, conns = route["connection"], self.connections
        if conns is None or not conns.current():
            raise Paused("declaration_unread")
        conn = conns.get(name)
        if conn is None:
            raise Paused("connection_unknown")
        block = conn.get("hook")
        if not isinstance(block, dict):
            raise Paused("hook_undeclared")
        want = cx.hook_pin(name)
        if want is None:
            raise Paused("hook_not_pinned")
        from .service_key import digest  # noqa: PLC0415  (imported here: service_key imports connections)
        if digest(block) != want:
            raise Paused("hook_changed")
        try:
            keep = keep_of(block)
        except ValueError:
            raise Paused("hook_changed") from None
        node = route["node"] or conns.node_of(name)
        if not node:
            raise Paused("connection_unknown")
        return {"connection": name, "node": node, "keep": keep}

    def _spec_or_pause(self, e: dict, paused: set):
        """the spec to write event e with, or None when it waits: its hook's declaration cannot be used now, or an earlier event of the
        same hook waits this round (their order kept). A wait is PAUSE_WAIT s, not counted as a try; why is logged at most once per hook
        and reason per FAULT_EVERY s: a declaration that differs from its pin (or has none) as a fault, a brain that cannot be read as a
        warning. Any other answer of spec_of as it is (None: not for the brain)."""
        kind = ""
        if e["hook"] not in paused:
            try:
                return self.spec_of(e["hook"])
            except Paused as p:
                kind = p.kind
        paused.add(e["hook"])
        self.b.sql("UPDATE hook_facts SET next_try=? WHERE hook=? AND event_id=?", (self.now() + PAUSE_WAIT, e["hook"], e["event_id"]))
        last = self._faulted.get((e["hook"], kind))
        if kind and (last is None or self.now() - last >= FAULT_EVERY):
            self._faulted[(e["hook"], kind)] = self.now()
            name = (self.route_of(e["hook"]) or {}).get("connection", "")
            if kind in ("hook_not_pinned", "hook_changed", "hook_undeclared"):
                self.b.fault("brain", "hook_declaration", reason=kind, connection=name)
            else:
                log_event("hook_fact_paused", level="warning", fields={"reason": kind, "connection": name})
        return PAUSED

    def queue(self, c, hook_id: str, event_id: str) -> None:
        """Inside the caller's transaction (routes_hooks.keep), beside the event's own row."""
        if hook_id in self.routes or self._marked(c, hook_id):
            c.execute("INSERT OR IGNORE INTO hook_facts(hook, event_id, state, attempts, next_try, queued)"
                      " VALUES (?,?,'pending',0,0,?)", (hook_id, event_id, self.now()))

    def wake(self) -> None:
        self._wake.set()

    def unstick(self) -> None:
        """At start: rows that gave up are tried again (the operator restarts after fixing the cause)."""
        with self.b.lock, closing(self.b.db()) as c, c:
            c.execute("UPDATE hook_facts SET state='pending', attempts=0, next_try=0 WHERE state='stuck'")

    def run_once(self) -> int:
        """Write every due row, oldest event first; stop at the first failure (the core is likely away,
        and the order of one hook's events is kept). Answers how many were written."""
        with self._run:
            now, done = self.now(), 0
            with self.b.lock:
                rows = self.b.sql(
                    "SELECT f.hook, f.event_id, f.attempts, e.body FROM hook_facts f JOIN hook_events e"
                    " ON e.hook = f.hook AND e.event_id = f.event_id"
                    " WHERE f.state='pending' AND f.next_try <= ? ORDER BY e.seq LIMIT ?", (now, BATCH), rows=True)
                # a row whose event is gone (its hook revoked) has nothing left to write
                self.b.sql("DELETE FROM hook_facts WHERE NOT EXISTS (SELECT 1 FROM hook_events e"
                           " WHERE e.hook = hook_facts.hook AND e.event_id = hook_facts.event_id)")
            paused: set = set()
            for row in rows:
                spec = self._spec_or_pause(row, paused)
                if spec is PAUSED:               # the declaration cannot be used now: the event waits, nothing is lost
                    continue
                if spec is None:                 # no longer declared: kept as an event only
                    self.b.sql("DELETE FROM hook_facts WHERE hook=? AND event_id=?", (row["hook"], row["event_id"]))
                    continue
                event = json.loads(row["body"])
                fact = {"kind": "hook", "connection": spec["connection"], "event_id": row["event_id"],
                        "body": project(event, spec["keep"]) if spec["keep"] else event}
                try:
                    if not spec["node"]:
                        raise Retry("connection_unknown")
                    outcome = self.writer.write(spec["node"], fact, "broker:" + spec["connection"])
                except Retry as e:
                    self._failed(row, e.kind)
                    break
                self.b.sql("DELETE FROM hook_facts WHERE hook=? AND event_id=?", (row["hook"], row["event_id"]))
                log_event("hook_fact", fields={"connection": spec["connection"], "outcome": outcome})
                done += 1
            return done

    def _failed(self, row: dict, kind: str) -> None:
        attempts = row["attempts"] + 1
        if attempts >= MAX_ATTEMPTS:
            self.b.sql("UPDATE hook_facts SET state='stuck', attempts=? WHERE hook=? AND event_id=?",
                       (attempts, row["hook"], row["event_id"]))
            self.b.fault("core", "hook_fact_stuck", reason=kind, connection=(self.route_of(row["hook"]) or {}).get("connection", ""))
            return
        wait = min(FIRST_WAIT * 2 ** (attempts - 1), MAX_WAIT)
        self.b.sql("UPDATE hook_facts SET attempts=?, next_try=? WHERE hook=? AND event_id=?",
                   (attempts, self.now() + wait, row["hook"], row["event_id"]))
        log_event("hook_fact_retry", level="warning", fields={"reason": kind, "attempts": attempts,
                                                               "connection": (self.route_of(row["hook"]) or {}).get("connection", "")})

    def own_connections(self) -> None:
        """with no request door (main.py set none), the Connections are read for the hooks' fields alone, from the same core and
        identity file as the facts; Connections.current reads them again whenever they are not current, so no follower is needed"""
        if self.connections is None and self.collection:
            self.connections = cx.Connections(self.writer.base, self.writer.token_file, self.collection)

    def start(self, every: float = FIRST_WAIT) -> threading.Thread:
        self.unstick()
        self.own_connections()

        def loop():
            while True:
                try:
                    while self.run_once() >= BATCH:
                        pass
                except Exception as e:  # noqa: BLE001 — the thread outlives one bad round; the rows stay queued
                    log_event("hook_fact_round_failed", level="warning", fields={"kind": type(e).__name__})
                self._wake.wait(every)
                self._wake.clear()

        t = threading.Thread(target=loop, name="hook-facts", daemon=True)
        t.start()
        return t


def from_env(broker, env) -> Optional[HookFacts]:
    text = (env.get(ENV) or "").strip()
    url, token = (env.get(CORE_URL) or "").strip(), (env.get(CORE_TOKEN) or "").strip()
    runtime = bool(url and token and (env.get("VEXA_CONNECTIONS_COLLECTION") or "").strip())   # Connections: their hooks write facts too
    if not text and not runtime:
        return None
    routes = parse(text) if text else {}
    if not (url and token):
        raise ValueError(f"{ENV} needs {CORE_URL} and {CORE_TOKEN} (the broker's own identity at the core)")
    if not (env.get("VEXA_CONNECTIONS_COLLECTION") or "").strip():
        raise ValueError(f"{ENV} needs VEXA_CONNECTIONS_COLLECTION: each hook's fields are its Connection's, read from the brain")
    if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?", url):
        raise ValueError(f"{CORE_URL}: scheme://host[:port], nothing after it")
    facts = HookFacts(broker, routes, CoreFacts(url, token))
    facts.collection = (env.get("VEXA_CONNECTIONS_COLLECTION") or "").strip()
    return facts
