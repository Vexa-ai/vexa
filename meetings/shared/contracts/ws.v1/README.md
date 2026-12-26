# ws.v1 — the live WebSocket multiplex (`/ws`), frozen to vexa **main**

The single public WebSocket api-gateway serves at **`/ws`** for live updates — transcripts,
bot status, and chat — multiplexed over one authenticated connection. Pinned IDENTICAL to
vexa `main` (the shapes are exactly those main's **G5 WebSocket gate test** asserts:
`services/api-gateway/tests/test_gate_g5_websocket.py`). This is the companion to
[`api.v1`](../api.v1/) (REST) — the *streaming* half of the public surface the dashboard,
SDKs, and any client build against.

## Protocol
- **Connect:** `ws(s)://<host>/ws` with the key in the `x-api-key:<token>` header, **or** — for a
  client that cannot set a header, such as a browser — in the subprotocol list:
  `new WebSocket(url, ["vexa.v1", "vexa.key.<token>"])`; the server answers `vexa.v1`. The key then
  rides in `Sec-WebSocket-Protocol`, never in the URL. The `?api_key=<token>` query is
  **deprecated**: still accepted, taken after the header and the subprotocol, logged as
  `ws_query_key_deprecated` (never the key), and removed in a later version, after which it is refused with
  `{type:"error", error:"api_key_query_removed", changed_in, do_instead, docs}` and close `4401`.
  Missing key → `{type:"error", error:"missing_api_key"}` then close `4401`; a key that
  resolves to nobody → `invalid_api_key`, close `4401`; the key cannot be resolved now →
  `auth_unavailable`, close `4503`. Any key holding `bot` or `tx` opens the socket; a
  `browser`-only key gets `insufficient_scope`, close `4403`.
- **Client → server:** `SubscribeRequest` `{action:"subscribe", meetings:[{platform, native_id}]}`
  (and `UnsubscribeRequest`). Authorization is delegated to the collector
  (`POST /ws/authorize-subscribe`): you only receive meetings your key may read (its own, a meeting
  bound to a workspace it belongs to, a meeting shared with it). Any valid key may subscribe: one
  key sends bots and reads what it owns, and ownership, workspace and share checks are the boundary.
  Subscribing again to the same meeting link on an open socket moves the stream to the meeting that link
  names now, so a client can follow the next call on a link it already holds.
  With `meeting_id` beside the link, the stream is of that meeting and never of another on the same link: it is
  opened or refused, the re-check asks for the same meeting, and the ack repeats `meeting_id`. A gateway before
  1.0.1 ignores the field, and its ack carries no `meeting_id`: a client that must have that one meeting checks the ack.
- **Account status:** a socket gets the `meeting.status` frames of every meeting of the key's account and of its
  workspaces without a subscribe. `account_status: false` on a `SubscribeRequest` ends that for the life of the socket:
  from its ack on, only frames of subscribed meetings come. No other value is taken.
- **Streams:** `streams` on a `SubscribeRequest` is optional. Absent means `["transcript"]`, the one there
  is: the transcript, the bot's status and chat. Any other name, or an empty list, is answered with
  `invalid_subscribe_payload` and subscribes nothing; the socket stays open. `signals`, a stream 0.14 had, was
  removed in 0.15, and the answer says so in `details`, `changed_in`, `do_instead` and `docs`.
- **Live re-authorization:** access is re-checked while the socket is open, not only at subscribe.
  Every ~15 s the gateway asks `POST /ws/authorize-subscribe` again for the meetings this socket is
  subscribed to; a meeting that no longer passes (the owner removed the reader, turned a share link
  off, or a workspace membership ended) has its fan-in stopped and the client receives
  `{type:"error", error:"subscription_revoked", details:{platform, native_id}}` — the socket stays
  open. The key is re-resolved on the same tick: a membership change re-derives the workspace status
  channels, and a key that no longer resolves gets `invalid_api_key` and close `4401`. A failed
  authorize hop is retried on the next tick; two failures in a row stop the per-meeting
  subscriptions with `authorization_call_failed` (fail closed), and the client may subscribe again.
  `subscription_revoked` also ends the stream of a meeting whose link names another one by then, as when
  the call is over and the next is planned; subscribe again to follow the one the link names.
