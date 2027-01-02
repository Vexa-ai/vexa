"""Incoming webhooks (credential-broker.v1 `/api/hooks`, `/hooks/{hook_id}`, `/api/internal/sensor/hook-events`).

A hook is a person's, like a connection: someone (Stripe, Vexa's meeting service) posts signed events
to `/hooks/<hook_id>`, the broker checks the sender's signature with the secret the person gave it,
keeps the verified event, and the person's sensor reads it later (role `sensors`, the same seam as
calendar changes). The broker holds no credential of the reader's and makes no outbound call here.

* `POST /api/hooks` (human, and agent in a watched, private turn) creates one: an unguessable id
  (`hk_` + 32 hex) and its signing secret, stored at `hooks/<id>` sealed with the person as owner —
  never in metadata.sqlite. A hook without a secret gets a generated one, answered once and
  never again. At most `connections_most` live hooks per person. The sensors role cannot create one.
* `POST /hooks/{hook_id}` is PUBLIC: no assertion (`app.HOOK_PATH`, matched on the raw scope path
  here too). The signature is the only credential; a bad or stale one is a fixed 401, never an echo.
  A verified event is committed before the 200, deduplicated on (hook, event id), and pruned to
  `hook_events_days` days, `KEEP_EVENTS` rows per hook and `ACTOR_BYTES` per person (oldest first).
* `POST /api/hooks/{hook_id}/revoke` (the hook's person; human or agent) ends it: the secret and every
  kept event go. The broker ends hooks itself too: all of a person at `POST /api/connections/erase`, and the one it made for a
  Connection once the last account it served is disconnected, or the last key of its person for it has ended (connection_hooks.py).
* `POST /api/internal/sensor/hook-events` (sensors, signed for the owner) pages the verified events of
  the owner's own hooks, bounded by count and by bytes.
* `POST /api/internal/sensor/hook-list` (sensors, signed for the owner) lists the owner's own live hooks:
  id, label, scheme and creation time only. Never a secret, never another actor's hook; a hook id is its
  URL, not its credential, so its owner may read it back (otherwise it is answered once, at creation).
* Schemes (hook_specs.py): `hmac` (the sender signs the body; the spec names the format and headers) and `token` (a bodyless ping
  that echoes the hook's own token; its event says besides whose hook it is, `person`, and when it came, `at`). Rows stored as `stripe` or `vexa` read as `hmac` plus a built-in spec.
* A hook the deployment declares in `VEXA_BROKER_HOOK_FACTS`, or one made for a Connection (`hooks.connection`, connection_hooks.py),
  also has each new verified event queued, in
  the same transaction, to be written to the brain as one hook fact (broker.v1 "Events in", hooks/facts.py);
  a queued event is never pruned until the brain took it.

Nothing logged or audited carries a secret, a signature or a body: refusals are typed log lines,
accepted events are audited as an outcome only, and a redelivery writes nothing.

One file, longer than most: the signature, what tells one event from another and the row it becomes are all read by the one spec of the hook.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
import uuid
from contextlib import closing
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from ..connections import hook_specs
from ..connections.limits import limit
from ..broker import Broker
from ..models import HOOK_ID, HookCreateBody, HookEventsBody, HookListBody
from ..obs import log_event

#: The largest body the broker accepts (256 KiB). brain-edge's own cap is lower (256 KB, 256,000 bytes),
#: so this one only binds a caller that reaches the broker some other way.
MAX_BODY = 256 * 1024
#: A signature's timestamp may differ from the broker's clock by at most this, either way.
TOLERANCE = 300
KEEP_EVENTS = 10000                     # of one hook; then the oldest goes
#: Stored event bytes across all of one person's hooks; the oldest go first above it.
ACTOR_BYTES = 64 * 1024 * 1024
PAGE = 100                              # events in one answer
#: A page stops growing once its events, serialized, reach this (always at least one event), so an
#: answer stays under 1 MiB: at most this plus one event of at most `MAX_BODY`.
PAGE_BYTES = 512 * 1024
#: Deepest JSON nesting accepted in an event body.
MAX_DEPTH = 64
REFUSED = "Signature refused"
NO_HOOK = "No such hook"
_HOOK_ID = re.compile(HOOK_ID)
_PUBLIC_PATH = re.compile(r"^/hooks/hk_[0-9a-f]{32}$")
_TS = re.compile(r"[0-9]{1,12}")


def record_path(hook_id: str) -> str:
    return "hooks/" + hook_id


def hook_path(hook_id: str) -> str:
    return "/hooks/" + hook_id


def _refuse(scheme: str, kind: str):
    log_event("hook_refused", level="warning", fields={"scheme": scheme, "kind": kind, "route": "/hooks/{hook}"})
    raise HTTPException(401, REFUSED)


def _fresh(ts: str, scheme: str) -> None:
    if abs(time.time() - int(ts)) > TOLERANCE:
        _refuse(scheme, "stale")


def verify_t_v1(secret: str, raw: bytes, header: str) -> None:
    """spec.format `t-v1`: `t=<unix>,v1=<hex>[,v1=<hex>...]`; any v1 is HMAC-SHA256(secret, "<t>." + body) (several during a
    secret rotation)."""
    if not header:
        _refuse("hmac", "missing")
    t, sigs = "", []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t" and not t:
            t = value
        elif key == "v1":
            sigs.append(value)
    if not _TS.fullmatch(t) or not sigs:
        _refuse("hmac", "malformed")
    expected = hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
    # every candidate compared, so the time taken does not say which one matched
    if not any([hmac.compare_digest(expected.encode(), s.encode()) for s in sigs]):
        _refuse("hmac", "mismatch")
    _fresh(t, "hmac")


def verify_sha256_ts(secret: str, raw: bytes, signature: str, ts: str) -> None:
    """spec.format `sha256-ts`: the signature header is `sha256=<hex>` over "<timestamp header>." + body. A bearer header is never read."""
    if not signature or not ts:
        _refuse("hmac", "missing")
    if not signature.startswith("sha256=") or not _TS.fullmatch(ts):
        _refuse("hmac", "malformed")
    expected = "sha256=" + hmac.new(secret.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), signature.encode()):
        _refuse("hmac", "mismatch")
    _fresh(ts, "hmac")


def verify_hmac(secret: str, raw: bytes, headers, spec: dict) -> None:
    """a body signed by the sender: checked as the hook's spec says"""
    if spec["format"] == "t-v1":
        verify_t_v1(secret, raw, headers.get(spec["signature_header"], ""))
    else:
        verify_sha256_ts(secret, raw, headers.get(spec["signature_header"], ""), headers.get(spec["timestamp_header"], ""))


