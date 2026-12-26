# held-connections.v1 · list, secret, state

Three generic verbs of the brain broker over a **held Connection**: one secret the broker keeps for an owner, of a pinned kind,
handed only to the callers its pin names, under the owner's Grant.
Code: `broker/vexa_broker/held/door.py`.

| File | What is in it |
|---|---|
| `held-connections.schema.json` | `$defs`: every request, answer, the hand-out Grant's body and the `held_state` fact; `x-routes`: each route's request shapes, body limit and answer shapes per status |
| `golden/accept-*.json`, `golden/refuse-*.json` | bodies that must validate and that must not, checked by `shared/checks/gates/contractgoldens` |

`broker/tests/test_held.py` holds the code to the schema: the routes, the body limits, the refusal and failure words, the verdict
on every request golden, and every answer its tests get.

## Wire (as `/request`, `/stream`, `/bytes`)
- `POST` with a JSON body; header `Brain-Signature: ed25519=<base64url>` over the exact body bytes. Optionally a second header,
  `Brain-Signature-PQ: mldsa65=<base64url>` (ML-DSA-65, context `brain/request/v2`, same bytes), checked against the caller's `pq_key`
  in the callers file when the broker's `VEXA_PQ_MODE` is `accept` or `require` (default `off`: ignored). A caller with a `pq_key`
  must send it in `accept` too.
- The key is the one the broker holds for the body's `caller` (deployment file `VEXA_HELD_CALLERS_FILE`,
  contract `held_callers.v1`). An unknown caller, a bad signature, `sent_at` more than 60 s off, or a signature seen
  before: `401 {"detail": "Signature refused"}`.
- Not the shape below: `400 {"detail": "Not a held call"}`.
- A body past the route's limit: `413 {"detail": "Body too large"}`; a `Content-Length` that is no number: `400 {"detail": "Bad length"}`.
- No callers file on the broker: `503 {"detail": "No held door configured"}` on every route.
- Refused (never succeeds as asked): `409 {"status": "refused", "reason": <word>}`.
- Failed (may succeed later): `503 {"status": "failed", "reason": <word>, "retry_after": <s>}`.
- The signature is checked first, over the raw bytes, against each caller's key; only then is the body parsed, and its
  `caller` must name the key that signed it.
- The seen-once memory is per broker process: run the broker as one replica (a replay to a second replica within 60 s
  would be answered again, to the same caller; writes stay protected by `if_version`).
- Every answer has `Cache-Control: no-store`. Reasons are fixed words; no answer, log line or error carries a secret
  except the `secret` field of a `read`.

Common fields of every body: `v: 1`, `call_id` (uuid, fresh per try), `caller` (a name in the callers file), `requester`
(an opaque id the caller names: `[a-z0-9][a-z0-9:_.-]{0,63}`, e.g. `user:7`), `sent_at` (RFC 3339). Closed objects: an
unknown field is a 400.

## The two locks (a `read` or `write` of a secret, and `state`)
1. **Pin.** The Connection's `kind` is in `connection_pins.v1.json` with `hand_out_to` naming `caller`. No other kind is ever
   handed out. The image ships that file; a deployment that follows a signed list of the outside may add a kind with it, so
   whoever signs that list decides this too.