- **Server → client (control):** `Subscribed` `{type:"subscribed", meetings:[…]}`, `Unsubscribed`,
  and `Error` `{type:"error", error:<code>, details?}`. `error` is a fixed code (a formal `enum` in
  the schema). Control/auth codes: `missing_api_key`, `invalid_json`, `invalid_subscribe_payload`,
  `invalid_unsubscribe_payload`, `unknown_action`. Downstream-auth codes (emitted by the deployed
  gateway's `POST /ws/authorize-subscribe` path — production-only, not exercised by the offline
  conformance harness): `authorization_service_error` (carries `status`+`detail`),
  `authorization_call_failed` (carries `details`).
- **Server → client (live data, forwarded raw from redis) — the canonical 0.10.6 shapes:**
  - `Transcript` `{type:"transcript", speaker?, confirmed[], pending[], meeting?, ts?}` — the per-speaker
    bundle the collector publishes + the dashboard renders live — from `tc:meeting:{id}:mutable`.
  - `TranscriptionSegment` `{type:"transcription_segment", text, speaker?, …}` — a single segment, also
    valid on `tc:meeting:{id}:mutable` (the G5 sample shape).
  - `MeetingStatus` `{type:"meeting.status", meeting:{id,platform,native_id}, payload:{status}, user_id?, ts?}`
    — from `bm:meeting:{id}:status` (status under `payload.status`).
  - `ChatMessage` `{type:"chat_message", sender?, text}` — from `va:meeting:{id}:chat`.

  Data messages are **type-tagged and additive** (the gateway forwards the producer's raw
  payload unchanged), so `type` + the listed required field are the floor; extra fields are allowed.

## The seam (what conforms to this)
| Consumer | How |
|---|---|
| `meetings/clients/dashboard` | connects to the gateway's `/ws`; renders `transcript` live + `meeting.status`/`chat_message` |
| `meetings/meeting-api` (+ collector) | publishes the data shapes to the redis channels above |
| any client | subscribe + consume the type-tagged stream |

`meeting.status` is the **authoritative state channel** for a client's bot/meeting-state
controls: while this stream is not connected, a client MUST degrade state-bearing controls
(Stop/Send bot) to indeterminate/disabled — a cached REST snapshot is display-only, never a
basis for an actionable control.

## Re-verify / re-seal
Shapes are pinned by main's gate test. To re-verify: `node meetings/shared/contracts/ws.v1/validate.mjs`
(goldens ≡ `$defs`). A deliberate main change → update the schema/goldens + `pnpm seal:contracts`
on its own pull request, read by a person; a breaking change opens `ws.v2`, leaving `ws.v1` until no consumer pins it.

**Re-sealed in place in 0.13.4.** There is one socket protocol, so `ws.v1` changed in place instead
of a second protocol opening beside it. 0.13.4 adds the `vexa.key.<key>` subprotocol, and the `api_key_query_removed` code and the
`changed_in` / `do_instead` / `docs` fields on `Error`. It keeps the URL key 0.12 clients rely on as
deprecated, so no client already deployed breaks; a later version turns it off.
See [What changed in 0.13.4: auth](https://docs.vexa.ai/changes-0-13-4-auth).

**Re-sealed in place in 0.15.** The transcript signals went with the service that wrote them: `MeetingSignals` and the
`signals` stream name. A client that never named `signals` sees no change.

**Re-sealed in place in 1.0.1.** `meeting_id` on a meeting of a subscribe, and on its ack; `account_status` on a
subscribe. A client that sends neither sees no change.
