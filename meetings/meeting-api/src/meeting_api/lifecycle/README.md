# lifecycle — receiver + meeting-state machine (O-MTG-1)

The **receiver** side of `lifecycle.v1`. The bot emits LifecycleEvents to its control-plane
callback (emitter = `meetings/bot/src/orchestrator/orchestrator.ts`, L4-proven); this brick ingests
them, validates each AT THE SEAM (jsonschema by path against the sealed `lifecycle.v1` schema),
and drives each meeting record's FSM — rejecting illegal transitions.

Derived from the parent `services/meeting-api/meeting_api/{callbacks.py, schemas.py}`,
reimplemented clean for the bot's DOMAIN lifecycle (lifecycle.v1's `BotStatus`), dropping the
server-side `requested`/`stopping` states.

## The machine
```
<new>              → joining
joining            → awaiting_admission · active · needs_help · failed
awaiting_admission → active · needs_help · failed
needs_help         → awaiting_admission · active · failed
active             → completed · failed
completed          ∅   (terminal)
failed             ∅   (terminal)
```
`completed` records the bot-reported `completion_reason`; `failed` records a `failure_stage`
**derived server-side from the state we were in** — never trusted from the bot's payload (the
parent's FM-003 discipline). `active → joining` (and any re-open of a terminal record) is rejected.

`needs_help` is an escalation, not a stage. It is reachable from `joining` (a consent gate or captcha
in front of the waiting room), so a `failed` off it is staged `awaiting_admission` only when the run
ever reported `awaiting_admission` (in-process history or the persisted `status_transition[]` trail),
else `joining`. The escalation's `reason` is kept on the `needs_help` hop of `status_transition[]`
(the terminal overwrites the top-level `reason`). A waiting room that shows after the request moves the
meeting to `awaiting_admission`; a request that still stands arrives again as a new `needs_help`.
Downstream, `needs_help` is PRE-ACTIVE everywhere: a user stop keeps it (never `stopping`), deletes the bot's workload at once, and ends the row after the
short stop window if the bot reports nothing; and a dead workload or a stale sweep fails it rather than
completing it.

## Surface
- `machine.py` — `BotStatus`/`CompletionReason`/`FailureStage` (the lifecycle.v1 enums),
  `LEGAL_TRANSITIONS` + `can_transition`, `MeetingRecord`, `MeetingStore` (in-memory, holds no DB
  handle — but `MeetingRecord.data` is projected into the real `meetings.data` JSONB by
  `update_meeting_status`, so this brick is the sole writer of meeting attribution in production),
  `LifecycleSink` (`apply(event)` / `apply_change(event, transition_source=…)`), `IllegalTransition`,
  `TransitionSource`, `StatusChange`.
- `mount.py` — `mount_lifecycle(app, ...)`: the lifecycle HTTP mount on the unified app — the
  bot's `POST /bots/internal/callback/lifecycle`, the runtime's `POST /runtime/callback`, and the
  one in-process entry both drive (`app.state.apply_lifecycle_event`: FSM advance + persist,
  finalize, webhooks, flows publish, ws publish, copilot reap).
- `receiver.py` — `create_app(store, on_status_change)`: the FastAPI receiver.
  `POST /bots/internal/callback/lifecycle` validates → drives the FSM → emits the
  `meeting.status_change` webhook → `200 accepted` / `409 illegal-transition` / `422 schema-violation`.
- `webhook.py` — `build_status_change_envelope(change)`: wrap a `StatusChange` as a sealed
  `webhook.v1` `Envelope` (`event_type=meeting.status_change`), validated at the seam.
- `stop.py` (P3b) — the user-stop path: `request_stop(record, publisher, meeting_id)` sets
  `stop_requested` + publishes the `bot_commands:meeting:{id}` `{action:"leave"}` command;
  `classify_user_stop` / `stop_event_for` resolve the bot's exit to an ATTRIBUTED terminal.
- `reconfigure_router.py` — `PUT /bots/{platform}/{native_meeting_id}/config`: the live language
  change (transcription-language.v1). Owner, or an owner/contributor of the bound workspace (role read
  from identity); publishes an acts.v1 `reconfigure` and stores `data.transcription_language` only when a
  bot received it (409 otherwise).