def event_key(h: str) -> str:
    """a kept header's name as a field of the event: hyphens are underscores (x-a-b -> x_a_b), so a path can name it"""
    return h.replace("-", "_")


def verify_token(secret: str, headers, spec: dict) -> None:
    """`token`: the request carries the hook's own token in `spec.token_header`; compared in constant time."""
    got = headers.get(spec["token_header"], "")
    if not got:
        _refuse("token", "missing")
    if not hmac.compare_digest(got.encode(), secret.encode()):
        _refuse("token", "mismatch")


def token_event(headers, spec: dict) -> tuple:
    """(event id, event) for a `token` ping: the id joins `spec.id_headers`, the event keeps `spec.keep_headers` under their
    event_key names (a header absent from the request is kept as "")."""
    parts = [headers.get(h, "") for h in spec["id_headers"]]
    if not all(parts) or any(len(p) > 120 for p in parts):
        log_event("hook_refused", level="warning", fields={"scheme": "token", "kind": "id", "route": "/hooks/{hook}"})
        raise HTTPException(400, "Ping is missing its id headers")
    return ":".join(parts), {event_key(h): headers.get(h, "")[:512] for h in spec["keep_headers"]}


def depth(value) -> int:
    """How deeply ``value`` nests (a scalar is 0, ``{}`` is 1), without recursion."""
    deepest, stack = 0, [(value, 1)]
    while stack:
        node, level = stack.pop()
        if isinstance(node, dict):
            children: Any = node.values()
        elif isinstance(node, list):
            children = node
        else:
            continue
        deepest = max(deepest, level)
        stack.extend((c, level + 1) for c in children if isinstance(c, (dict, list)))
    return deepest


def dotted(event, path: str):
    """the value at a dotted path of a parsed event, else None"""
    for p in path.split("."):
        if not isinstance(event, dict) or p not in event:
            return None
        event = event[p]
    return event


