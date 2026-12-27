# webhook.v1 — outbound delivery envelope + signed-header scheme

The **outbound webhook wire shape**: what the control-plane POSTs to a subscriber's URL, and how it
authenticates the delivery. Derived from the parent meeting-api's real envelope
(`webhook_delivery.build_envelope`) and header builder (`build_headers`). Both **system** hooks
(billing/analytics) and **per-client** hooks (user-configured `webhook_url` + `webhook_secret`) share
this shape.

> **SEALED** — pinned in `meetings/shared/checks/seals/contracts.json`; changes ride the human contract review
> (`pnpm seal:contracts` re-pins the hash).

## Delivery semantics (#519)
- **At-least-once.** A logical event may be POSTed more than once — the initial send, a
  retry-queue drain, a restart replay, or a cross-replica race can all re-emit it.
- **`event_id` is the receiver's idempotency key.** The SAME logical event carries the SAME
  `event_id` across every (re)delivery — it is derived from what makes the event unique
  (`connection_id · event_type · new_status`, and, when one bot run enters a status again, which
  time it is), not minted fresh per send. **Receivers MUST dedupe
  on `event_id`** and process each logical event once. (This closes the #330 4×-billing class,
  where a per-emission `uuid4` made redeliveries look like distinct events.)
- **Do NOT key on the body or the signature.** `created_at` and the `X-Webhook-Timestamp` (hence the
  HMAC signature) legitimately differ across redeliveries — that is the replay-bounding design, not
  a new event. Only `event_id` is stable.
- **Two events per FSM advance.** One advance (e.g. → `active`) emits both `meeting.status_change`
  and the typed `meeting.started`; these are DISTINCT logical events with DISTINCT `event_id`s
  (`event_type` is part of the identity).
- **One `bot.waiting_for_admission` per wait.** It is sent when the bot reaches the meeting's waiting room, beside
  that move's `meeting.status_change`, only to a subscriber that turned it on. Its `event_id` names the session and
  which wait of that session it is: a resend carries the same id, and a second wait of the same session (after the
  bot asked for a person's help) gets a new one. A bot let in without waiting sends none. A deployment may send it
  to a subscriber that chose no events at all (`WEBHOOK_WAITING_BY_DEFAULT`), and once more while the bot still
  waits (`WEBHOOK_WAITING_AGAIN_S`): that one has an `event_id` of its own, the same `waiting`, and no
  `status_change`.
- **Retention.** Retain seen `event_id`s ≥ 48h (the retry schedule tops out at 24h, `retry.py`, plus
  slack) to dedupe a late redelivery.
- **Completion carries frozen service facts.** `meeting.completed.data.meeting.service_provenance`
  states admitted/departed time, bot outcome, transcription provider/outcome, and lifecycle
  contract version. It contains no endpoint URL, token, credential, meeting title, or transcript.
  Absence means provenance is unresolved; consumers must not infer it from legacy intent flags.
- **The admission's billing treatment.** When the deciding service stated one
  (`service-authority.v1`), it is frozen in `data.meeting.data.service_authority.billing_treatment`;
  the meeting block's shape is otherwise unchanged. A named system target (below) receives it as
  `data.meeting.billing_treatment` (`metered` · `included` · `commitment`, or `null` when unstated);
  a ledger rates a meeting by this value, never by the account's plan at the end.
- **An operator may configure several system targets.** The default target receives the full
  envelope. Each additional named target receives the same envelope shape reduced to an allow-list
  (envelope frame; meeting id, user_id, platform, native_meeting_id, status, start/end time,
  billing_treatment; provenance admitted/departed times, transcription provider/outcome, lifecycle
  version) — never `meeting.data` — signed with that target's own secret and retried from its own
  queue. The `event_id` is the same for every target.

## What `meeting.data` holds
`data.meeting.data` is the meeting's stored detail, sent to the address the meeting's owner set. The rule is
**everything stored is sent, except what this section names**; a consumer ignores keys it does not know.

**Sent, among the rest:**
- `metadata`, exactly as the caller set it, whatever its keys are called.
- `recordings`, with each file's `storage_path`. The path names a place in the deployment's storage and opens nothing.
- `attendees`: the people the calendar invitation names, **with their email addresses**. It is the account's own
  calendar, sent to the account's own webhook.
- `calendar_sources`: which connected calendars the meeting came from, each with `id`, `name`, `uid`, `auto_join`,
  `bot_name`, and `event`: the raw calendar event with every property the calendar service put on it, such as the
  description, the organiser and the attendees. Its fields are that service's and this contract does not state them.
  A Zoom host's token and the calendar's own secret address are taken out before the event is stored.
- `bot_logs` of a failed bot, and error texts, with credentials masked.

**Never sent:**
- The webhook's own configuration and history: `webhook_url`, `webhook_secret`, `webhook_events`, `webhook_delivery`.
- `share_grants` (share-link hashes), and the people a transcript is or was shared with: `transcript_viewers`,
  `share_viewers`, `share_removed`.
- `auth_userdata_path`, where a signed-in browser profile is stored.
- `transcription_run`, the state of a transcription of the recording, and `transcript_gaps`, the audio the bot captured
  and did not transcribe. The gaps are read with `GET /transcripts/…?include_gaps=true`.
- `speakers_erased`, when somebody's words were taken out of the transcript. The event of its own says so.
  `recording_silencing` and `recording_silencing_times`, how far the silencing of that person in the recording is, and the
  times it needs. `refused_speakers`, who asked in the chat to be left out, until their words are erased.
- `retained_context`, the names and speaking times of everybody in the meeting. They stay where the owner can erase them.
- Any other top-level key named like a credential (`…_token`, `…_secret`, `…_password`, `…_api_key`, …), in capital or small
  letters. `metadata` is the caller's and is not searched.
- The service's own bookkeeping, such as container names, dispatch state and `meet_respawn` (the pods a Google Meet bot
  was tried on). This holds for the operator's system targets as well.

