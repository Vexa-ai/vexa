# spawn

`POST /bots`: one request for a bot becomes a meeting row, a session and a running workload.
Everything that can refuse the request does so before the row is written; after that, a failure
ends the row with its reason.

Read `request_bot.py` first: its body is the flow.

## Files

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders import |
| `router.py` | the route, the order the request is read in, and the status each failure becomes |
| `request_target.py` | which meeting the request addresses: platform, id, link, passcode, checked at the door |
| `request_options.py` | caller, recording, transcription, leave timers, seat limit, bot name, workspace: one reading each |
| `requested_notice.py` | tells the operator's system webhook targets that a bot was requested or queued |
| `request_bot.py` | the flow, as its ordered steps; and the same flow run again for a queued request |
| `steps/` | one file per step of the flow (own README) |
| `source.py` | the official sources a request may name, and the platform each is for |
| `invocation.py` | the bot's invocation and workload spec (invocation.v1, runtime.v1), validated before they ship |
| `admission.py` | the concurrent-bot ceiling a start is counted against (bot-limits.v1) |
| `admission_queue.py` | a request over the ceiling waits: the queued row, its place, the sweep that admits it |
| `admission_recheck.py` | what a queued request was allowed (its key, its workspace), asked again when it is admitted |
| `bot_context.py` | identity's answer about the caller's bots: one lookup, read by every step |
| `booking.py` | a planned meeting's bot, counted ahead of its start so capacity is warm |
| `auto_join/` | planned meetings get their bot when their time arrives: `sweep.py`, and `block_list.py`, whom it never joins |
| `planned_claim.py` | whose occurrence a start serves when it runs on a planned row |
| `language_catalog.py` | `GET /transcription/languages` |
| `meeting_host.py` | where a bot's browser may be sent |
| `respawn_sweep.py` | starts the next pod for every Google Meet meeting whose respawn is due |
| `room_memory.py` | how a Google Meet room admitted bots before |
| `workload_redis.py` | the Redis user a bot connects as |
| `auth_session.py` | the deployment's stored browser session, read the same way by a start and by its write-back |
| `saved_stt_probe.py` | whether a person's saved speech-to-text endpoint works, asked before a start uses it |
| `shared_login.py` | the platforms joined with one login of the deployment, and who may use it |
| `env_flags.py` | a request's flag over the deployment's, and the capture-signal default |
| `hot_launches.py` | the record of what each launch ran, on the meeting row |
| `run_facts.py` | what a run's report adds to its meeting row: nothing of a deleted meeting comes back, and a continued one keeps who was there before |
| `stop_timing.py` | how long a quiet row is left alone before a sweep looks at it, and how long a stopping bot is given |
| `debt.py` | the minutes a bot ran while the service authority could not be reached |
| `errors.py` | the typed failures; those of the runtime are in `bots/workloads` |
| `ports/` | the meeting repository cut by what callers ask of it (own README) |
| `sql/` | the Postgres side of each port, same file names (own README) |
| `fakes/` | the stand-in side of each port, same file names, so the folder runs alone (own README) |

## What a request may count on

- **Continue a meeting.** With `continue_meeting`, a meeting that ended is run again on its own row with
  a new session, so its transcripts and recordings stay together. While a bot is still in the meeting a
  second one is refused (409).
- **The ceiling.** Bots that are starting, waiting or in a call count against the person's cap, which the
  gateway sends in `X-User-Limits`; the next one is 429, or waits with 202 when the admission queue is
  on. The runtime's own quota stands behind it.
- **Bot accounts.** `bot_account` is an account id, `"default"` (also when absent) or `"none"`. The default
  is the caller's most recently verified account for the platform, else a company account they may use,
  else a guest. A named account that cannot be used refuses the request before any row
  ([bot_accounts](../bot_accounts/README.md)). `BOT_AUTHENTICATED` signs in every bot that has no account.
- **The service authority.** `VEXA_SERVICE_AUTHORITY_CONFIG` names a service of the operator that allows or
  denies each run before any row. No configuration allows all; once set, a bad answer refuses the start
  ([authority](../authority/README.md)).
- **Block lists.** `VEXA_AUTO_JOIN_BLOCK` and the owner's own list keep the calendar's bots out of a
  meeting. `POST /bots` is not affected.

## Contracts

`api.v1` (request and `MeetingResponse`), `invocation.v1`, `runtime.v1`, `bot-limits.v1`,
`transcription-language.v1`, `session-profile.v1` (restore and write-back addresses in the invocation),
`gateway-identity.v1` (the headers the route reads).

`continue_meeting` and `bot_account` are not named in the request's schema, which is open; the
`invocation.v1` and `runtime.v1` schemas are read from their contract folders, no copy lives here.