def make_hook(b: Broker, who: dict, scheme: str, label: str, secret, spec, connection: str = "") -> tuple:
    """One hook of ``who``'s actor: its unguessable id, its secret (given, else generated) and spec stored sealed with the person as
    owner; `connection` marks a hook made for a Connection, whose events are written to the brain as hook facts (hooks/facts.py).
    -> (hook_id, secret, generated). ValueError for a bad spec; HTTPException 409 above `connections_most`."""
    actor = str(who["actor"])
    record_spec = hook_specs.check(scheme, spec)
    hook_id = "hk_" + secrets.token_hex(16)
    generated = secret is None
    secret = secrets.token_hex(32) if generated else secret
    with b.lock:
        live = b.sql("SELECT COUNT(*) AS n FROM hooks WHERE actor=? AND revoked=0", (actor,), one=True)["n"]
        if live >= limit("connections_most"):
            raise HTTPException(409, "Too many hooks")
        b.audit(who, hook_id, "hooks.create", "requested")
        saved = b.put(record_path(hook_id), {"value": secret, "scheme": scheme, "spec": record_spec}, owner=actor)
        b.sql("INSERT INTO hooks(id, actor, scheme, label, created, revoked, connection) VALUES (?,?,?,?,?,0,?)",
              (hook_id, actor, scheme, label, time.time(), connection))
        b.audit(who, hook_id, "hooks.create", "stored", receipt_id=saved.receipt, version=saved.version)
    return hook_id, secret, generated


def end_hook(b: Broker, who: dict, row: dict) -> None:
    """The hook takes nothing more: its secret, every kept event and what waits for the brain go. Asked again, it goes on with what is left."""
    hook_id = row["id"]
    with b.lock:
        b.audit(who, hook_id, "hooks.revoke", "requested")
        if not row["revoked"]:
            b.sql("UPDATE hooks SET revoked=? WHERE id=?", (time.time(), hook_id))
        b.remove(record_path(hook_id))
        b.sql("DELETE FROM hook_events WHERE hook=?", (hook_id,))
        b.sql("DELETE FROM hook_facts WHERE hook=?", (hook_id,))
        b.audit(who, hook_id, "hooks.revoke", "removed")


def end_all_hooks(b: Broker, who: dict) -> None:
    """Every hook of this person, one ended before too: its secret may have stayed where the store did not answer."""
    with b.lock:
        for row in b.sql("SELECT * FROM hooks WHERE actor=?", (str(who["actor"]),), rows=True):
            end_hook(b, who, row)


def prune(c, where: str, args: tuple) -> None:
    """Delete the events ``where`` names, first raising each touched hook's ``pruned_max_seq`` to
    the highest seq deleted, so its reader can tell it lost events it never read. An event still
    queued for the brain (`hook_facts`) is never deleted here."""
    where = (f"({where}) AND NOT EXISTS (SELECT 1 FROM hook_facts q WHERE q.hook = hook_events.hook"  # nosec B608: where and mine are SQL literals written in this file; values go as ? args
             f" AND q.event_id = hook_events.event_id)")
    c.execute(f"UPDATE hooks SET pruned_max_seq = MAX(pruned_max_seq, (SELECT MAX(seq) FROM hook_events"  # nosec B608: where and mine are SQL literals written in this file; values go as ? args
              f" WHERE hook=hooks.id AND {where})) WHERE id IN (SELECT hook FROM hook_events WHERE {where})",
              args + args)
    c.execute(f"DELETE FROM hook_events WHERE {where}", args)  # nosec B608: where and mine are SQL literals written in this file; values go as ? args