- `chat_router.py` — `POST /bots/{platform}/{native_meeting_id}/chat`: an acts.v1 `chat_send` to the
  owner's admitted bot (google_meet · jitsi). Owner only; 409 when the bot is not in the meeting or no
  bot received the act; `text` capped at `MAX_CHAT_CHARS`; 429 + `Retry-After` past
  `CHAT_POSTS_PER_WINDOW` posts per `CHAT_WINDOW_SEC` s per meeting (`ChatRateLimit`, counted in the
  command bus's Redis so every replica shares it). The answer carries a `request_id` the act carries
  to the bot; `GET …/chat/{request_id}` reads the send's outcome (`queued` · `posted` · `failed` +
  the bot's reason · `unconfirmed` after `UNCONFIRMED_AFTER_SEC`), sender only, from the record
  `../chat_delivery.py` keeps and the collector settles from the bot's `chat_send_result`.
- `speak_router.py` — `POST /bots/{platform}/{native_meeting_id}/speak`: an acts.v1 `speak`, or
  `speak_audio` for the caller's own WAV or PCM, (carrying the answer's `request_id` as `id`) to exactly ONE bot — the owner's newest admitted, voice-enabled
  (`data.voice_agent_enabled`, set at spawn) row. Only the owner (`share_access.owns`): a workspace
  editor or the payer of a room's meeting is 404. 409 when that bot is not `active`, was spawned
  without the voice flag, or no bot received the act; `text` ≤ `MAX_SPEAK_CHARS`, body ≤
  `MAX_SPEAK_BODY_BYTES` (413); 429 + `Retry-After` past `SPEAK_POSTS_PER_WINDOW` per
  `SPEAK_WINDOW_SEC` s per meeting (`ChatRateLimit` on its own `speak:rate:meeting:` key).
  `DELETE …/speak` publishes acts.v1 `speak_stop` to every bot it resolves — no status, flag or rate
  check, so stopping always works. Audit lines `bot_speak_queued` / `bot_speak_refused` /
  `bot_speak_stop_sent` carry the request id and length, never the text.
- `retry.py` (P3d) — `JoinRetryController` + the transient/permanent taxonomy
  (`classify_retry` / `is_transient`): on a TRANSIENT join-failure schedule a fresh re-spawn (a new
  `meeting_session`) through the runtime scheduler with bounded exponential backoff; a PERMANENT
  reason never retries.

## P3a — lifecycle diagnostics (attributable reasons)
Every FSM advance captures `completion_reason` · `failure_stage` (DERIVED SERVER-SIDE from the
record's status at write-time, never the bot's stale payload) · `error_details` · a
`status_transition[]` trail (one entry per hop: `{from, to, timestamp, source, [reason,
completion_reason, failure_stage, error_details]}`) · terminal forensics (`bot_logs` capped at 50 KiB
trimmed oldest-first + `bot_resources`). `MeetingRecord.data` is the `meeting.data` JSONB projection
the parent persists. Each advance returns a `StatusChange` carrying the `meeting.status_change`
webhook body `{old_status, new_status, reason, transition_source ∈ user_stop|bot_callback|scheduler_timeout}`.

## P3d taxonomy
TRANSIENT → retry: `awaiting_admission_timeout`, `join_failure`. PERMANENT → no retry → failed:
`awaiting_admission_rejected`, `evicted`, `validation_error`, `max_bot_time_exceeded`, user `stopped`
(+ `left_alone`/`startup_alone`, which are normal outcomes). Unknown/None → PERMANENT (fail-safe).

## Evals
`tests/test_lifecycle_machine.py` (FSM) · `test_lifecycle_http.py` (receiver) ·
`test_lifecycle_diagnostics.py` (P3a: per-terminal-cause attribution + webhook) ·
`test_lifecycle_fixtures.py` (P3b: normal / user-stop+leave-command / join-failure) ·
`test_join_retry.py` (P3d: FakeClock-driven bounded retries). Ride `gate:python`.