`golden/MeetingData.calendar-meeting.json` is an example; the producer's tests send it with every withheld key added
and expect it back unchanged.

## Shapes (`$defs`)
- **`Envelope`** — `event_id · event_type · api_version · created_at · data`. The body POSTed is
  `JSON.stringify(Envelope)`. `data` is event-type-specific (for `meeting.*`: `{ meeting, status_change? }`).
- **`MeetingData`** — `data.meeting.data` of a `meeting.*` or `bot.failed` event: the rule above. Open but for the
  keys that are never sent.
- **`SpeakerErasedData`** — `data` of a `transcript.speaker_erased` event: the meeting's id, platform and native id, the
  ids of the erased segments, and how many there were. The person's name and words are not in it, so the event is not one
  more copy of what had to go. A receiver deletes these segments; where `segments_erased` is more than the number of ids,
  some had none, and it reads the transcript again.
- **`EventType`** — the delivered event vocabulary (`meeting.started · meeting.status_change ·
  meeting.completed · bot.failed · bot.waiting_for_admission · recording.ready · transcription.ready ·
  transcript.speaker_erased`).
- **`Waiting`** — `data.waiting` of `bot.waiting_for_admission`: `since`, when the bot reached the waiting room, and
  `until`, the latest it waits there (`since` plus the meeting's `max_wait_for_admission`), or null when the meeting
  states no limit. The platform may end the wait earlier: Google Meet ends an unanswered request after about 10
  minutes.
- **`SignatureHeaders`** — the headers a verifier recomputes. The signature is
  `sha256=<hmac_sha256(secret, "<X-Webhook-Timestamp>." + raw_body)>` — **timestamp-then-payload**,
  bounding replay. `Authorization: Bearer <secret>` rides alongside for legacy back-compat.

## Deliberately **not** in this contract
- **The secret never crosses the wire.** Only the HMAC of `ts.payload` does. Verification is symmetric:
  the receiver recomputes with its shared secret (ADR-0001 — data, not credentials).
- **Retry/backoff + SSRF policy are service-side**, not contract-side (they describe *delivery*, not the
  *message*). They live in `meetings/meeting-api/vexa_meeting_api/events/webhooks/`.

## Conformance
Goldens in [`golden/`](golden/) named `<Shape>.<case>.json`; `validate.mjs` (ajv) validates each against
its `$def` (the filename prefix). Run by `gate:schema`. The Python `webhooks/` brick re-derives the same
HMAC over `ts.payload` and its delivery eval asserts a verifier accepts the live signature.