def keep(b: Broker, row: dict, event_id: str, text: str, size: int) -> bool:
    """Insert one verified event and prune, in one transaction under the lock a revoke takes.
    False when the hook was revoked meanwhile (nothing written)."""
    hook_id, now = row["id"], time.time()
    with b.lock, closing(b.db()) as c, c:
        if not c.execute("SELECT 1 FROM hooks WHERE id=? AND revoked=0", (hook_id,)).fetchone():
            return False
        stored = c.execute(
            "INSERT OR IGNORE INTO hook_events(hook, event_id, received, body, size)"
            " SELECT ?,?,?,?,? WHERE EXISTS (SELECT 1 FROM hooks WHERE id=? AND revoked=0)",
            (hook_id, event_id, now, text, size, hook_id)).rowcount
        if not stored:
            return True          # a redelivery: nothing new, nothing audited
        facts = getattr(b, "hook_facts", None)
        if facts is not None:
            facts.queue(c, hook_id, event_id)
        prune(c, "received < ?", (now - limit("hook_events_days") * 86400,))
        c.execute("DELETE FROM audit WHERE action='hooks.receive' AND at < ?", (now - limit("hook_events_days") * 86400,))
        prune(c, "hook=? AND seq <= (SELECT e.seq FROM hook_events e WHERE e.hook=? ORDER BY e.seq DESC"
                 " LIMIT 1 OFFSET ?)", (hook_id, hook_id, KEEP_EVENTS))
        mine = "hook IN (SELECT id FROM hooks WHERE actor=?)"
        total = c.execute(f"SELECT COALESCE(SUM(size), 0) FROM hook_events WHERE {mine}", (row["actor"],)).fetchone()[0]  # nosec B608: where and mine are SQL literals written in this file; values go as ? args
        if total > ACTOR_BYTES:
            excess, cutoff = total - ACTOR_BYTES, 0
            for seq, n in c.execute(f"SELECT seq, size FROM hook_events WHERE {mine} ORDER BY seq", (row["actor"],)):  # nosec B608: where and mine are SQL literals written in this file; values go as ? args
                excess, cutoff = excess - n, seq
                if excess <= 0:
                    break
            prune(c, f"{mine} AND seq <= ?", (row["actor"], cutoff))
    # committed above, before the answer; the audit row carries the outcome, never the body
    b.audit({"actor": row["actor"], "session": "", "role": "public"}, hook_id, "hooks.receive", "stored")
    facts = getattr(b, "hook_facts", None)
    if facts is not None and facts.route_of(hook_id) is not None:
        facts.wake()
    return True