2. **Grant.** (.) A hand-out Grant is broker.v1's Grant plus one field:
   `{"kind": "Grant", "connection": "<item id>", "person": "<owner uuid>", "automation": "<caller's automation uuid>",
   "expires": "...", "calls": ["hand_out"], "for": ["user:7", "user:12"]}` (`for`: 1 to 500 requester ids; no `for`:
   opened to nobody). broker.v1 Grants are unchanged and still refuse `for`. The body's `grant` is a Grant node (read
   from the core on every call) that:
   was written by the owner (`by` = `body.person` = the Connection's owner); `connection` = the Connection's id;
   `automation` = the caller's automation id (callers file); `calls` holds `"hand_out"`; `expires` is in the future and
   at most 365 days after it was written; no `grant` fact on it says `revoked` or `expired`; and its `for` holds the
   body's `requester` (else `grant_requester`).
   Delete the Grant, revoke it, or let it expire: the next call is refused. Unlike a broker.v1 call Grant, no
   broker-written `active` state is needed: the owner's own write of the Grant opens it, and only to a pinned caller.

## Keeping
The secret is kept while the Grant last used on the item (by `read`, `write` or `state`) lives. Within 60 s of that Grant
being deleted, revoked or expired, the broker erases the item: its secret, its state and its list entry. A new Grant takes
over by being named in any call before the old one ends: a renewal not yet used when the old Grant ends
loses the item. A Grant the core answers as missing (404) counts as ended: the broker's read of Grant nodes must stay a
read that sees them.

## POST /held/list
```json
{"v": 1, "call_id": "<uuid>", "caller": "browser-host", "requester": "user:7", "sent_at": "..."}
```
→ `200 {"connections": [{"id": "<uuid>", "kind": "browser-profile", "provider": "google", "state": "ok", "version": 3, "grant": "<uuid>"}]}`
Every Connection, of any owner, whose kind is pinned to `caller` and whose Grant passes
lock 2 for `caller` (the Grant last used on the item). `grant` is the Grant to name in `read`, `write` and `state`. Never a secret. Order: oldest first. At most 200.

## POST /held/secret
Read:
```json
{"v": 1, "call_id": "<uuid>", "caller": "browser-host", "requester": "user:7", "sent_at": "...", "op": "read",
 "connection": "<uuid>", "grant": "<uuid>"}
```
→ `200 {"connection": "<uuid>", "version": 3, "state": "ok", "secret": {...}}`

Write (`if_version: 0` makes the Connection; then `kind` and `provider` are required and the owner is the Grant's person;
both locks are checked before `connection_exists` is answered):
```json
{"v": 1, "call_id": "<uuid>", "caller": "browser-host", "requester": "user:7", "sent_at": "...", "op": "write",
 "connection": "<uuid>", "grant": "<uuid>", "if_version": 3, "secret": {...}}
```
→ `200 {"connection": "<uuid>", "version": 4}`. `secret` is any JSON object, body at most 1 MiB.
Another version than `if_version` is current: `409 version_conflict` (read again, then write).

## POST /held/state
```json
{"v": 1, "call_id": "<uuid>", "caller": "browser-host", "requester": "user:7", "sent_at": "...", "connection": "<uuid>", "grant": "<uuid>",
 "state": "expired"}
```
→ `200 {"connection": "<uuid>", "state": "expired", "version": 3}`. States: `ok`, `expired`, `refused`, `off`.
When the state changes, the broker first writes `{"kind": "held_state", "connection": <id>, "state": <word>}` as a fact on
the Grant node (so the owner's page shows it), then stores it; the same state again writes nothing. The secret's version does not change.

## Refusal words
`unknown_connection`, `kind_not_pinned`, `caller_not_pinned`, `grant_missing`, `grant_mismatch`, `grant_void`,
`grant_caller`, `grant_call`, `grant_requester`, `grant_expired`, `grant_inactive`, `owner_mismatch`, `version_conflict`, `connection_exists`,
and the ticket words below. Failed: `core_unavailable`, `core_bad_answer`, `core_refused` (the core did not take the `held_state` fact), `store_unavailable`, `store_busy`.

## Tickets: POST /held/ticket, POST /held/redeem
A caller asks a **ticket** for one launch, and the process that runs the launch (a bot, which holds no standing key) redeems
it. One compromised bot then opens one launch's item, never every granted one.

**A ticket is a hand-out to its caller.** It is a bearer credential answered to the caller, and `/held/redeem` is unsigned,
so the caller, or anyone the ticket leaks to, can redeem it: read the secret once, and once overwrite the owner's secret with
any JSON up to 1 MiB (the owner reconnects to undo it). The route is classed `credential-handout` for that reason. What
tickets bound is how much: one live ticket a launch and at most 8 live tickets an item, one read and one write each.

**Ticket pin.** The kind's pin in `connection_pins.v1.json` carries `ticket_by` (callers that may ask a ticket) and
`ticket_for` (names that may redeem one), both 1–8 names, always together, no name in both; a pin may also keep
`hand_out_to`, but no name in both `ticket_by` and `hand_out_to`. A caller in `ticket_by` alone gets `kind_not_pinned` on
`/held/secret`: it reads a secret only through a ticket, once a launch.

**Grant.** As above, but `calls` holds `"ticket"` (a Grant with only `"hand_out"` answers `grant_call`), and `automation` is
the asking caller's.

### POST /held/ticket (signed, as every held call)
```json
{"v": 1, "call_id": "<uuid>", "caller": "meeting-api", "requester": "user:7", "sent_at": "...",
 "connection": "<uuid>", "grant": "<uuid>", "launch": "launch:123", "redeemer": "bot-runtime", "ttl": 7200}
```
`ttl` 60–43200 s. Both locks pass (caller in `ticket_by`, `redeemer` in `ticket_for`, the Grant as above), and the item's
state is not `off` or `refused` → `200 {"connection": "<uuid>", "ticket": "<43 chars>", "expires": "..."}`. The ticket is
answered once; the broker keeps only its sha256. Refusals: `caller_not_pinned`, `redeemer_not_pinned`, `connection_off`,
`connection_refused`, `ticket_launch_taken` (a live ticket for this launch already), `tickets_full` (8 live on this item, or
4096 in all), and the Grant's.

### POST /held/redeem (unsigned: the ticket is the only credential)
```json
{"v": 1, "ticket": "<43 chars>", "launch": "launch:123", "op": "read"}
{"v": 1, "ticket": "...", "launch": "launch:123", "op": "write", "if_version": 3, "secret": {...}}
{"v": 1, "ticket": "...", "launch": "launch:123", "op": "state", "state": "expired"}
```
Every redeem checks again: the ticket is known (`ticket_unknown`), not expired (`ticket_expired`), for this `launch`
(`ticket_launch`), its caller and redeemer still pinned (`ticket_unpinned`), the Grant still opens it, and the item is not
`off` or `refused` (`connection_off`, `connection_refused`). A ticket allows
**one read** and **one write back** (`ticket_used` after; a cas on the ticket keeps two redeems from both passing), and any
number of state changes while it lives. A write keeps the item's owner, kind, provider and Grant. Ending the Grant ends every
ticket on it at once. The follower drops expired tickets every 60 s.
