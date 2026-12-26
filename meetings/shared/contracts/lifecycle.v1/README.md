# lifecycle.v1 — the bot's domain status

Distinct from `runtime.v1` (container lifecycle): this is the **bot's own status**, emitted to its
control-plane callback. The kernel never interprets it (ADR-0001: separate channels).

## States & legal transitions (the machine)
```
joining            → awaiting_admission · active · needs_help · failed
awaiting_admission → active · needs_help · failed
needs_help         → awaiting_admission · active · failed
active             → completed · failed
completed          ∅   (terminal)
failed             ∅   (terminal)
```
`needs_help` is the bot asking for a human: a blocker it must not or cannot pass alone (Google
Meet's "Gemini is taking notes" dialog, a captcha, an unreadable lobby). It can appear before the
waiting room, so it is reachable from `joining`; it is not evidence of a lobby. The event carries
the escalation's `reason` (`consent_required`, `unknown_blocking_state`, …), which the control plane
keeps on that hop of `data.status_transition[]`. When the waiting room shows after such a request the
bot reports `awaiting_admission`; if what it asked help for still stands, it reports `needs_help`
again after it. A `failed` entered from `needs_help` records the
stage the run actually reached: `awaiting_admission` if it ever reported the lobby, else `joining`.

`completed` carries a `completion_reason`; `failed` carries a `failure_stage`. Pre-active teardown
attribution (the control plane's reconcile path, when the workload dies before the bot reports
`active`): `awaiting_admission` → `awaiting_admission_timeout` (reaped while waiting in the lobby —
the room never admitted the bot), `requested`/`joining` → `join_failure` (died before it could
join). The machine-checked
`canTransition` lives in the **runtime/bot implementation** (Stage 2) — the contract documents it; the
impl enforces it (lean: no separate harness, B8).

## Shape
`LifecycleEvent` (`$defs`): `connection_id` + `status` always; the shipping producer also stamps
`timestamp`, the UTC time it observed the transition, before transport retries. That producer time
is the lifecycle fact used for admitted-to-departed runtime; callback receipt time is never a
service-duration clock. State-dependent fields are `reason · exit_code · completion_reason ·
failure_stage · bot_logs · bot_resources · speaker_events` (terminal forensics) and
`retained_context` (terminal, where the deployment keeps it).

At the terminal boundary, meeting-api freezes a privacy-safe `service_provenance` projection:
admission/departure times, bot outcome, transcription provider (`vexa · customer · none`),
transcription outcome, and contract version. Provider ownership is selected when the bot is
created; it is never reconstructed later from a URL or current user setting. Endpoint URLs,
credentials, and tokens never enter the projection. A legacy meeting without frozen provider
ownership remains unresolved for downstream billing. An admitted mixed-version session whose
lifecycle event lacks a producer timestamp is likewise unresolved: receiver time remains useful
for operations, but retry latency makes it invalid for rating.

## `recording_fault`: recording was on and nothing was recorded

An additive field on the terminal event, like `stt_fault`; the schema does not change. `kind` is `start_failed` (the
recorder could not start in the meeting page; `detail` says why) or `nothing_recorded` (the meeting ended without one
chunk of audio); `reason` then begins `recording_failed:`, unless a transcription fault already gave the reason. Or
`kind` is `not_supported`: recording was asked of a bot that cannot record (a meeting taken by a backend such as the
Zoom SDK); `detail` names it, and `reason` stays the one the run ended with. A
recording that has any audio carries no such field: what is missing from it travels with its chunks as `gaps`.

## `join_evidence` — typed join-failure evidence (#1059, #1058)

An **additive** field on a terminal `failed` event, riding this contract's liberal ingestion
(`additionalProperties: true`) exactly as `infra_fault` and `stt_fault` do — **no schema change, no
seal bump**. The sealed `CompletionReason` enum is deliberately untouched: this
is a diagnostic axis beside it, not another reason a meeting ended.

It exists because `completion_reason` alone could not answer either question an operator asks of a
failed join. In hosted production, every one of 83 consecutive `join_failure` meetings carried
`data.reason = None`, and a ~20s Teams refusal shared its label with a ~13min Google Meet lobby
expiry — two different owners, two different fixes, one number.

```jsonc
"join_evidence": {
  "reason":      "awaiting_admission_timeout",
                                        // WHAT: awaiting_admission_rejected · platform_join_refused ·
                                        //   awaiting_admission_timeout ·
                                        //   auth_session_missing · meeting_not_found · never_reached_lobby ·
                                        //   navigation_failure · ui_locale_mismatch ·
                                        //   stopped_while_joining · unknown
                                        //   (the first three are the SEALED enum's own words: one
                                        //    word per fact, so the axes layer instead of competing)
  "attribution": "host_action",         // WHO:  system_fault · user_action · host_action ·
                                        //   exogenous_platform · unknown
  "source":      "bot",                 // bot (first-hand) · reconcile · runtime_destroy · derived
  "stage":       "awaiting_admission",
  "detail":      "…the platform's own signal that triggered the classification (capped)…",
  "timings":     { "time_to_lobby_ms": 7000, "time_in_lobby_ms": 780000, "total_ms": 787000 },
  "lobby_budget_ms": 600000             // the deadline the control plane itself issued
}
```

The producer (`meetings/bot/src/join/evidence.ts`) classifies at the source, where the platform
signal and the clock actually are; meeting-api (`lifecycle/join_evidence.py`) validates that verdict
and **derives** one when a producer sends none, so reconcile-driven and runtime-destroy terminals —
and any bot too old to classify — are evidenced too. Persisted at `meeting.data.join_evidence`,
alongside a top-level `meeting.data.reason`.

`attribution` is the axis the reliability gate reads:
`system_failure_rate = failures(attribution = system_fault) / fair-chance meetings`, per release and
per platform. An absent timing is **absent**, never zero — "nobody measured" and "zero ms" are
different facts. Producing this evidence is **fail-open**: it describes a run that has already
ended, and no fault in it may alter the terminal being recorded.

## `retained_context` — who was there, who was shown speaking (#861)

Terminal only, typed (`$defs.RetainedMeetingContext`), absent when the bot observed nobody and on every
deployment that does not set `RETAIN_PARTICIPANTS`.

```jsonc
"retained_context": {
  "schema_version": 1,
  "participants": [{ "participant_key": "p_0123456789abcdef01234567", "display_name": "Alice Example",
                     "identity_quality": "ephemeral",
                     "first_seen_at": "…Z", "last_seen_at": "…Z" }],
  "speaker_events": [{ "seq": 1, "participant_key": "p_0123456789abcdef01234567",
                       "kind": "started_speaking", "at": "…Z", "source": "dom-outline" }],
  "truncated": false, "participants_dropped": 0, "speaker_events_dropped": 0
}
```

- **A participant is a connection, not a person.** A speaker event says the platform lit that tile.
  Several people behind one room microphone are one participant; a consumer that separates voices
  must treat the name as a hint about the connection.
- **Roster.** Everybody the page drew while the bot was in: silent, late, or gone early. The bot itself is
  not reported. Zoom and Google Meet draw only the tiles on screen, Teams labels that do not look like a
  name are left out, and a Jitsi deployment that hides its participant list reports whoever was shown
  speaking.
- **Identity.** `participant_key` is random per meeting (`ephemeral`): the scanners hand over a
  display name without an id that holds for the whole meeting, so two people of one name share a
  key. No platform id, email, avatar, role, URL or text is carried.
- **Turns.** Repeats make no event, and a pause of up to 1 s does not end a turn. A meeting that
  would exceed the caps is told with pauses of up to 2 s, then 4 s, before events are dropped. A turn
  with no `stopped_speaking` ended no later than the participant's `last_seen_at`.
- **Caps.** 256 participants, 1,024 events, 128 KiB serialized. Events are dropped from the middle;
  the jump in `seq` marks the place.

The producer is `meetings/bot/src/orchestrator/retained-context.ts`; it listens to the observations the attribution
lanes use and feeds nothing back. meeting-api sanitizes the block before it validates the event, so a
defect in it is dropped and never refuses the terminal, and persists it at
`meeting.data.retained_context`. A continued meeting has one such block per run: they are joined by display
name. Deleting the meeting deletes it, and a terminal that arrives later does not bring it back.

## Transport and the bot's credential
The bot POSTs each event to the invocation's `meetingApiCallbackUrl` (meeting-api
`POST /bots/internal/callback/lifecycle`) with **`Authorization: Bearer <token>`**, the session's
MeetingToken from invocation.v1. meeting-api applies the event only when the token verifies and its
`session_uid` equals the event's `connection_id` (or the caller is on the internal tier,
`X-Internal-Secret`); otherwise it answers `401 {"status": "error", "detail": "bot session credential
required"}` and drops the event. A bot older than v0.13.2 sends no bearer: see invocation.v1
§ Minimum bot version.

The payload itself carries no credential, and no tenancy fields (deferred). Goldens validated by
`gate:schema`.