def build(b: Broker) -> APIRouter:
    router = APIRouter()

    @router.post("/api/hooks")
    def create(request: Request, body: HookCreateBody):
        who = b.identity(request, {"human", "agent"})
        scheme, spec = body.scheme, body.spec
        try:
            hook_id, secret, generated = make_hook(b, who, scheme, body.label, body.secret, spec)
        except ValueError as e:
            raise HTTPException(400, f"Bad {scheme} spec: {e}") from e
        answer = {"hook_id": hook_id, "path": hook_path(hook_id), "scheme": scheme}
        if generated:
            answer["secret"] = secret
        return answer

    @router.post("/api/hooks/{hook_id}/revoke")
    def revoke(request: Request, hook_id: str):
        """Revoking only narrows, so a worker with nobody in the loop may do it (as sensor grants)."""
        who = b.identity(request, {"human", "agent"}, unwatched_ok=True)
        with b.lock:
            row = b.sql("SELECT * FROM hooks WHERE id=? AND actor=?", (hook_id, str(who["actor"])), one=True)
            if not row:
                raise HTTPException(404, NO_HOOK)
            end_hook(b, who, row)
        return {"hook_id": hook_id, "path": hook_path(hook_id), "scheme": row["scheme"]}

    def accept(hook_id: str, raw: bytes, headers) -> dict:
        row = b.sql("SELECT * FROM hooks WHERE id=? AND revoked=0", (hook_id,), one=True)
        if not row:
            raise HTTPException(404, NO_HOOK)
        record = b.get(record_path(hook_id), owner=row["actor"])
        # meeting-api signs with the stripped secret; one stored before stripping existed matches too
        secret = ((record.data.get("value") if record else "") or "").strip()
        if not secret:
            b.fault("store", "hook_secret_missing", route="/hooks/{hook}")
            raise HTTPException(404, NO_HOOK)
        # every row is hmac or token with its spec on the record; a row stored as `stripe` or `vexa` reads as hmac with its word's
        # spec (hook_specs.read_as), never rewritten, so the broker before this one still reads it after a rollback
        scheme, spec = hook_specs.read_as(row["scheme"], record.data.get("spec") if record else None)
        if not isinstance(spec, dict):
            b.fault("store", "hook_spec_missing", route="/hooks/{hook}")
            raise HTTPException(404, NO_HOOK)
        if scheme == "token":
            # a bodyless ping: the token is the credential, the headers named in the hook's spec are the event
            verify_token(secret, headers, spec)
            event_id, event = token_event(headers, spec)
            # the sender names nobody and no time: whose address this is and when it was told, the Broker knows
            event.update(person=row["actor"], at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            text = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
            if not keep(b, row, event_id, text, len(text.encode())):
                raise HTTPException(404, NO_HOOK)
            return {"received": True}
        verify_hmac(secret, raw, headers, spec)
        try:
            text = raw.decode("utf-8")
            event = json.loads(text)
            if depth(event) > MAX_DEPTH:
                event = None
            else:
                # the event must re-serialize as UTF-8 for its reader (a lone surrogate such as
                # "\ud800" parses, and then cannot be answered)
                json.dumps(event, ensure_ascii=False).encode("utf-8")
        except (ValueError, RecursionError):
            event = None
        event_id = dotted(event, spec["id_field"]) if isinstance(event, dict) else None
        if not isinstance(event_id, str) or not event_id or len(event_id) > 255:
            log_event("hook_refused", level="warning", fields={"scheme": "hmac", "kind": "body", "route": "/hooks/{hook}"})
            raise HTTPException(400, "Body is not a JSON event with an id")
        if not keep(b, row, event_id, text, len(raw)):
            raise HTTPException(404, NO_HOOK)
        return {"received": True}

    @router.post("/hooks/{hook_id}")
    async def receive(request: Request, hook_id: str):
        # The exemption matched the raw scope path; hold the route to the same (and the id to its form),
        # so no differently-parsed path or asserted caller reaches `accept` with another id.
        if not _PUBLIC_PATH.fullmatch(request.scope.get("path", "")) or not _HOOK_ID.fullmatch(hook_id):
            raise HTTPException(404, NO_HOOK)
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_BODY:
            raise HTTPException(413, "Body too large")
        raw, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY:
                raise HTTPException(413, "Body too large")
            raw.append(chunk)
        return await run_in_threadpool(accept, hook_id, b"".join(raw), request.headers)

    @router.post("/api/internal/sensor/hook-list")
    def hook_list(request: Request, body: HookListBody):
        who = b.identity(request, {"sensors"})
        if str(who["actor"]) != body.owner:
            raise HTTPException(403, "A sensor reads only the person its request is signed for")
        rows = b.sql("SELECT id, label, scheme, created FROM hooks WHERE actor=? AND revoked=0 ORDER BY created DESC, id",
                     (body.owner,), rows=True)
        b.sql("DELETE FROM audit WHERE action='hooks.list' AND at < ?", (time.time() - limit("hook_events_days") * 86400,))
        b.audit(who, body.owner, "hooks.list", "success", operation=uuid.uuid4().hex, receipt=str(len(rows)))
        return {"hooks": [{"hook_id": r["id"], "label": r["label"], "scheme": r["scheme"], "created_at": r["created"]}
                          for r in rows]}

    @router.post("/api/internal/sensor/hook-events")
    def hook_events(request: Request, body: HookEventsBody):
        who = b.identity(request, {"sensors"})
        if str(who["actor"]) != body.owner:
            raise HTTPException(403, "A sensor reads only the person its request is signed for")
        row = b.sql("SELECT * FROM hooks WHERE id=? AND actor=? AND revoked=0", (body.hook_id, body.owner), one=True)
        if not row:
            raise HTTPException(404, NO_HOOK)
        cursor = body.cursor or 0
        rows = b.sql("SELECT seq, event_id, received, body FROM hook_events WHERE hook=? AND seq>? ORDER BY seq LIMIT ?",
                     (body.hook_id, cursor, PAGE + 1), rows=True)
        items, size = [], 0
        for r in rows[:PAGE]:
            event = json.loads(r["body"])
            items.append({"seq": r["seq"], "event_id": r["event_id"], "received": r["received"], "event": event})
            size += len(json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode())
            if size >= PAGE_BYTES:
                break
        b.sql("DELETE FROM audit WHERE action='hooks.events' AND at < ?", (time.time() - limit("hook_events_days") * 86400,))
        b.audit(who, body.hook_id, "hooks.events", "success", operation=uuid.uuid4().hex, receipt=str(len(items)))
        return {"hook_id": body.hook_id, "scheme": row["scheme"], "items": items,
                "cursor": items[-1]["seq"] if items else cursor, "has_more": len(rows) > len(items),
                "pruned_after_cursor": (row["pruned_max_seq"] or 0) > cursor}

    return router
